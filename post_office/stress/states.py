"""
The four-state view of DK-RMM for the study scenarios.

DK-RMM's five states (STABLE, DEVIATING, UNSTABLE, RCT, RECOVERY) are the
Normal scenario's. The study scenarios (the C2-NEAR conditions and the four
collapse scenarios) present four: STABLE, DEVIATING, UNSTABLE and RCT.
RECOVERY, the monitor's name for a window back at baseline right after an
escalated window, is shown as STABLE in every study view: the live strip,
the study blocks of `/summary`, the measurement's four-state summary, the
results page and the drivers' printed tables. This is a view and nothing
more: the monitor under `post_office/dkrmm/` is untouched, its history, its
record (`dkrmm.json`, `monitor.history`) and the Normal page keep the five
states, and every study artefact that shows the four states keeps the
monitor's own word beside them (`raw_state`, `dkrmm_state`, the raw block).

The live page shows three more words on every scenario, the stages of
`dkrmm/criticality.py`: CSD (the monitor's evidence state UNSTABLE, since
2026-12-17), RCT (a
persistent departure from the healthy regime) and DK (a Dragon King). So a run on the page reads
STABLE, DEVIATING, CSD, RCT or DK (`STUDY_STATES`, `study_state`).
Like the fold, it is a view.
"""

from __future__ import annotations

from typing import Any, Dict, Mapping, Optional

#: The states a study view shows, in the monitor's severity order.
FOUR_STATES = ("STABLE", "DEVIATING", "UNSTABLE", "RCT")

#: The monitor's word that the view folds, and what it is shown as.
FOLDED = {"RECOVERY": "STABLE"}


def four_state(name: Any) -> Any:
    """
    The four-state name of a monitor state: RECOVERY becomes STABLE, the
    other four pass through. None and "" (no reading yet) pass through too,
    so a caller can map a current state that may be absent.
    """
    if name is None:
        return None
    key = str(getattr(name, "value", name))     # the monitor's enum, or its word
    return FOLDED.get(key, key)


#: The words of the live page (2026-10-31): three states of DK-RMM in order,
#: each only after the one before it: CSD, the early warning (critical
#: slowing down on the precursor evidence); RCT, the Runtime Critical
#: Transition (a damage event that starts after a CSD); DK, the RCT's damage
#: event become extreme. The monitor's own RCT word (its older rule) is
#: shown as UNSTABLE. FOUR_STATES, the view the measurement and results
#: keep, is unchanged.
DK_STATE = "DK"
RCT_STATE = "RCT"
CSD_STATE = "CSD"
#: Since 2026-12-17 CSD is UNSTABLE, so the page's chain is
#: STABLE -> DEVIATING -> CSD -> RCT -> DK.
STUDY_STATES = ("STABLE", "DEVIATING", CSD_STATE, RCT_STATE, DK_STATE)


def dk_state(name: Any, dragon: Any, warning: Any = False, rct: Any = False,
             slowing: Any = False) -> Any:
    """
    The page's word for one reading, the highest that holds
    (`dkrmm/criticality.py`):

    - DK when a Dragon King is under way (`dragon`: `criticality.dragon_king_at`);
    - RCT when a persistent departure is under way (`rct`: `criticality.rct_at`);
    - CSD when the evidence state is UNSTABLE (`warning`:
      `criticality.csd_at`, or the monitor's word UNSTABLE; 2026-12-17);
    - otherwise the monitor's word. (`slowing`, the removed SD step, is
      accepted and ignored by callers that still pass it.)
    """
    if name is None:
        return None
    key = str(getattr(name, "value", name))
    if bool(dragon):
        return DK_STATE
    if bool(rct):
        return RCT_STATE
    if bool(warning) or key == "UNSTABLE":
        return CSD_STATE
    return key


def study_state(name: Any, dragon: Any = False, warning: Any = False, rct: Any = False,
                slowing: Any = False) -> Any:
    """The live page's word for a study reading: RECOVERY folded, then `dk_state`."""
    return dk_state(four_state(name), dragon, warning, rct, slowing)


def four_state_counts(counts: Optional[Mapping[str, Any]]) -> Dict[str, int]:
    """
    The monitor's `counts` (a state name to how many assessments) with
    RECOVERY folded into STABLE, one entry per state of `FOUR_STATES`, in
    that order. Unknown keys are kept after them, so nothing is lost.
    """
    out: Dict[str, int] = {state: 0 for state in FOUR_STATES}
    for key, value in (counts or {}).items():
        mapped = four_state(key)
        out[mapped] = out.get(mapped, 0) + int(value or 0)
    return out


def study_state_counts(words: Any) -> Dict[str, int]:
    """
    How many readings of each `STUDY_STATES` word, in that order, from the
    study words of a sequence (unknown words kept after them).
    """
    out: Dict[str, int] = {state: 0 for state in STUDY_STATES}
    for word in words or ():
        out[str(word)] = out.get(str(word), 0) + 1
    return out


__all__ = ["CSD_STATE", "DK_STATE", "FOLDED", "FOUR_STATES", "RCT_STATE", "STUDY_STATES", "dk_state",
           "four_state", "four_state_counts", "study_state", "study_state_counts"]
