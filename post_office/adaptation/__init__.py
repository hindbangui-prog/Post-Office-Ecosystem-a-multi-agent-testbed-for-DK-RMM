"""
An optional automatic response to DK-RMM's readings.

Resilience means absorbing a shock, adapting and recovering, and DK-RMM only
observes. This package closes the loop as a MAPE-K controller,
switched off by default so every observer-only result stays as it was:

- **Monitor, Analyse**: DK-RMM v2, unchanged. Its readings (state, evidence
  kinds, the early warning, zone alarms) are the only input.
- **Plan**: `AutoResponder`'s rules (`PLAN`), one mitigation per kind of
  evidence, each applied once per episode.
- **Execute**: through the supervisor's own standing orders
  (`SupervisorAgent.set_policy`, logged as `policy_changed`), logged as
  `auto_response`.
- **Knowledge**: DK-RMM's thresholds and frozen references.

After `hold` consecutive STABLE readings every mitigation is undone (the
original policy values restored).
"""

from .responder import PLAN, AutoResponder

__all__ = ["PLAN", "AutoResponder"]
