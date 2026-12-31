"""Table 6 and the ablations of Section 5.5, without the two simulator faults (docs/simulator_faults.md).

The draft called them Tables 7 and 8, and so does the output.

From the repo root, with Python 3.12 as for the conference results (see run/double_booking.py):
    python -m run.fleet_tables --workers 30
    python -m run.fleet_tables --summary       # only build the tables again from the saved results (any version)

Written and committed before the run:
- Episodes: the paper's main campaign, 1,800 episodes: 9 policies on light traffic, all 17 on the three busy workloads,
  seeds 100-129. Workloads, parameters and time between views stay as in the paper. Three settings:
    published   as in the paper. All 25 fields must match runs/paper/main_results.csv, else the run stops
    event_mode  the event-ordered gateway, which has neither fault. It gives the corrected tables
    blocked     the conference gateway with double-booking blocked, as a check on the corrected tables. Insertion is
                left out, because its other fault (stops served twice) stays in the conference gateway
- An event-mode run is invalid if a drone is on two flights at once, a task is not served, or a stop is served twice.
- Tables: means, 95 % CI and paired Wilcoxon tests against SSD from the paper's own function, with Holm's correction
  over the policies of a workload. The comparisons in the text of Sections 5.4 and 5.5: paired bootstrap as in the
  paper (5,000 resamples, seed 0).
- Every comparison ends as lower, higher or no difference (corrected p below 0.05, or a bootstrap CI without zero). A
  published conclusion holds if the corrected one is the same.

Evidence type: simulated. Results go to
runs/corrected/fleet_tables. Exit code 0 = the runs are valid, whatever they show.
"""

from __future__ import annotations

import argparse
import random
import statistics
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, fields
from pathlib import Path
from typing import Any

from run.double_booking import SEEDS, SSD, SSI, problems, read_csv, run_episode
from run.reference_check import ROOT, WORKLOADS  # heavier imports are in the functions, to save memory

INSERTION, ZERO = "Insertion+EE+GW", "CTA-ZeroBid"
RUN_SETTINGS = ("published", "event_mode", "blocked")
KEY = ("workload", "policy", "seed")
COUNTS = ("flights", "double_booked", "views_served", "views_repeated")
TABLE_8 = {
    SSD: "Full proposed",
    "CTA-NoAdaptiveRes": "Without adaptive res.",
    "CTA-NoQueueTrig": "Without queue trigger",
    "CTA-NoThermalTrig": "Without thermal trigger",
    "CTA-NoEarlyExit": "Without early term.",
    "CTA-No2ThreadCap": "Without 2T cap",
    ZERO: "Zero bid weights",
}
BUSY = ("osm_uniform_burst", "osm_clustered_storm", "osm_tropical_sustained")
PAIRS = (  # as in the paper's bootstrap script, in its order, then the two of Section 5.4 it leaves out
    (ZERO, SSD),
    ("SSI-Auction+EE", SSI),
    ("Insertion-640+EE", INSERTION),
    ("CTA-NoAdaptiveRes", SSD),
    (SSI, ZERO),
    (INSERTION, ZERO),
)
MORE_PAIRS = ((SSI, SSD), (INSERTION, SSD))

Summary = dict[tuple[str, str], dict[str, Any]]  # (workload, policy): one row of the paper's summary table


def jobs(setting: str) -> list[tuple[str, str, str, int]]:
    from app.services.paper_eval import PAPER_POLICIES

    return [
        (setting, workload, spec.policy_id, seed)
        for workload in reversed(WORKLOADS)  # the longest episodes first
        for spec in PAPER_POLICIES
        if not (spec.is_ablation and workload == "light") and not (spec.allow_splice and setting == "blocked")
        for seed in SEEDS
    ]


def run_job(job: tuple[str, str, str, int]) -> dict[str, Any]:
    return result_row(*run_episode(job))


def result_row(episode: Any, details: dict[str, Any]) -> dict[str, Any]:
    """The 25 fields of the paper and what the two faults left in the episode."""
    from app.services.episode_metrics import double_booked_flights

    routes, served = details["mission_routes"], details["frames_served"]
    recorded = sum(int(survey["frames_used"]) for survey in details["survey_executions"].values())
    counts = (len(routes), double_booked_flights(routes), served, served - recorded)
    return asdict(episode) | dict(zip(COUNTS, counts, strict=True))


def why_invalid(setting: str, rows: list[dict[str, Any]], saved: dict[tuple[str, str, int], dict[str, str]]) -> list:
    found = problems(setting, rows, saved)
    for row in rows:
        if setting == "event_mode" and row["views_repeated"]:
            name = f"{setting} {row['workload']} {row['policy']} seed {row['seed']}"
            found.append(f"{name}: {row['views_repeated']} views served twice")
    return found


def summary_of(rows: list[dict[str, Any]]) -> Summary:
    """The paper's summary table, from the rows of a results file."""
    from app.services.paper_eval import PaperEpisodeResult
    from run.paper_experiments import summarize_by_workload_and_policy

    convert = {f.name: {"str": str, "int": int, "float": float}[f.type] for f in fields(PaperEpisodeResult)}
    episodes = [PaperEpisodeResult(**{name: to(row[name]) for name, to in convert.items()}) for row in rows]
    return {(r["workload"], r["policy"]): r for r in summarize_by_workload_and_policy(episodes)}


def bootstrap(rows: list[dict[str, Any]]) -> dict[tuple[str, str, str], tuple[float, float, float, float]]:
    """(workload, a, b): mean wait of a minus b in s, the ends of its 95 % CI, and the difference in % of b."""
    waits: dict[tuple[str, str], dict[int, float]] = {}
    for row in rows:
        waits.setdefault((row["workload"], row["policy"]), {})[int(row["seed"])] = float(row["mean_wait_s"])
    rng, out = random.Random(0), {}
    for pairs in (PAIRS, MORE_PAIRS):
        for workload in BUSY:
            for a, b in pairs:
                if (workload, a) not in waits:
                    continue
                xa, xb = waits[workload, a], waits[workload, b]
                gap, low, high = paired_ci(xa, xb, rng)
                out[workload, a, b] = (gap, low, high, 100.0 * gap / statistics.fmean(xb.values()))
    return out


def paired_ci(a: dict[int, float], b: dict[int, float], rng: random.Random) -> tuple[float, float, float]:
    """Mean of a minus b over the seeds, and the ends of its 95 % bootstrap interval."""
    gaps = [a[seed] - b[seed] for seed in a]
    means = sorted(statistics.fmean(rng.choices(gaps, k=len(gaps))) for _ in range(5000))
    return statistics.fmean(gaps), means[125], means[4874]


def by_test(row: dict[str, Any], reference: dict[str, Any]) -> str:
    """How a policy's mean wait compares with SSD's."""
    p = row["wilcoxon_p_wait_holm"]
    if p is None or p >= 0.05:
        return "no difference"
    return "lower" if row["mean_wait_s"] < reference["mean_wait_s"] else "higher"


def by_interval(low: float, high: float) -> str:
    return "lower" if high < 0.0 else "higher" if low > 0.0 else "no difference"


def verdict(published: str, corrected: str) -> str:
    return f"holds ({corrected})" if corrected == published else f"**{published} -> {corrected}**"


def _p(row: dict[str, Any]) -> str:
    p = row["wilcoxon_p_wait_holm"]
    return "-" if p is None else "<1e-6" if p < 1e-6 else f"{p:.4f}"


def tables(old: Summary, new: Summary, check: Summary, old_rows: list[dict], new_rows: list[dict]) -> str:
    """Published and corrected numbers side by side. `check` is the setting `blocked`."""

    def wait(rows: Summary, key: tuple[str, str]) -> str:
        return f"{rows[key]['mean_wait_s']:.1f} ± {rows[key]['mean_wait_ci95']:.1f}" if key in rows else "-"

    def against_ssd(workload: str, policy: str) -> str:
        if policy == SSD:
            return "-"
        return verdict(*(by_test(rows[workload, policy], rows[workload, SSD]) for rows in (old, new)))

    lines = [
        "# Tables 7 and 8 of the conference paper, corrected",
        "",
        "Simulated, 30 seeds. Written by `python -m run.fleet_tables`, whose docstring says how. Published: conference",
        "simulator with its two faults. Corrected: event mode, which has neither. Check: conference gateway with",
        "double-booking blocked. Mean wait in s with 95 % CI and [battery swaps per episode]. p: Wilcoxon test against",
        "SSD with Holm's correction.",
        "",
        "## Table 7: dispatchers with identical gateway control",
        "",
        "| Workload | Policy | Published | Corrected | Check | p published | p corrected | Wait against SSD |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for workload in WORKLOADS:
        for policy, name in ((SSI, "SSI+ET+GW"), (INSERTION, "Ins.+ET+GW"), (SSD, "SSD+ET+GW")):
            key = (workload, policy)
            swaps = [f"[{rows[key]['swaps_mean']:.2f}]" for rows in (old, new)]
            lines.append(
                f"| {workload} | {name} | {wait(old, key)} {swaps[0]} | {wait(new, key)} {swaps[1]} "
                f"| {wait(check, key)} | {_p(old[key])} | {_p(new[key])} | {against_ssd(*key)} |"
            )
    lines += [
        "",
        "## Table 8: ablation on the sustained tropical load (31 °C surrogate)",
        "",
        "Each cell: published -> corrected.",
        "",
        "| Configuration | Mean wait (s) | Check (s) | Peak T (°C) | Time >= 80 °C (%) | p | Wait against Full |",
        "|---|---|---|---|---|---|---|",
    ]
    for policy, name in TABLE_8.items():
        key = (BUSY[2], policy)
        a, b = old[key], new[key]
        lines.append(
            f"| {name} | {wait(old, key)} -> {wait(new, key)} | {wait(check, key)} "
            f"| {a['peak_temp_c']:.1f} -> {b['peak_temp_c']:.1f} "
            f"| {a['throttled_pct']:.2f} -> {b['throttled_pct']:.2f} | {_p(a)} -> {_p(b)} | {against_ssd(*key)} |"
        )
    lines += [
        "",
        "## Comparisons in the text of Sections 5.4 and 5.5",
        "",
        "Mean wait of A minus B with a paired bootstrap 95 % CI.",
        "",
        "| Workload | A | B | Published (s) | Corrected (s) | Corrected (%) | Conclusion |",
        "|---|---|---|---|---|---|---|",
    ]
    before, after = bootstrap(old_rows), bootstrap(new_rows)
    for (workload, a, b), (gap, low, high, _) in before.items():
        new_gap, new_low, new_high, pct = after[workload, a, b]
        lines.append(
            f"| {workload} | {a} | {b} | {gap:+.1f} ({low:.1f} to {high:.1f}) | {new_gap:+.1f} ({new_low:.1f} to "
            f"{new_high:.1f}) | {pct:+.1f} | {verdict(by_interval(low, high), by_interval(new_low, new_high))} |"
        )
    return "\n".join(lines) + "\n"


def summarize(out_dir: Path) -> None:
    from run.paper_experiments import _write_dataclass_csv

    published = read_csv(ROOT / "runs/paper/main_results.csv")
    event, blocked = read_csv(out_dir / "event_mode.csv"), read_csv(out_dir / "blocked.csv")
    corrected = summary_of(event)
    _write_dataclass_csv(list(corrected.values()), out_dir / "summary.csv")
    text = tables(summary_of(published), corrected, summary_of(blocked), published, event)

    faults: dict[tuple[str, str], list[int]] = {}
    for row in read_csv(out_dir / "published_faults.csv"):
        total = faults.setdefault((row["workload"], row["policy"]), [0] * len(COUNTS))
        for i, name in enumerate(COUNTS):
            total[i] += int(row[name])
    lines = [
        "",
        "## Faults in the published runs",
        "",
        "Flights that start while the drone is still on another one, and views the Pi served twice. Policies that are",
        "not listed have neither.",
        "",
        "| Workload | Policy | Double-booked flights (%) | Repeated views (%) |",
        "|---|---|---|---|",
    ]
    for (workload, policy), (flights, double_booked, served, repeated) in faults.items():
        if double_booked or repeated:
            shares = f"{100 * double_booked / flights:.1f} | {100 * repeated / served:.1f}"
            lines.append(f"| {workload} | {policy} | {shares} |")
    text += "\n".join(lines) + "\n"
    (out_dir / "tables.md").write_text(text, encoding="utf-8", newline="\n")
    print(text)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Tables 7 and 8 of the conference paper without the simulator faults.")
    parser.add_argument("--summary", action="store_true", help="only build the tables again from the saved results")
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--out-dir", type=Path, default=ROOT / "runs/corrected/fleet_tables")
    a = parser.parse_args(argv)
    if not a.summary:
        from run.paper_experiments import _write_dataclass_csv

        published = read_csv(ROOT / "runs/paper/main_results.csv")
        saved = {(r["workload"], r["policy"], int(r["seed"])): r for r in published}
        for setting in RUN_SETTINGS:
            start = time.perf_counter()
            with ProcessPoolExecutor(a.workers) as pool:
                rows = list(pool.map(run_job, jobs(setting)))
            found = why_invalid(setting, rows, saved)
            if found:
                print("\n".join(found[:20]))
                print(f"INVALID: {setting}, {len(found)} problems in {len(rows)} episodes; not saved")
                return 1
            print(f"{setting}: {len(rows)} episodes valid ({time.perf_counter() - start:.0f} s)", flush=True)
            name = setting
            if setting == "published":  # its results are in runs/paper already
                name, rows = "published_faults", [{k: r[k] for k in (*KEY, *COUNTS)} for r in rows]
            _write_dataclass_csv(rows, a.out_dir / f"{name}.csv")
    summarize(a.out_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
