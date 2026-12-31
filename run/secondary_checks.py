"""Fig. 4 and the 10-seed checks of Section 5.5, without the simulator faults (docs/simulator_faults.md).

From the repo root, with Python 3.12 as for the conference results (see run/double_booking.py):
    python -m run.secondary_checks --workers 30
    python -m run.secondary_checks --summary    # only judge the saved results again (any version)
    python -m run.secondary_checks --figure     # only draw Fig. 4 from the saved traces (needs matplotlib)

Written and committed before the run:
- Episodes: those behind the numbers quoted in the paragraph "Sensitivity, Scale-Out, and Robustness", with the
  settings of run/paper_experiments.py and seeds 100-109, and the four traces of Fig. 4 (tropical load, seed 100).
- First as published: all 25 fields, and the four traces, must match runs/paper, else the run stops.
- Then in event mode, which has neither fault. Fault runs are refused there, so these use the conference gateway with
  double-booking blocked; only the share of served tasks is read from them. Insertion still serves some stops twice.
- An event-mode episode is invalid if a drone is on two flights at once, a task is not served or a stop is served twice.
- A statement of the paper holds if, over the 10 seeds:
    recall     both mean recalls stay within 0.01 of the published ones
    weights    the 95 % interval of zero weights minus default weights contains 0, and no halved or doubled weight, nor
               T_warn at 68 or 76 C, moves the mean wait by more than 1.5 s
    scale_out  SSD waits less than SSI and than Insertion with 10 drones, both 95 % intervals without 0
    rtt        100 instead of 20 ms of downlink moves SSD's mean wait by at most 1 s
    faults     every task is served in all 90 episodes
  Intervals: paired bootstrap over the seeds, 5,000 resamples, seed 0.

Evidence type: simulated. Results go to runs/corrected/secondary_checks. Exit code 0 = the runs are valid, whatever they
show.
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

from run.double_booking import SSD, SSI, read_csv
from run.fleet_tables import INSERTION, paired_ci, result_row
from run.reference_check import ROOT, differs  # heavier imports are in the functions, to save memory

SEEDS = range(100, 110)
STORM = {"workload": "osm_clustered_storm", "n_reports": 18, "span_s": 180.0}
TROPICAL = {"workload": "osm_tropical_sustained", "n_reports": 36, "span_s": 180.0, "t_ambient_c": 31.0}
WEIGHTS = {  # parameter and value as in runs/paper/param_sensitivity.csv: changes to the thermal settings
    ("baseline", "default"): {},
    ("w_q", "0.5"): {"queue_stagger_weight": 0.5},
    ("w_q", "2.0"): {"queue_stagger_weight": 2.0},
    ("w_T", "1.0"): {"thermal_penalty_s_per_c": 1.0},
    ("w_T", "4.0"): {"thermal_penalty_s_per_c": 4.0},
    ("w_s", "0.425"): {"swap_cliff_weight": 0.425},
    ("w_s", "1.70"): {"swap_cliff_weight": 1.70},
    ("t_warn_c", "68.0"): {"t_warn_c": 68.0, "t_thread_cap_c": 68.0},
    ("t_warn_c", "76.0"): {"t_warn_c": 76.0, "t_thread_cap_c": 76.0},
    ("w_q_w_T_w_s", "0.0"): {"queue_stagger_weight": 0.0, "thermal_penalty_s_per_c": 0.0, "swap_cliff_weight": 0.0},
}
DEFAULT, ZERO_WEIGHTS = "baseline=default", "w_q_w_T_w_s=0.0"
RHOS = ("0.613", "0.851")
FAULTS = ("s7_recall", "s8_edge_fail", "s10_offline")
TRACES = ("Insertion-640", "Insertion-640+EE", INSERTION, SSD)

Job = tuple[str, str, str, str, int]  # setting, check, variant, policy, seed


def jobs(setting: str) -> list[Job]:
    runs = [("scale_out", "10 drones", policy) for policy in (SSD, SSI, INSERTION)]
    runs += [("weights", f"{name}={value}", SSD) for name, value in WEIGHTS]
    runs += [("recall", rho, SSD) for rho in RHOS]
    runs += [("rtt", ms, SSD) for ms in ("20.0", "100.0")]
    runs += [("faults", fault, policy) for fault in FAULTS for policy in ("SSI-Auction+EE", "Insertion-640", SSD)]
    traces = [(setting, "trace", "seed 100", policy, 100) for policy in TRACES]
    return traces + [(setting, *run, seed) for run in runs for seed in SEEDS]


def options(check: str, variant: str) -> dict[str, Any]:
    """Arguments of `run_paper_episode` beyond policy, seed and calibration, as in run/paper_experiments.py."""
    from config import ENERGY, THERMAL_EDGE

    if check == "trace":
        return TROPICAL | {"n_reports": 48, "span_s": 240.0, "n_drones": 6}
    if check == "scale_out":
        return TROPICAL | {"n_drones": 10}
    if check == "weights":
        name, value = variant.split("=")
        energy = replace(ENERGY, power_model="multirotor")
        thermal = replace(THERMAL_EDGE, **WEIGHTS[name, value])
        return TROPICAL | {"n_drones": 6, "energy_cfg": energy, "thermal_cfg": thermal}
    if check == "recall":
        return STORM | {"n_drones": 3, "t_ambient_c": 25.0}  # `run_job` sets the correlation between views
    return STORM | ({"downlink_ms": float(variant)} if check == "rtt" else {"inject_fault": variant})


def mode(setting: str, check: str) -> dict[str, Any]:
    if setting == "published":
        return {}
    if check == "faults":
        return {"block_double_booking": True, "tail_step_s": 15.0}
    return {"gateway_mode": "event"}


def run_job(job: Job) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The result row, and the gateway trace for Fig. 4 (empty for the other checks)."""
    from app.services.paper_eval import PAPER_POLICIES, run_paper_episode
    from edge.thermal_model import ThermalParams, VisionCalibration

    setting, check, variant, policy, seed = job
    vision = VisionCalibration.from_json(ROOT / "runs/paper/vision_calibration.json")
    if check == "recall":
        vision = replace(vision, view_correlation=float(variant))
    episode, details = run_paper_episode(
        {s.policy_id: s for s in PAPER_POLICIES}[policy],
        seed=seed,
        thermal_params=ThermalParams.from_json(ROOT / "runs/paper/thermal_params.json"),
        vision_cal=vision,
        return_details=True,
        **options(check, variant),
        **mode(setting, check),
    )
    trace = [asdict(point) for point in details["gateway_trace"]] if check == "trace" else []
    return {"check": check, "variant": variant} | result_row(episode, details), trace


def saved_rows() -> list[dict[str, Any]]:
    """The published rows of the same episodes, with their `check` and `variant`."""
    names = ("rho_sensitivity", "param_sensitivity", "scale_out_results", "downlink_sensitivity", "fault_resilience")
    rho, weights, scale, rtt, faults = (read_csv(ROOT / f"runs/paper/{name}.csv") for name in names)
    tagged = [("recall", r["rho"], r) for r in rho]
    tagged += [("weights", f"{r['param_name']}={r['param_val']}", r) for r in weights]
    tagged += [("scale_out", f"{r['drones']} drones", r) for r in scale if r["workload"] == TROPICAL["workload"]]
    tagged += [("rtt", r["downlink_ms"], r) for r in rtt] + [("faults", r["fault"], r) for r in faults]
    wanted = {job[1:] for job in jobs("published")}
    rows = [{"check": c, "variant": v} | r for c, v, r in tagged]
    return [r for r in rows if (r["check"], r["variant"], r["policy"], int(r["seed"])) in wanted]


def why_invalid(setting: str, rows: list[dict[str, Any]], traces: dict[str, list[dict[str, Any]]]) -> list[str]:
    found = []
    if setting == "published":
        saved = {(r["check"], r["variant"], r["policy"], int(r["seed"])): r for r in saved_rows()}
        snapshot = json.loads((ROOT / "runs/paper/trace_snapshot.json").read_text(encoding="utf-8"))
        found += [
            f"published trace of {policy} differs"
            for policy, trace in traces.items()
            if trace != snapshot[f"{TROPICAL['workload']}__{policy}"]["gateway_trace"]
        ]
    for row in rows:
        key = (row["check"], row["variant"], row["policy"], int(row["seed"]))
        if setting != "published":
            unserved = row["tasks_total"] - row["tasks_served"]
            if row["double_booked"] or (row["check"] != "faults" and (row["views_repeated"] or unserved)):
                counts = (row["double_booked"], row["views_repeated"], unserved)
                text = "{} overlaps, {} views repeated, {} tasks not served".format(*counts)
                found.append(f"{setting} {key}: {text}")
        elif row["check"] != "trace":
            bad = [k for k, v in row.items() if k in saved[key] and differs(saved[key][k], v)]
            if bad:
                found.append(f"published {key}: {len(bad)} fields differ, e.g. {bad[0]}")
    return found


def judge(rows: list[dict[str, Any]], published: dict[str, Any] | None = None) -> dict[str, Any]:
    """The numbers the paper quotes, from these rows, and whether each statement holds."""

    def by_seed(check: str, variant: str, policy: str = SSD, field: str = "mean_wait_s") -> dict[int, float]:
        key = (check, variant, policy)
        return {int(r["seed"]): float(r[field]) for r in rows if (r["check"], r["variant"], r["policy"]) == key}

    def mean(*key: str, **field: str) -> float:
        return statistics.fmean(by_seed(*key, **field).values())

    default = by_seed("weights", DEFAULT)
    zero = paired_ci(by_seed("weights", ZERO_WEIGHTS), default, random.Random(0))
    shifts = {v: mean("weights", v) - mean("weights", DEFAULT) for v in (f"{n}={x}" for n, x in WEIGHTS)}
    largest = max((v for v in shifts if v not in (DEFAULT, ZERO_WEIGHTS)), key=lambda v: abs(shifts[v]))
    fleet = {p: by_seed("scale_out", "10 drones", p) for p in (SSD, SSI, INSERTION)}
    gaps = {p: paired_ci(fleet[SSD], fleet[p], random.Random(0)) for p in (SSI, INSERTION)}
    rtt_s = mean("rtt", "100.0") - mean("rtt", "20.0")
    recalls = [mean("recall", rho, field="recall") for rho in RHOS]
    faults = [r for r in rows if r["check"] == "faults"]
    served, total = (sum(int(r[k]) for r in faults) for k in ("tasks_served", "tasks_total"))
    reference = published["recalls"] if published else recalls
    return {
        "recalls": recalls,
        "zero": (mean("weights", ZERO_WEIGHTS), mean("weights", DEFAULT), *zero),
        "largest_shift": (largest, shifts[largest]),
        "scale_out": {p: statistics.fmean(v.values()) for p, v in fleet.items()},
        "scale_out_gaps": gaps,
        "rtt_s": rtt_s,
        "served": (served, total),
        "holds": {
            "recall": all(abs(a - b) <= 0.01 for a, b in zip(recalls, reference, strict=True)),
            "weights": zero[1] <= 0.0 <= zero[2] and abs(shifts[largest]) <= 1.5,
            "scale_out": all(high < 0.0 for _, _, high in gaps.values()),
            "rtt": abs(rtt_s) <= 1.0,
            "faults": served == total,
        },
    }


def table(old: dict[str, Any], new: dict[str, Any]) -> str:
    def cells(x: dict[str, Any]) -> list[str]:
        gaps = {p: f"{gap:+.1f} ({low:.1f} to {high:.1f})" for p, (gap, low, high) in x["scale_out_gaps"].items()}
        waits = " / ".join(f"{x['scale_out'][p]:.1f}" for p in (SSD, SSI, INSERTION))
        zero, default, gap, low, high = x["zero"]
        return [
            " / ".join(f"{recall:.3f}" for recall in x["recalls"]),
            f"{zero:.1f} against {default:.1f} s, {gap:+.1f} ({low:.1f} to {high:.1f}); "
            f"largest other shift {x['largest_shift'][1]:+.1f} s ({x['largest_shift'][0]})",
            f"{waits} s; SSD minus SSI {gaps[SSI]}, minus Insertion {gaps[INSERTION]}",
            f"{x['rtt_s']:+.1f} s",
            f"{x['served'][0]} of {x['served'][1]} tasks",
        ]

    names = {
        "recall": "SSD's recall with view correlation 0.613 / 0.851 (storm)",
        "weights": "Zero against default weights, and halved or doubled ones (tropical)",
        "scale_out": "10 drones: SSD / SSI / Insertion (tropical)",
        "rtt": "SSD with 100 instead of 20 ms of downlink (storm)",
        "faults": "Tasks served in the 90 fault runs (storm)",
    }
    lines = [
        "# Section 5.5: the 10-seed checks, corrected",
        "",
        "Simulated, seeds 100-109. Written by `python -m run.secondary_checks`, whose docstring says how. Corrected:",
        "event mode; for the fault runs the conference gateway with double-booking blocked. Mean wait with 95 %",
        "intervals.",
        "",
        "| Check | Published | Corrected | The paper's statement |",
        "|---|---|---|---|",
    ]
    for (check, name), a, b in zip(names.items(), cells(old), cells(new), strict=True):
        lines.append(f"| {name} | {a} | {b} | {'holds' if new['holds'][check] else '**does not hold**'} |")
    return "\n".join(lines) + "\n"


def trace_summary(traces: dict[str, list[dict[str, Any]]]) -> str:
    """What Fig. 4 shows, in numbers."""
    lines = ["", "## Fig. 4: gateway trace, tropical load, seed 100", ""]
    lines += ["| Policy | Peak (°C) | Views at 80 °C or more | Longest queue wait of a view (s) |"]
    lines += ["|---|---|---|---|"]
    for policy, trace in traces.items():
        hot = sum(point["temp_c"] >= 80.0 for point in trace)
        peak, wait = (max(point[key] for point in trace) for key in ("temp_c", "queue_wait_s"))
        lines.append(f"| {policy} | {peak:.1f} | {hot} of {len(trace)} | {wait:.1f} |")
    return "\n".join(lines) + "\n"


def summarize(out_dir: Path) -> None:
    published = judge(saved_rows())
    text = table(published, judge(read_csv(out_dir / "episodes.csv"), published))
    bundle = json.loads((out_dir / "fig4_trace.json").read_text(encoding="utf-8"))
    text += trace_summary({key.split("__")[1]: entry["gateway_trace"] for key, entry in bundle.items()})
    (out_dir / "checks.md").write_text(text, encoding="utf-8", newline="\n")
    print(text)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fig. 4 and the 10-seed checks without the simulator faults.")
    parser.add_argument("--summary", action="store_true", help="only judge the saved results again")
    parser.add_argument("--figure", action="store_true", help="only draw Fig. 4 from the saved traces")
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--out-dir", type=Path, default=ROOT / "runs/corrected/secondary_checks")
    a = parser.parse_args(argv)
    if a.figure:
        from run.plot_paper_figures import _apply_ieee_style, plot_gateway_trace_comparison

        _apply_ieee_style()
        print(plot_gateway_trace_comparison(a.out_dir / "fig4_trace.json", a.out_dir))
        return 0
    if not a.summary:
        from run.paper_experiments import _write_dataclass_csv

        for setting in ("published", "corrected"):
            start = time.perf_counter()
            with ProcessPoolExecutor(a.workers) as pool:
                done = list(pool.map(run_job, jobs(setting)))
            rows, traces = [row for row, _ in done], {row["policy"]: trace for row, trace in done if trace}
            found = why_invalid(setting, rows, traces)
            if found:
                print("\n".join(found[:20]))
                print(f"INVALID: {setting}, {len(found)} problems in {len(rows)} episodes; not saved")
                return 1
            print(f"{setting}: {len(rows)} episodes valid ({time.perf_counter() - start:.0f} s)", flush=True)
        _write_dataclass_csv(rows, a.out_dir / "episodes.csv")
        bundle = {f"{TROPICAL['workload']}__{policy}": {"gateway_trace": trace} for policy, trace in traces.items()}
        (a.out_dir / "fig4_trace.json").write_text(json.dumps(bundle), encoding="utf-8")
    summarize(a.out_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
