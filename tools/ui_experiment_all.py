"""
Run the whole UI-scenario experiment: 10 scenarios x 20 seeds (301-320) x 4,400 ticks.

    python tools/ui_experiment_all.py                 # all 200 runs, one per CPU core
    python tools/ui_experiment_all.py --jobs 4
    python tools/ui_experiment_all.py --scenario ms-drop --seeds 301 302

Each run is written to results/ui_experiment/runs/<scenario>_s<seed>.json.gz by
`tools/ui_experiment_run.py`; a run whose file is already there is skipped, so
delete the files you want to run again. Then score them with
`python tools/ui_experiment_score.py`.
"""
import argparse
import os
import sys
import time
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ui_experiment_run as one  # noqa: E402

SCENARIOS = ["default", "routing-control", "ms-drop", "ms-delay", "ms-escalate", "p7-onoff",
             "shadow-charge-work", "subroute-wrong-nav", "routing-wrong-nav", "routing-detour"]
SEEDS = list(range(301, 321))


def _job(job):
    preset, seed, ticks = job
    start = time.time()
    path = one.save(preset, seed, ticks)
    return f"{path.name} ({time.time() - start:.0f} s)"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scenario", nargs="+", default=SCENARIOS, choices=SCENARIOS)
    ap.add_argument("--seeds", nargs="+", type=int, default=SEEDS)
    ap.add_argument("--ticks", type=int, default=one.TICKS)
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    a = ap.parse_args()
    jobs = [(p, s, a.ticks) for p in a.scenario for s in a.seeds]
    print(f"{len(jobs)} runs, {a.jobs} at a time", flush=True)
    with Pool(a.jobs) as pool:
        for n, line in enumerate(pool.imap_unordered(_job, jobs), 1):
            print(f"[{n}/{len(jobs)}] {line}", flush=True)


if __name__ == "__main__":
    main()
