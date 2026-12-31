"""Does the gain of SSD over SSI survive when no drone can be on two flights at once? (docs/simulator_faults.md)

From the repo root, with Python 3.12 as for the conference results. Python 3.11 adds decimals with less precision, which
changes the last digit of one field in 2 of the 240 published episodes and so stops the run:
    python -m run.double_booking --workers 30    # 1.5 minutes on the lab server
    python -m run.double_booking --summary       # only compare the saved results again (any version)

Written and committed before the run:
- Episodes: the 4 conference workloads, seeds 100-129, SSD (CTA-Dispatch) and SSI (SSI-Auction+EE+GW), conference
  gateway. Three settings:
    published     as in the conference paper. All 25 fields must match runs/paper/main_results.csv, else the run stops
    blocked       no decision at a moment before the last one; both policies decide every 15 s after the last report
    blocked_600s  the same with the published 600 s step after the last report, which separates the two changes
- Main result: mean wait in `blocked`, SSD minus SSI for each seed. Paired Wilcoxon test as in the conference paper,
  with Holm's correction over the 4 workloads (the paper corrected over the policies of one workload).
- The gain holds in a workload if SSD's mean wait is lower and the corrected p is below 0.05.
- A `blocked` run is invalid if any drone is still on two flights at once, or any task is left without a survey.
- p95 wait, battery, swaps and peak temperature are reported without a test.

Added after the run, to check and explain its result: the setting `event_mode` (the event-ordered gateway, whose
dispatcher was written separately and never double-books) and the share of flights that divert a drone on its way home.

Evidence type: simulated. Results go to runs/corrected/double_booking. Exit code 0 = the runs are valid, whatever they
show.
"""

from __future__ import annotations

import argparse
import csv
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
from pathlib import Path
from typing import Any

from run.reference_check import ROOT, WORKLOADS, differs  # the other imports are in the functions, to save memory

SSD, SSI = "CTA-Dispatch", "SSI-Auction+EE+GW"
SEEDS = range(100, 130)
SETTINGS: dict[str, dict[str, Any]] = {
    "published": {},
    "blocked": {"block_double_booking": True, "tail_step_s": 15.0},
    "blocked_600s": {"block_double_booking": True},
    "event_mode": {"gateway_mode": "event"},
}
OTHER_METRICS = ("p95_wait_s", "battery_used_pct", "battery_swaps", "peak_temp_c")


def run_episode(job: tuple[str, str, str, int]) -> tuple[Any, dict[str, Any]]:
    """The paper's result fields and the details of one conference episode, in one of the settings."""
    from app.services.paper_eval import PAPER_POLICIES, run_paper_episode
    from edge.thermal_model import ThermalParams, VisionCalibration

    setting, workload, policy, seed = job
    reports, span_s, interval_s, drones, ambient_c = WORKLOADS[workload]
    return run_paper_episode(
        {s.policy_id: s for s in PAPER_POLICIES}[policy],
        workload=workload,
        seed=seed,
        n_reports=reports,
        span_s=span_s,
        interval_s=interval_s,
        n_drones=drones,
        t_ambient_c=ambient_c,
        thermal_params=ThermalParams.from_json(ROOT / "runs/paper/thermal_params.json"),
        vision_cal=VisionCalibration.from_json(ROOT / "runs/paper/vision_calibration.json"),
        return_details=True,
        **SETTINGS[setting],
    )


def run_job(job: tuple[str, str, str, int]) -> dict[str, Any]:
    from app.services.episode_metrics import diverted_flights, double_booked_flights

    episode, details = run_episode(job)
    routes = details["mission_routes"]
    return asdict(episode) | {
        "flights": len(routes),
        "double_booked": double_booked_flights(routes),
        "diverted": diverted_flights(routes),
    }


def problems(setting: str, rows: list[dict[str, Any]], saved: dict[tuple[str, str, int], dict[str, str]]) -> list[str]:
    """Why the episodes of `setting` cannot be used; empty when they can."""
    found = []
    for row in rows:
        name = f"{setting} {row['workload']} {row['policy']} seed {row['seed']}"
        if setting != "published":
            unserved = row["tasks_total"] - row["tasks_served"]
            if row["double_booked"] or unserved:
                found.append(f"{name}: {row['double_booked']} flights still overlap, {unserved} tasks not served")
            continue
        published = saved[row["workload"], row["policy"], int(row["seed"])]
        bad = [field for field, value in published.items() if differs(value, row[field])]
        if bad:
            found.append(f"{name}: {len(bad)} fields differ, e.g. {bad[0]} saved {published[bad[0]]} now {row[bad[0]]}")
    return found


def compare(setting: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One row per workload: SSD against SSI over the same seeds."""
    from run.paper_experiments import _holm_adjust, _mean_ci95, _paired_wilcoxon_p

    def mean(policy_rows: list[dict[str, Any]], metric: str) -> float:
        return _mean_ci95([float(r[metric]) for r in policy_rows])[0]

    def share(policy_rows: list[dict[str, Any]], kind: str) -> float:
        flights, of_this_kind = (sum(int(r[key]) for r in policy_rows) for key in ("flights", kind))
        return round(100.0 * of_this_kind / flights, 1)

    out = []
    for workload in WORKLOADS:
        here = sorted((r for r in rows if r["workload"] == workload), key=lambda r: int(r["seed"]))
        ssd, ssi = ([r for r in here if r["policy"] == policy] for policy in (SSD, SSI))
        if not here:
            continue
        if [r["seed"] for r in ssd] != [r["seed"] for r in ssi]:
            raise ValueError(f"{setting}, {workload}: SSD and SSI do not have the same seeds")
        waits = [[float(r["mean_wait_s"]) for r in policy_rows] for policy_rows in (ssd, ssi)]
        gaps = [a - b for a, b in zip(*waits, strict=True)]
        gap_s, gap_ci95_s = _mean_ci95(gaps)
        out.append(
            {
                "setting": setting,
                "workload": workload,
                "seeds": len(gaps),
                "ssd_wait_s": mean(ssd, "mean_wait_s"),
                "ssi_wait_s": mean(ssi, "mean_wait_s"),
                "ssd_minus_ssi_s": gap_s,
                "gap_ci95_s": gap_ci95_s,
                "gap_pct": round(100.0 * gap_s / mean(ssi, "mean_wait_s"), 1),
                "seeds_ssd_better": sum(gap < 0.0 for gap in gaps),
                "wilcoxon_p": _paired_wilcoxon_p(*waits),
                "ssd_double_booked_pct": share(ssd, "double_booked"),
                "ssi_double_booked_pct": share(ssi, "double_booked"),
                "ssd_diverted_pct": share(ssd, "diverted"),
                "ssi_diverted_pct": share(ssi, "diverted"),
            }
            | {
                f"{name}_{metric}": mean(policy_rows, metric)
                for metric in OTHER_METRICS
                for name, policy_rows in (("ssd", ssd), ("ssi", ssi))
            }
        )
    for row, p in zip(out, _holm_adjust([row["wilcoxon_p"] for row in out]), strict=True):
        row["holm_p"] = p
        row["verdict"] = "no difference"
        if p is not None and p < 0.05:
            row["verdict"] = "SSD better" if row["ssd_minus_ssi_s"] < 0 else "SSD worse"
    return out


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def summarize(out_dir: Path) -> None:
    from run.paper_experiments import _write_dataclass_csv

    files = {setting: out_dir / f"{setting}.csv" for setting in SETTINGS}
    table = [row for setting, path in files.items() if path.is_file() for row in compare(setting, read_csv(path))]
    _write_dataclass_csv(table, out_dir / "summary.csv")
    print("Simulated. Mean wait (s) over the seeds. For SSD / SSI, % of flights that start while the drone is still on")
    print("another one (`overlap`), and while it is on its way home (`divert`)")
    head = ("setting", "workload", "seeds", "SSD", "SSI", "SSD - SSI", "95 % CI", "gap", "better in", "Holm p")
    print("{:13}{:23}{:>5}{:>7}{:>7}{:>11}{:>9}{:>9}{:>11}{:>10}     overlap      divert  verdict".format(*head))
    for r in table:
        print(
            f"{r['setting']:13}{r['workload']:23}{r['seeds']:5}{r['ssd_wait_s']:7.1f}{r['ssi_wait_s']:7.1f}"
            f"{r['ssd_minus_ssi_s']:+11.1f}{r['gap_ci95_s']:9.1f}{r['gap_pct']:+7.1f} %{r['seeds_ssd_better']:11}"
            f"{r['holm_p']:10.6f}{r['ssd_double_booked_pct']:7.1f} /{r['ssi_double_booked_pct']:4.1f}"
            f"{r['ssd_diverted_pct']:7.1f} /{r['ssi_diverted_pct']:4.1f}  {r['verdict']}"
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SSD against SSI with and without double-booked drones.")
    parser.add_argument("settings", nargs="*", help=f"default: {' '.join(SETTINGS)}")
    parser.add_argument("--summary", action="store_true", help="only compare the saved results")
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--workloads", nargs="+", choices=WORKLOADS, default=list(WORKLOADS))
    parser.add_argument("--seeds", type=int, default=len(SEEDS))
    parser.add_argument("--out-dir", type=Path, default=ROOT / "runs/corrected/double_booking")
    a = parser.parse_args(argv)
    if unknown := set(a.settings) - set(SETTINGS):
        parser.error(f"unknown setting {', '.join(sorted(unknown))}")
    if not a.summary:
        from run.paper_experiments import _write_dataclass_csv

        published = read_csv(ROOT / "runs/paper/main_results.csv")
        saved = {(r["workload"], r["policy"], int(r["seed"])): r for r in published}
        for setting in a.settings or SETTINGS:
            if setting != "published" and not (a.out_dir / "published.csv").is_file():
                raise ValueError("run the published setting first: it shows that these runs match the paper's")
            start = time.perf_counter()
            # The longest episodes come first, so that no worker is left with one at the end.
            jobs = [(setting, w, p, s) for w in reversed(a.workloads) for s in SEEDS[: a.seeds] for p in (SSD, SSI)]
            with ProcessPoolExecutor(a.workers) as pool:
                rows = list(pool.map(run_job, jobs))
            found = problems(setting, rows, saved)
            if found:
                print("\n".join(found[:20]), f"\nINVALID: {setting}, {len(found)} of {len(rows)} episodes; not saved")
                return 1
            _write_dataclass_csv(rows, a.out_dir / f"{setting}.csv")
            print(f"{setting}: {len(rows)} episodes valid ({time.perf_counter() - start:.0f} s)", flush=True)
    summarize(a.out_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
