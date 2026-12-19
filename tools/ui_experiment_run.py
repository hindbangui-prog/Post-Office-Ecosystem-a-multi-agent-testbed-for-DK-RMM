"""
UI-scenario experiment: one run of a page scenario, recording
per tick the facility quantities the collapse criterion reads (stress/collapse.py) and
per reading DK-RMM's stages. DK-RMM never reads the facility rows; the ground truth
never reads DK-RMM.

    python tools/ui_experiment_run.py <preset> <seed> [ticks]
"""
import contextlib, gzip, io, json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]  # project root (this file is in tools/)
sys.path.insert(0, str(ROOT))
OUT = ROOT / "results" / "ui_experiment" / "runs"
TICKS = 4400


def run(preset: str, seed: int, ticks: int = TICKS):
    from post_office.api.runner import SimulationRunner
    facility, readings, last = [], [], None
    with contextlib.redirect_stdout(io.StringIO()):
        r = SimulationRunner(preset=preset, rules_only=True, seed=seed, tick_seconds=0)
        eco = r.eco
        eco.start()
        # Dispatched as measure.Collector counts it: parcels on each van_departed event.
        disp = [0]
        def observe(event):
            if event.topic == "van_departed":
                disp[0] += int((event.detail or {}).get("parcels", 0) or 0)
        eco.logger.subscribe(observe)
        last_ref = int(getattr(eco.generator, "refused", 0) or 0)
        while eco.world.tick < ticks and r._tick():
            t = int(eco.world.tick)
            ref = int(getattr(eco.generator, "refused", 0) or 0)
            facility.append([t, disp[0], len(eco.env.parcels), ref - last_ref])
            disp[0], last_ref = 0, ref
            a = r.monitor.history[-1] if r.monitor.history else None
            if a is not None and a is not last:
                dk = a.dk or {}
                readings.append([int(a.tick), a.state.value, int(bool(dk.get("csd"))),
                                 int(bool(dk.get("rct"))), int(bool(dk.get("dragon_king"))),
                                 dk.get("warning"), "".join(dk.get("rct_dimensions") or []),
                                 "".join(dk.get("dk_dimensions") or []), int(bool(dk.get("warming_up")))])
                last = a
    return {"preset": preset, "seed": seed, "ticks": ticks,
            "facility_columns": ["tick", "dispatched", "backlog", "arrival_refused"],
            "facility": facility,
            "reading_columns": ["tick", "state", "csd", "rct", "dk", "warning", "rct_dims", "dk_dims", "warming_up"],
            "readings": readings}


def save(preset: str, seed: int, ticks: int = TICKS, out_dir: Path = OUT) -> Path:
    """Run one (scenario, seed) and write it, unless its file is already there."""
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{preset}_s{seed}.json.gz"
    if not out.exists():
        data = run(preset, seed, ticks)
        tmp = Path(str(out) + ".part")
        with gzip.open(tmp, "wt") as f:
            json.dump(data, f)
        tmp.replace(out)
    return out


if __name__ == "__main__":
    preset, seed = sys.argv[1], int(sys.argv[2])
    ticks = int(sys.argv[3]) if len(sys.argv) > 3 else TICKS
    print("done", save(preset, seed, ticks).name, flush=True)
