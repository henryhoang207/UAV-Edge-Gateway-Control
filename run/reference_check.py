"""Rerun saved conference episodes and compare all 25 result fields with runs/paper/main_results.csv.

From the repo root:
    .venv/Scripts/python.exe -m run.reference_check                   # all 12 episodes
    .venv/Scripts/python.exe -m run.reference_check --quick           # the 8 episodes at 25 C
    .venv/Scripts/python.exe -m run.reference_check --quick --break   # must fail: heat constant +2 %

Read-only. Exit code 0 = every field matches, 1 = something differs.
"""

from __future__ import annotations

import argparse
import csv
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# workload: (reports, span_s, interval_s, drones, ambient_c), as in run/paper_experiments.py
WORKLOADS = {
    "light": (10, 180.0, 240.0, 3, 25.0),
    "osm_uniform_burst": (18, 180.0, None, 3, 25.0),
    "osm_clustered_storm": (18, 180.0, None, 3, 25.0),
    "osm_tropical_sustained": (48, 240.0, None, 6, 31.0),
}
CASES = [
    ("light", "FIFO-Idle", 104),
    ("light", "CTA-Dispatch", 117),
    ("osm_uniform_burst", "SSI-Auction+EE", 104),
    ("osm_uniform_burst", "Insertion-320", 111),
    ("osm_clustered_storm", "SSI-Auction+EE+GW", 117),
    ("osm_clustered_storm", "Insertion+EE+GW", 104),
    ("osm_clustered_storm", "CTA-NoEarlyExit", 111),
    ("osm_clustered_storm", "CTA-Dispatch", 100),
    ("osm_tropical_sustained", "SSI-Auction+EE+GW", 104),
    ("osm_tropical_sustained", "Insertion+EE+GW", 111),
    ("osm_tropical_sustained", "CTA-NoAdaptiveRes", 117),
    ("osm_tropical_sustained", "CTA-ZeroBid", 104),
]


def run_case(args: tuple[tuple[str, str, int], bool]) -> dict:
    (workload, policy, seed), broken = args
    from app.services.paper_eval import PAPER_POLICIES, run_paper_episode
    from edge.thermal_model import ThermalParams, VisionCalibration

    params = ThermalParams.from_json(ROOT / "runs/paper/thermal_params.json")
    if broken:
        params = replace(params, tau_th_s=params.tau_th_s * 1.02)
    reports, span_s, interval_s, drones, ambient_c = WORKLOADS[workload]
    episode = run_paper_episode(
        {s.policy_id: s for s in PAPER_POLICIES}[policy],
        workload=workload,
        seed=seed,
        n_reports=reports,
        span_s=span_s,
        interval_s=interval_s,
        n_drones=drones,
        t_ambient_c=ambient_c,
        thermal_params=params,
        vision_cal=VisionCalibration.from_json(ROOT / "runs/paper/vision_calibration.json"),
    )
    return asdict(episode)


def differs(saved: str, new: object) -> bool:
    if isinstance(new, (int, float)):
        return abs(float(saved) - float(new)) > 1e-9
    return saved != str(new)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--quick", action="store_true", help="only the 8 episodes at 25 C")
    parser.add_argument("--break", dest="broken", action="store_true", help="change one parameter; the check must fail")
    parser.add_argument("--workers", type=int, default=3)
    a = parser.parse_args()
    cases = [c for c in CASES if not a.quick or WORKLOADS[c[0]][4] == 25.0]
    with (ROOT / "runs/paper/main_results.csv").open(newline="", encoding="utf-8") as fh:
        saved = {(r["workload"], r["policy"], int(r["seed"])): r for r in csv.DictReader(fh)}
    start = time.perf_counter()
    failed = 0
    with ProcessPoolExecutor(a.workers) as pool:
        for case, new in zip(cases, pool.map(run_case, [(c, a.broken) for c in cases]), strict=True):
            bad = [k for k, v in new.items() if differs(saved[case][k], v)]
            if bad:
                failed += 1
                first = bad[0]
                print(f"DIFFERS {case}: {len(bad)} fields, e.g. {first} saved {saved[case][first]} now {new[first]}")
    print(f"{len(cases) - failed}/{len(cases)} episodes match exactly ({time.perf_counter() - start:.0f} s)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
