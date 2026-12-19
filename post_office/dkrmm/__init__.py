"""
DK-RMM: the Dragon-King Runtime Monitoring Model.

Version 2. An independent observer of collective runtime
behaviour. It reads the event stream and the state of the building, computes
indicators grouped into eight evidence kinds across five layers of the
facility (decisions, coordination, resources, flow, service), compares each
with a justified threshold (`thresholds.py`), looks for the statistics of a
system approaching a critical point, and names the condition the ecosystem is
in: for a person to confirm or reject, never for the system to act on by
itself. Design: docs/dkrmm-v2-design.md; report: docs/dkrmm-v2-report.md.

    from post_office.dkrmm import DKRMM

    monitor = DKRMM(eco).attach()
    for _ in range(600):
        eco.step()
        monitor.tick()
    monitor.state()

Nothing in `post_office` imports this package, and nothing in this package
writes to anything in `post_office`. That is the point of it.
"""

from .indicators import (BASE_INDICATORS, DERIVED_INDICATORS, INDICATOR_META,
                         INDICATOR_NAMES, INDICATORS, KIND_NAMES, KINDS, LAYERS,
                         MEMBERS, BehaviouralIndicators, compute_indicators)
from .monitor import DKRMM, Assessment
from .operations import snapshot_state
from .record import (build_record, compare_records, series_of, states_of,
                     transitions_of, write_record)
from .criticality import Criticality, csd_at, dragon_king_at, rct_at, stage_at
from .states import DiscoveryStatus, OperationalState

__all__ = [
    "BASE_INDICATORS", "DERIVED_INDICATORS", "DKRMM", "Assessment",
    "BehaviouralIndicators", "Criticality", "DiscoveryStatus",
    "INDICATORS", "INDICATOR_META", "INDICATOR_NAMES", "KINDS", "KIND_NAMES",
    "LAYERS", "MEMBERS", "OperationalState",
    "build_record", "compare_records", "compute_indicators", "csd_at",
    "dragon_king_at", "rct_at", "series_of", "snapshot_state", "stage_at", "states_of",
    "transitions_of", "write_record",
]
