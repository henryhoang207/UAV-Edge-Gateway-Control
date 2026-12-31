"""Section 5.3: the simulated confirmation rules without the simulator faults (docs/simulator_faults.md).

From the repo root, with Python 3.12 as for the conference results (see run/double_booking.py):
    python -m run.confirmation_rules --workers 30
    python -m run.confirmation_rules --summary    # only judge the saved results again (any version)

Written and committed before the run:
- Episodes: SSD on the sustained tropical load, seeds 100-129, with the three rules of run/paper_experiments.py:
    any_2     two views with a detection (the default)
    strong_2  two views with a confidence of at least 0.55
    any_3     three views with a detection, and early termination only after three strong ones
- First as published: the means over the seeds must equal runs/paper/confirmation_rules.csv in every digit saved there,
  else the run stops. (The paper kept only these means.) Then in event mode, which has neither fault. An episode there
  is invalid if a drone is on two flights at once, a task is not served or a stop is served twice.
- The paper's sentence holds if the recall of strong_2 and the recall and F1 of any_3 stay within 0.01 of the published
  ones, and any_3 still costs waiting time: the 95 % interval of its extra wait over any_2 lies above 0 (paired
  bootstrap over the seeds, 5,000 resamples, seed 0).

Evidence type: simulated. Results go to
runs/corrected/confirmation_rules. Exit code 0 = the runs are valid, whatever they
show.
"""

from __future__ import annotations

import argparse
import random
import statistics
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Any

from run.double_booking import SEEDS, SSD, read_csv
from run.fleet_tables import paired_ci, result_row
from run.reference_check import ROOT, WORKLOADS  # heavier imports are in the functions, to save memory

TROPICAL = "osm_tropical_sustained"
# Our name of a rule, and its name in the paper's file. Then the fields compared, with the digits saved there.
RULES = {"any_2": "any_2 (>=2 det)", "strong_2": "strong_2 (>=2 >=0.55)", "any_3": "any_3 (>=3 det, ee=3)"}
SAVED = {"precision": 4, "recall": 4, "fpr": 4, "confirmation_f1": 4, "mean_wait_s": 2}


def run_job(job: tuple[str, str, int]) -> dict[str, Any]:
    from app.services.paper_eval import PAPER_POLICIES, run_paper_episode
    from config import THERMAL_EDGE
    from edge.thermal_model import ThermalParams, VisionCalibration

    setting, rule, seed = job
    reports, span_s, interval_s, drones, ambient_c = WORKLOADS[TROPICAL]
    vision = VisionCalibration.from_json(ROOT / "runs/paper/vision_calibration.json")
    episode, details = run_paper_episode(
        {s.policy_id: s for s in PAPER_POLICIES}[SSD],
        workload=TROPICAL,
        seed=seed,
        n_reports=reports,
        span_s=span_s,
        interval_s=interval_s,
        n_drones=drones,
        t_ambient_c=ambient_c,
        thermal_params=ThermalParams.from_json(ROOT / "runs/paper/thermal_params.json"),
        vision_cal=replace(vision, confirm_rule=rule),
        thermal_cfg=replace(THERMAL_EDGE, early_exit_min_hits=3) if rule == "any_3" else THERMAL_EDGE,
        return_details=True,
        gateway_mode="conference" if setting == "published" else "event",
    )
    return {"rule": rule} | result_row(episode, details)


def means(rows: list[dict[str, Any]], rule: str) -> dict[str, float]:
    """Means over the seeds, rounded as in the paper's file."""
    mine = [r for r in rows if r["rule"] == rule]
    return {k: round(sum(float(r[k]) for r in mine) / len(mine), digits) for k, digits in SAVED.items()}


def saved_means() -> dict[str, dict[str, float]]:
    rows = read_csv(ROOT / "runs/paper/confirmation_rules.csv")
    simulated = {r["rule"]: r for r in rows if r["source"] == "sim_tropical_cta_30seed"}
    column = {"confirmation_f1": "f1"}
    return {rule: {k: float(simulated[name][column.get(k, k)]) for k in SAVED} for rule, name in RULES.items()}


def why_invalid(setting: str, rows: list[dict[str, Any]]) -> list[str]:
    if setting == "published":
        ours, saved = {rule: means(rows, rule) for rule in RULES}, saved_means()
        return [f"published {rule}: {ours[rule]}, saved {saved[rule]}" for rule in RULES if ours[rule] != saved[rule]]
    faults = ("double_booked", "views_repeated")
    return [
        f"corrected {row['rule']} seed {row['seed']}: overlap, repeated view or unserved task"
        for row in rows
        if any(int(row[k]) for k in faults) or int(row["tasks_served"]) != int(row["tasks_total"])
    ]


def judge(rows: list[dict[str, Any]]) -> dict[str, Any]:
    old, new = saved_means(), {rule: means(rows, rule) for rule in RULES}
    waits = {rule: {int(r["seed"]): float(r["mean_wait_s"]) for r in rows if r["rule"] == rule} for rule in RULES}
    extra = paired_ci(waits["any_3"], waits["any_2"], random.Random(0))
    close = all(
        abs(new[rule][k] - old[rule][k]) <= 0.01
        for rule, k in (("strong_2", "recall"), ("any_3", "recall"), ("any_3", "confirmation_f1"))
    )
    percent = 100.0 * extra[0] / statistics.fmean(waits["any_2"].values())
    return {"old": old, "new": new, "extra": extra, "percent": percent, "holds": close and extra[1] > 0.0}


def summarize(out_dir: Path) -> None:
    j = judge(read_csv(out_dir / "episodes.csv"))
    lines = [
        "# Section 5.3: simulated confirmation rules, corrected",
        "",
        "Simulated, SSD, sustained tropical load, seeds 100-129. Written by `python -m run.confirmation_rules`, whose",
        "docstring says how. Each cell: published -> corrected (event mode).",
        "",
        "| Rule | Recall | False-positive rate | F1 | Mean wait (s) |",
        "|---|---|---|---|---|",
    ]
    for rule in RULES:
        a, b = j["old"][rule], j["new"][rule]
        cells = [f"{a[k]:.3f} -> {b[k]:.3f}" for k in ("recall", "fpr", "confirmation_f1")]
        lines.append(f"| {rule} | {' | '.join(cells)} | {a['mean_wait_s']:.1f} -> {b['mean_wait_s']:.1f} |")
    gap, low, high = j["extra"]
    before = j["old"]["any_3"]["mean_wait_s"] - j["old"]["any_2"]["mean_wait_s"]
    lines += [
        "",
        f"Extra wait of any_3 over any_2: {before:+.1f} s published, {gap:+.1f} s corrected ({low:.1f} to {high:.1f}, "
        f"{j['percent']:+.1f} %). The paper's sentence {'holds' if j['holds'] else '**does not hold**'}.",
    ]
    text = "\n".join(lines) + "\n"
    (out_dir / "rules.md").write_text(text, encoding="utf-8", newline="\n")
    print(text)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The simulated confirmation rules without the simulator faults.")
    parser.add_argument("--summary", action="store_true", help="only judge the saved results again")
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--out-dir", type=Path, default=ROOT / "runs/corrected/confirmation_rules")
    a = parser.parse_args(argv)
    if not a.summary:
        from run.paper_experiments import _write_dataclass_csv

        for setting in ("published", "corrected"):
            start = time.perf_counter()
            with ProcessPoolExecutor(a.workers) as pool:
                rows = list(pool.map(run_job, [(setting, rule, seed) for rule in RULES for seed in SEEDS]))
            found = why_invalid(setting, rows)
            if found:
                print("\n".join(found[:20]), f"\nINVALID: {setting}; not saved")
                return 1
            print(f"{setting}: {len(rows)} episodes valid ({time.perf_counter() - start:.0f} s)", flush=True)
        _write_dataclass_csv(rows, a.out_dir / "episodes.csv")
    summarize(a.out_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
