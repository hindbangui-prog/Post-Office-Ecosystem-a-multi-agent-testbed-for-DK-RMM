"""
DK-RMM phase 2: each indicator read in its context.

The measured value of an indicator stays the source of truth, and its
operational limit (`thresholds.py`) is still checked as before. Beside both,
this module says how unusual the value is **for a healthy post office at the
same demand**: a z-score against a frozen baseline drawn from healthy
calibration runs (`context_baseline.json`, written by
`tools/calibrate_dkrmm_context.py`).

    z = (T(x) - mean_i(d)) / sd_i(d)         ordinary: z <= z*_i   anomalous: z > z*_i

where d is the demand on the facility (arrivals and refused arrivals per
tick, averaged over the last 10 readings: exogenous, a fault does not raise
it) and T is log1p (identity for the signed `backlog_trend`).

The baseline never moves during a run. A baseline that compared a window with
its own last 24 windows would let a lasting fault become the new normal and
its alarm fade; a frozen healthy baseline cannot adapt to a slowly developing
collapse.

One scale, three forms, because one formula cannot serve every indicator:

- **continuous**: indicators that vary in Normal. Mean and SD per demand bin;
  z*_i is the larger of the Gaussian value for ALPHA and the healthy
  (1 - ALPHA) quantile of the indicator's own z, because many of these are
  heavy-tailed and discrete.
- **floored**: indicators that were zero throughout Normal. Their SD is 0, so
  it is floored at one resolution step / z*: the first real event is
  anomalous, as today.
- **anchored**: semantic and provisional limits. z = z* x / threshold, so z*
  falls exactly at the operational limit: a broken promise is anomalous at
  any load.

**A switch decides what the z-scores do** (`MODES`):

- ``"report"`` (the default): every reading carries the z-scores and the
  ordinary/anomalous class of every indicator; the verdict (kinds, severity,
  state) is exactly what it was without this module.
- ``"verdict"``: as the specification's section 3 allows, a kind whose only
  evidence is contextual (anomalous indicators, no operational limit crossed)
  raises the state to DEVIATING and no further: it is not confirmed, counts
  no layer and no persistence, and adds nothing to the severity, so CSD and
  the dragon-king test are untouched by it. To be switched on only after a
  pre-registered validation on fresh healthy seeds has passed.
- ``"off"``: nothing is computed.

Set it with `DKRMM(..., context_mode=...)` or the environment variable
``DKRMM_CONTEXT_MODE``. Nothing is judged before WARMUP_TICK, when the demand
average is first full. Like the rest of DK-RMM this module only reads: it
can be late or wrong without changing anything about a run.
"""

from __future__ import annotations

import json
import math
import os
from collections import deque
from pathlib import Path
from statistics import NormalDist
from typing import Any, Deque, Dict, List, Optional

#: Per-indicator false-anomaly rate the cut-offs are calibrated to on
#: healthy runs (one-sided).
ALPHA = 0.005
#: The first tick a reading is judged: readings are made at ticks 1, 21, 41,
#: ...; the 60-tick window is first full at 61 and the 10-reading demand
#: average at 241.
WARMUP_TICK = 241
DEMAND_READINGS = 10
SEVERITY_CAP = 3.0
MODES = ("off", "report", "verdict")
DEFAULT_MODE = "report"
BASELINE_PATH = Path(__file__).with_name("context_baseline.json")


def z_gauss(alpha: float = ALPHA) -> float:
    return NormalDist().inv_cdf(1.0 - alpha)


def transform(name: str, x: float) -> float:
    """log1p of a non-negative value; the signed backlog trend as it is."""
    if name == "backlog_trend":
        return float(x)
    return math.log1p(max(0.0, float(x)))


def resolve_mode(mode: Optional[str]) -> str:
    m = (mode or os.environ.get("DKRMM_CONTEXT_MODE") or DEFAULT_MODE).strip().lower()
    if m not in MODES:
        raise ValueError(f"context mode must be one of {MODES}, not {m!r}")
    return m


def load_baseline(path: Optional[Path] = None) -> Dict[str, Any]:
    p = Path(path) if path is not None else BASELINE_PATH
    return json.loads(p.read_text(encoding="utf-8"))


def bin_of(edges: List[float], d: float) -> int:
    i = 0
    while i < len(edges) and d > edges[i]:
        i += 1
    return i


def z_of(model: Dict[str, Any], name: str, x: float, d: float, edges: List[float]) -> float:
    """The z-score of one value under one indicator's baseline model."""
    form = model["form"]
    if form == "anchored":
        th = float(model["threshold"])
        zs = float(model["z_star"])
        if th <= 0:
            return 0.0 if x <= 0 else zs * (1.0 + x)
        return zs * float(x) / th
    b = model["bins"][min(bin_of(edges, d), len(model["bins"]) - 1)]
    return (transform(name, x) - float(b["mean"])) / float(b["sd"])


class ContextModel:
    """
    Reads every indicator of a reading against the frozen healthy baseline.
    Keeps one thing between readings: the last DEMAND_READINGS demands.
    """

    def __init__(self, baseline: Optional[Dict[str, Any]] = None, mode: Optional[str] = None,
                 path: Optional[Path] = None) -> None:
        self.mode = resolve_mode(mode)
        self.error: Optional[str] = None
        self.baseline: Optional[Dict[str, Any]] = None
        if self.mode != "off":
            try:
                self.baseline = baseline if baseline is not None else load_baseline(path)
            except Exception as exc:          # no baseline: report that, judge nothing
                self.error = f"{type(exc).__name__}: {exc}"
        self._demand: Deque[float] = deque(maxlen=DEMAND_READINGS)

    @property
    def available(self) -> bool:
        return self.mode != "off" and self.baseline is not None

    @property
    def feeds_verdict(self) -> bool:
        return self.available and self.mode == "verdict"

    def read(self, tick: int, values: Dict[str, float], evaluable: Dict[str, bool],
             demand_per_tick: float) -> Dict[str, Any]:
        """
        One reading in context: per indicator its z, its cut-off z*, its class
        ("ordinary", "anomalous" or "not judged") and z / z* (capped at 3,
        shown for comparison with the operational exceedance; it feeds no
        severity in any mode).
        """
        self._demand.append(float(demand_per_tick or 0.0))
        out: Dict[str, Any] = {"mode": self.mode, "available": self.available,
                               "feeds_verdict": self.feeds_verdict}
        if not self.available:
            if self.error:
                out["error"] = self.error
            return out
        base = self.baseline
        d = sum(self._demand) / len(self._demand)
        judged = int(tick) >= WARMUP_TICK
        z: Dict[str, Optional[float]] = {}
        cls: Dict[str, str] = {}
        exceed: Dict[str, float] = {}
        anomalous: List[str] = []
        for name, model in base["indicators"].items():
            if not judged or not evaluable.get(name, False) or model.get("form") is None:
                z[name], cls[name], exceed[name] = None, "not judged", 0.0
                continue
            zi = z_of(model, name, float(values.get(name, 0.0)), d, base["edges"])
            zs = float(model["z_star"])
            z[name] = zi
            exceed[name] = max(0.0, min(SEVERITY_CAP, zi / zs))
            if zi > zs:
                cls[name] = "anomalous"
                anomalous.append(name)
            else:
                cls[name] = "ordinary"
        out.update({"demand": d, "judged": judged, "z": z,
                    "z_star": {n: m.get("z_star") for n, m in base["indicators"].items()},
                    "form": {n: m.get("form") for n, m in base["indicators"].items()},
                    "class": cls, "exceedance": exceed, "anomalous": anomalous,
                    "baseline_hash": base.get("config_hash")})
        return out


def plain(reading: Dict[str, Any]) -> Dict[str, Any]:
    """A reading for JSON: floats rounded, the per-indicator maps kept."""
    def r(v):
        return None if v is None else round(float(v), 4)
    out = dict(reading)
    for key in ("z", "z_star", "exceedance"):
        if key in out:
            out[key] = {k: r(v) for k, v in out[key].items()}
    if "demand" in out:
        out["demand"] = r(out["demand"])
    return out
