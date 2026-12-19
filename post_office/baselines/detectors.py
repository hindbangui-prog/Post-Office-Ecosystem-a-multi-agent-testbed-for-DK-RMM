"""
The four baseline detectors (see the package docstring and docs/baselines.md).

A reading is a mapping with `values` (indicator -> value) and `evaluable`
(indicator -> bool), as DK-RMM v2's `BehaviouralIndicators` carries them. An
indicator that is not evaluable at a reading is read as its healthy mean
(standardised value 0), never as a zero, so a missing read cannot raise or
hide an alarm.

Standardisation: z = (value - mean) / scale, with the mean and standard
deviation from the healthy calibration readings. Many indicators are exactly
0 on every healthy reading; their deviation is 0, so the scale has a floor:
a tenth of the indicator's v2 threshold when that threshold is above 0, and
0.1 otherwise (most such indicators are shares in [0, 1], where 0.1 is a
tenth of the range). The floor is stated, fixed before any held-out run was
read, and the same for every detector.

Calibration rule (the same as DK-RMM v2's, `dkrmm/thresholds.py`): a
detector's alarm level is the largest statistic it produced on the healthy
calibration runs, and it alarms strictly above it.
"""

from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from ..dkrmm import thresholds as T
from ..dkrmm.indicators import INDICATOR_META

Reading = Mapping[str, Any]


def feature_names() -> Tuple[str, ...]:
    """The 56 v2 indicators, in registry order: the baselines' input vector."""
    return tuple(INDICATOR_META)


def _threshold(name: str) -> float:
    th = T.THRESHOLDS.get(name)
    return float(th.value) if th is not None else 0.0


class Standardiser:
    """Healthy mean and floored scale per indicator."""

    def __init__(self, names: Sequence[str]) -> None:
        self.names = tuple(names)
        self.mean: Dict[str, float] = {n: 0.0 for n in self.names}
        self.scale: Dict[str, float] = {n: 1.0 for n in self.names}

    def fit(self, readings: Iterable[Reading]) -> "Standardiser":
        sums = {n: 0.0 for n in self.names}
        sq = {n: 0.0 for n in self.names}
        cnt = {n: 0 for n in self.names}
        for r in readings:
            vals, ok = r.get("values") or {}, r.get("evaluable") or {}
            for n in self.names:
                if ok.get(n, n in vals) and n in vals:
                    v = float(vals[n] or 0.0)
                    sums[n] += v
                    sq[n] += v * v
                    cnt[n] += 1
        for n in self.names:
            c = cnt[n]
            mu = sums[n] / c if c else 0.0
            var = max(0.0, sq[n] / c - mu * mu) if c else 0.0
            th = _threshold(n)
            floor = 0.1 * th if th > 0 else 0.1
            self.mean[n] = mu
            self.scale[n] = max(math.sqrt(var), floor)
        return self

    def z(self, reading: Reading) -> List[float]:
        vals, ok = reading.get("values") or {}, reading.get("evaluable") or {}
        out = []
        for n in self.names:
            if n in vals and ok.get(n, True):
                out.append((float(vals[n] or 0.0) - self.mean[n]) / self.scale[n])
            else:
                out.append(0.0)
        return out


class Detector:
    """A streaming detector: `fit` on healthy runs, then `reset` and `step` per run."""

    name = "detector"

    def __init__(self) -> None:
        self.level: float = float("inf")

    # -- per-run state
    def reset(self) -> None:  # pragma: no cover - trivial
        pass

    def statistic(self, reading: Reading) -> float:  # pragma: no cover - abstract
        raise NotImplementedError

    def step(self, reading: Reading) -> Tuple[bool, float]:
        s = self.statistic(reading)
        return s > self.level, s

    # -- calibration, the v2 rule
    def fit(self, runs: Sequence[Sequence[Reading]]) -> "Detector":
        top = -float("inf")
        for run in runs:
            self.reset()
            for r in run:
                top = max(top, self.statistic(r))
        self.level = top if top > -float("inf") else 0.0
        self.reset()
        return self

    def describe(self) -> Dict[str, Any]:
        return {"name": self.name, "level": self.level}


class StaticThreshold(Detector):
    """Alarm when any evaluable indicator is above its v2 threshold (no calibration)."""

    name = "static_threshold"

    def __init__(self) -> None:
        super().__init__()
        self.level = 0.0

    def statistic(self, reading: Reading) -> float:
        vals, ok = reading.get("values") or {}, reading.get("evaluable") or {}
        return float(sum(1 for n, v in vals.items()
                         if n in T.THRESHOLDS and ok.get(n, True)
                         and float(v or 0.0) > _threshold(n)))

    def fit(self, runs: Sequence[Sequence[Reading]]) -> "Detector":
        self.level = 0.0  # the v2 thresholds are already the healthy maxima
        return self


class _Charted(Detector):
    def __init__(self, names: Sequence[str]) -> None:
        super().__init__()
        self.names = tuple(names)
        self.std = Standardiser(self.names)
        self.state = [0.0] * len(self.names)

    def reset(self) -> None:
        self.state = [0.0] * len(self.names)

    def fit(self, runs: Sequence[Sequence[Reading]]) -> "Detector":
        self.std.fit(r for run in runs for r in run)
        return super().fit(runs)


class CUSUM(_Charted):
    """One-sided CUSUM per indicator: S = max(0, S + z - k); statistic max S."""

    name = "cusum"

    def __init__(self, names: Sequence[str], k: float = 0.5) -> None:
        super().__init__(names)
        self.k = float(k)

    def statistic(self, reading: Reading) -> float:
        zs = self.std.z(reading)
        self.state = [max(0.0, s + z - self.k) for s, z in zip(self.state, zs)]
        return max(self.state) if self.state else 0.0

    def describe(self) -> Dict[str, Any]:
        return {**super().describe(), "k": self.k}


class EWMA(_Charted):
    """EWMA chart per indicator: e = lam z + (1 - lam) e; statistic max e."""

    name = "ewma"

    def __init__(self, names: Sequence[str], lam: float = 0.2) -> None:
        super().__init__(names)
        self.lam = float(lam)

    def statistic(self, reading: Reading) -> float:
        zs = self.std.z(reading)
        self.state = [self.lam * z + (1.0 - self.lam) * e for e, z in zip(self.state, zs)]
        return max(self.state) if self.state else 0.0

    def describe(self) -> Dict[str, Any]:
        return {**super().describe(), "lambda": self.lam}


class IsolationForestDetector(Detector):
    """scikit-learn's Isolation Forest on the standardised vector; statistic -score_samples."""

    name = "isolation_forest"

    def __init__(self, names: Sequence[str], trees: int = 200, seed: int = 0) -> None:
        super().__init__()
        self.names = tuple(names)
        self.std = Standardiser(self.names)
        self.trees, self.seed = int(trees), int(seed)
        self.model: Optional[Any] = None

    def fit(self, runs: Sequence[Sequence[Reading]]) -> "Detector":
        from sklearn.ensemble import IsolationForest  # optional dependency

        flat = [r for run in runs for r in run]
        self.std.fit(flat)
        X = [self.std.z(r) for r in flat]
        self.model = IsolationForest(n_estimators=self.trees, random_state=self.seed).fit(X)
        scores = -self.model.score_samples(X)
        self.level = float(max(scores)) if len(scores) else 0.0
        return self

    def statistic(self, reading: Reading) -> float:
        assert self.model is not None, "fit first"
        return float(-self.model.score_samples([self.std.z(reading)])[0])

    def statistics(self, readings: Sequence[Reading]) -> List[float]:
        """A run's statistics in one call (the forest is stateless per reading)."""
        if not readings:
            return []
        return [float(s) for s in -self.model.score_samples([self.std.z(r) for r in readings])]

    def describe(self) -> Dict[str, Any]:
        return {**super().describe(), "trees": self.trees, "seed": self.seed}


DETECTORS: Tuple[str, ...] = ("static_threshold", "cusum", "ewma", "isolation_forest")


def build_detectors(names: Optional[Sequence[str]] = None) -> Dict[str, Detector]:
    feats = feature_names()
    made: Dict[str, Detector] = {
        "static_threshold": StaticThreshold(),
        "cusum": CUSUM(feats),
        "ewma": EWMA(feats),
        "isolation_forest": IsolationForestDetector(feats),
    }
    return {k: v for k, v in made.items() if names is None or k in names}


def run_detector(det: Detector, readings: Sequence[Reading]) -> List[Tuple[bool, float]]:
    """A whole run through one fitted detector, from a fresh state."""
    det.reset()
    if isinstance(det, IsolationForestDetector):
        return [(s > det.level, s) for s in det.statistics(readings)]
    return [det.step(r) for r in readings]
