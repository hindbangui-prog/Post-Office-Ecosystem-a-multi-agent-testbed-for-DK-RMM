"""
The live page, and the contract it is written against.

`live.html` is the shell served at `GET /`: the run line, the controls, and
the panes (the floor, DK-RMM, runtime communication, the event trajectory and
the RCT log). `floor.html` is the floor and the fleet, carried inside the shell's
first pane. `live.py` fills both from what the runner published; `views.py`
says what a frame and the building look like.

The contract, in full:

    GET  /summary, /frame, /events, /taxonomy,
         /dkrmm/state, /dkrmm/series, /dkrmm/indicators     polled by the page
    WS   /ws             {"type":"hello", state}   the state on connect
                         {"type":"tick",  ...}     one per tick, with counters
                         {"type":"event", ...}     every logged event, live
                         {"type":"reset", run_id}  the ecosystem was rebuilt

Every event carries `tick`, `category`, `topic`, `actor`, `target` and
`correlation_id`, so a page can group by parcel or filter by agent without
knowing anything about post offices.
"""

from __future__ import annotations

import os

HERE = os.path.dirname(os.path.abspath(__file__))
