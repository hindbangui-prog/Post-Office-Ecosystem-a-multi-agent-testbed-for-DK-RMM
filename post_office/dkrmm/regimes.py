"""
The two communication regimes of the facility (2026-10-30, cloud evaluation).

A tick is **workless** when no task is open and no stage of the line has input
waiting (the stage inputs of `stopped_stages`); any other tick is **active**.
The message mix of the two regimes is almost disjoint: on workless ticks the
facility exchanges only its housekeeping (deadline checks, status reports,
storage checks), on active ticks the work itself.

`graph_divergence` is measured against the structural reference, which
describes the active regime. A window that straddles an idle-to-active or
active-to-idle transition is a blend of both regimes and diverges from that
reference although nothing is wrong. So the monitor also compares the window
with the regime-matched blend

    (1 - h) * active reference + h * workless reference

where h is the share of the window's messages sent on workless ticks, and the
workless reference is frozen: built once from healthy near-idle calibration
runs (`tools/calibrate_dkrmm_workless.py`) and never updated at run time.

A reading whose actual divergence exceeds the threshold but whose blend
divergence does not is "explained by the workless communication regime": the
actual value is reported, and it is not admitted as evidence. Nothing else
changes: the threshold, the severity, the kinds, the state rules, CSD and the
Dragon-King test.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional

from .indicators import weighted_jaccard

WORKLESS_REFERENCE_PATH = Path(__file__).with_name("workless_reference.json")
#: The reason a reading's divergence is not admitted as evidence.
REGIME_EXPLANATION = "explained by the workless communication regime"


def load_workless_reference(path: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    """The frozen workless reference, or None when there is none or its
    calibration did not show sufficient independent observations (then the
    monitor makes no regime check, as before 2026-10-30)."""
    p = Path(path) if path is not None else WORKLESS_REFERENCE_PATH
    try:
        ref = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(ref, dict) or not ref.get("shares"):
        return None
    if not (ref.get("sufficiency") or {}).get("sufficient", False):
        return None
    return ref


def mean_shares(windows) -> Dict[str, float]:
    windows = list(windows)
    base: Dict[str, float] = {}
    for window_map in windows:
        for edge, v in window_map.items():
            base[edge] = base.get(edge, 0.0) + v
    n = float(len(windows)) or 1.0
    return {e: v / n for e, v in base.items()}


def blend(active: Dict[str, float], workless: Dict[str, float], h: float) -> Dict[str, float]:
    """(1 - h) * active + h * workless, edge by edge."""
    return {e: (1.0 - h) * active.get(e, 0.0) + h * workless.get(e, 0.0)
            for e in set(active) | set(workless)}


def divergence(shares: Dict[str, float], reference: Dict[str, float]) -> float:
    return max(0.0, min(1.0, 1.0 - weighted_jaccard(shares, reference)))
