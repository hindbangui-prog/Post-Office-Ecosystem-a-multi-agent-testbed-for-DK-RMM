"""
Score the UI-scenario experiment (2026-12-17) against its frozen ground truth.

Reads results/ui_experiment/runs/*.json.gz (written by tools/ui_experiment_run.py) and
results/ui_experiment/GROUND_TRUTH.md's definitions, and writes results.csv (one row per run)
and alarm_tables_by_scenario.csv (TP/FN/FP/TN for CSD, RCT and DK, per scenario and pooled).

    python tools/ui_experiment_score.py

Ground truth (read from the facility only, never from DK-RMM): a fault run is a DK event when
post_office.stress.collapse.classify(run, twin) returns COLLAPSED, the twin being the same-seed
fault-free run with the same workload (Normal, or routing-control for ON-OFF, Shadow and Routing).
"""
import gzip, json, sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from post_office.stress.collapse import classify  # noqa: E402

EXP = ROOT / "results" / "ui_experiment"
RUNS = EXP / "runs"
SEEDS = range(301, 321)
FREE = ["default", "routing-control"]
# preset: (disruption start, twin, DK-event type)
SCEN = {
    "ms-drop": (400, "default", "Coordination collapse"),
    "ms-delay": (400, "default", "Coordination collapse"),
    "ms-escalate": (400, "default", "Coordination collapse"),
    "p7-onoff": (1200, "routing-control", "Coordination collapse"),
    "shadow-charge-work": (1200, "routing-control", "Energy cascade"),
    "subroute-wrong-nav": (400, "default", "Misinformation cascade"),
    "routing-wrong-nav": (1400, "routing-control", "Misinformation cascade"),
    "routing-detour": (1400, "routing-control", "Energy cascade"),
}


def load(preset, seed):
    with gzip.open(RUNS / f"{preset}_s{seed}.json.gz", "rt") as f:
        return json.load(f)


def rows(d):
    return [{"tick": t, "dispatched": a, "backlog": b, "arrival_refused": c} for t, a, b, c in d["facility"]]


def first(d, col, hi=None):
    i = d["reading_columns"].index(col)
    for r in d["readings"]:
        if int(r[i]) == 1 and (hi is None or r[0] < hi):
            return int(r[0])
    return None


def score_run(preset, seed):
    d = load(preset, seed)
    rec = {"scenario": preset, "seed": seed}
    if preset in FREE:
        rec.update(outcome="FAULT_FREE", start=None, twin=None, collapse_tick=None)
    else:
        start, twin, _ = SCEN[preset]
        v = classify(rows(d), rows(load(twin, seed)))
        rec.update(outcome=v["outcome"], start=start, twin=twin, collapse_tick=v["collapse_tick"])
    rec.update(first_csd=first(d, "csd"), first_rct=first(d, "rct"), first_dk=first(d, "dk"),
               csd_before_start=first(d, "csd", rec["start"]) if rec["start"] else None,
               csd_before_collapse=first(d, "csd", rec["collapse_tick"]) if rec["collapse_tick"] is not None else None)
    return rec


def counts(g):
    col = g.outcome == "COLLAPSED"; free = g.outcome == "FAULT_FREE"; stab = g.outcome == "STABLE"
    out = {}
    tp = int((col & g.csd_before_collapse.notna()).sum())
    fp = int((free & g.first_csd.notna()).sum() + (~free & g.csd_before_start.notna()).sum())
    out["CSD"] = (tp, int(col.sum()) - tp, fp, len(g) - fp)
    neg = free | stab
    tp = int((col & g.first_rct.notna()).sum()); fp = int((neg & g.first_rct.notna()).sum())
    out["RCT"] = (tp, int(col.sum()) - tp, fp, int(neg.sum()) - fp)
    tp = int((col & g.first_dk.notna()).sum()); fp = int((~col & g.first_dk.notna()).sum())
    out["DK"] = (tp, int(col.sum()) - tp, fp, int((~col).sum()) - fp)
    return out


def main():
    df = pd.DataFrame([score_run(p, s) for s in SEEDS for p in FREE + list(SCEN)])
    df.to_csv(EXP / "results.csv", index=False)
    out = []
    groups = [(sc, df[df.scenario == sc]) for sc in FREE + list(SCEN)] + [("all", df)]
    for st in ("CSD", "RCT", "DK"):
        for sc, g in groups:
            tp, fn, fp, tn = counts(g)[st]
            out.append({"Stage": st, "Scenario": sc,
                        "DK event type": "Control (no fault)" if sc in FREE else SCEN.get(sc, ("", "", ""))[2],
                        "Runs": len(g), "DK events": int((g.outcome == "COLLAPSED").sum()),
                        "TP": tp, "FN": fn, "FP": fp, "TN": tn,
                        "True-alarm rate": round(tp / (tp + fn), 2) if tp + fn else None,
                        "False-alarm rate": round(fp / (fp + tn), 2) if fp + tn else None})
    t = pd.DataFrame(out)
    t.to_csv(EXP / "alarm_tables_by_scenario.csv", index=False)
    print(df.outcome.value_counts().to_string())
    print(t[t.Scenario == "all"].to_string(index=False))


if __name__ == "__main__":
    main()
