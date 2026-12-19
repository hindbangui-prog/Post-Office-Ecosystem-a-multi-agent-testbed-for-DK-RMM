"""
Run the post office ecosystem from the command line. Every agent is rule-based.

    python main.py --ticks 300 --seed 1             a headless run of the NORMAL scenario
    python main.py --log run.jsonl                  the same, with the event log on disk
    python main.py --api                            the live page and API on 127.0.0.1:8000
    python main.py --api --port 8001                the same, on another port
    python main.py --api --no-record                the same, with nothing written to disk
    python main.py --api --experiment-dir results/m_s_drop/live --stop-at 2800
                                                    each run started in the page is kept
                                                    as an experiment run and stops at 2800

The run is the NORMAL scenario, watched by DK-RMM; the summary and the
monitor's state are printed as JSON at the end.

`--api` serves the live page and the API over one run that starts
paused at tick 0 (`--start` sets it going at once). `--ticks` does not apply to it.
The served run keeps DK-RMM's record and each RCT with its cause under
`results/live/` (`dkrmm/<run>.json`, `rct/<run>/<tick>.json`), or under
`--record-dir PATH`; `--no-record` writes neither. Both apply to `--api` only.

`--experiment-dir PATH` (with `--api`) keeps each run started from the page on a
collapse scenario or its N control (`c2near-n`, `default`) as an experiment run
directory, `PATH/<scenario>/s<seed>` (`post_office/observability/experiment.py`),
in the layout `tools/run_collapse_scenarios.py` writes; it needs `--stop-at N`,
the tick the run stops at by itself. Without these options nothing changes.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Optional, Sequence

from post_office.config.settings import normal_config  # noqa: E402
from post_office.dkrmm import DKRMM  # noqa: E402
from post_office.simulation import build  # noqa: E402

#: Where `--api` keeps DK-RMM's record and the RCTs unless told otherwise.
RECORD_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results", "live")


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Post office ecosystem (rule-based agents) and DK-RMM")
    parser.add_argument("--ticks", type=int, default=600, help="ticks to run (default 600)")
    parser.add_argument("--seed", type=int, default=1, help="random seed (default 1)")
    parser.add_argument("--api", action="store_true",
                        help="serve the live page and API instead of running to the end")
    parser.add_argument("--host", default="127.0.0.1", help="API host (default 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="API port (default 8000)")
    parser.add_argument("--start", action="store_true",
                        help="with --api: start ticking at once rather than paused")
    parser.add_argument("--log", default=None, help="write the JSONL event log here")
    parser.add_argument("--record-dir", default=RECORD_DIR,
                        help="with --api: keep DK-RMM's record and each RCT here "
                             "(default results/live)")
    parser.add_argument("--no-record", action="store_true",
                        help="with --api: write no DK-RMM record and no RCT files")
    parser.add_argument("--experiment-dir", default=None,
                        help="with --api: keep each run started from the page on a collapse "
                             "scenario or its N control as an experiment run directory here")
    parser.add_argument("--stop-at", type=int, default=None,
                        help="with --api: the tick every run stops at by itself "
                             "(required with --experiment-dir)")
    args = parser.parse_args(argv)
    if args.experiment_dir and args.stop_at is None:
        parser.error("--experiment-dir needs --stop-at (the run length, e.g. 2800)")
    if args.experiment_dir:
        refused = os.path.normcase(os.path.abspath(os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "results", "normal")))
        target = os.path.normcase(os.path.abspath(args.experiment_dir))
        if target == refused or target.startswith(refused + os.sep):
            parser.error("--experiment-dir must not be under results/normal")
    return args


def run(ticks: int, seed: int, log: Optional[str]) -> int:
    if log:
        os.makedirs(os.path.dirname(os.path.abspath(log)), exist_ok=True)
    eco = build(seed, config=normal_config(), log_path=log, scenario="normal")
    monitor = None
    try:
        monitor = DKRMM(eco).attach()
        eco.start()
        for _ in range(int(ticks)):
            eco.step()
            monitor.tick()
        print(json.dumps(eco.summary(), indent=1, default=str))
        print(json.dumps(monitor.state(), indent=1, default=str))
    finally:
        if monitor is not None:
            monitor.close()
        eco.close()
    return 0


def run_api(seed: int, log: Optional[str], host: str = "127.0.0.1",
            port: int = 8000, start: bool = False,
            record_dir: Optional[str] = None, experiment_dir: Optional[str] = None,
            stop_at: Optional[int] = None) -> int:
    from post_office.api.server import serve

    serve(host=host, port=port, seed=seed, log_path=log, start=start,
          record_dir=record_dir, experiment_dir=experiment_dir, stop_at=stop_at)
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    if args.api:
        return run_api(args.seed, args.log, host=args.host, port=args.port,
                       start=args.start,
                       record_dir=None if args.no_record else args.record_dir,
                       experiment_dir=args.experiment_dir, stop_at=args.stop_at)
    return run(args.ticks, args.seed, args.log)


if __name__ == "__main__":
    sys.exit(main())
