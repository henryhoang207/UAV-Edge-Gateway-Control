"""E2/E3 analysis of the 100-site live LAN HIL logs (Table V + Table VI sweeps).

Read-only: reads runs/paper/live_hil_100_*/ and writes CSVs next to this script.
Standalone on purpose (does not import the repo's config or run modules).

Run from the repo root:
    set PYTHONDONTWRITEBYTECODE=1
    python analysis/analyze_hil.py
"""

from __future__ import annotations

import csv
import json
import math
import re
import statistics
from collections import defaultdict
from pathlib import Path

import numpy as np
from scipy.stats import t as student_t

HERE = Path(__file__).resolve().parent
RUNS = HERE.parent / "runs" / "paper"
MODES = ("static_640", "early_exit_640", "cta_adaptive")
N_SURVEYS = 20

CONDITIONS = {
    "main_c3_cold": "live_hil_100_c3_cold",
    "heat_soaked": "live_hil_100_c3_hot",
    "c1": "live_hil_100_c1",
    "c5": "live_hil_100_c5",
    "gap2s": "live_hil_100_gap2s",
    "gap9s": "live_hil_100_gap9s",
    "sealed": "live_hil_100_sealed",
}

# Values quoted in the paper (Section 5.3, Tables 4 and 5) for the comparison column.
PAPER_MEANS = {
    "main_c3_cold": {
        "queue_wait_ms": {"static_640": 746.6, "early_exit_640": 559.3, "cta_adaptive": 188.5},
        "dwell_s": {"static_640": 13.02, "early_exit_640": 7.61, "cta_adaptive": 4.41},
    },
    "heat_soaked": {
        "dwell_s": {"early_exit_640": 10.05, "cta_adaptive": 3.30},
        "queue_wait_ms": {"early_exit_640": 910.0, "cta_adaptive": 106.7},
    },
    "c1": {
        "dwell_s": {"early_exit_640": 5.24, "cta_adaptive": 5.24},
        "queue_wait_ms": {"early_exit_640": 0.0, "cta_adaptive": 0.0},
    },
    "c5": {
        "dwell_s": {"early_exit_640": 12.27, "cta_adaptive": 5.11},
        "queue_wait_ms": {"early_exit_640": 1374.4, "cta_adaptive": 280.7},
    },
    "gap2s": {
        "dwell_s": {"early_exit_640": 14.50, "cta_adaptive": 5.98},
        "queue_wait_ms": {"early_exit_640": 1745.1, "cta_adaptive": 650.2},
    },
    "gap9s": {
        "dwell_s": {"early_exit_640": 5.58, "cta_adaptive": 5.28},
        "queue_wait_ms": {"early_exit_640": 17.4, "cta_adaptive": 7.8},
    },
    "sealed": {
        "dwell_s": {"early_exit_640": 15.19, "cta_adaptive": 4.02},
        "queue_wait_ms": {"early_exit_640": 1684.2, "cta_adaptive": 120.1},
    },
}
PAPER_RULES = {  # (TP, FP, F1) per 20-site burst, main c=3 run
    "any_2": {"static_640": (9.8, 3.0, 0.864), "early_exit_640": (9.8, 3.0, 0.864), "cta_adaptive": (9.9, 3.3, 0.862)},
    "conf_0.40": {
        "static_640": (9.8, 1.6, 0.918),
        "early_exit_640": (9.8, 1.6, 0.918),
        "cta_adaptive": (9.6, 1.5, 0.914),
    },
    "strong_2": {
        "static_640": (9.2, 0.2, 0.948),
        "early_exit_640": (9.2, 0.2, 0.948),
        "cta_adaptive": (9.1, 0.6, 0.925),
    },
}
RULES = {
    "any_2": lambda r: int(r["detections"]) > 0,
    "conf_0.40": lambda r: float(r["top_conf"]) >= 0.40,
    "strong_2": lambda r: float(r["top_conf"]) >= 0.55,
}


def truthy(v) -> bool:
    return str(v).strip().lower() == "true"


def read_csv(p: Path) -> list[dict]:
    with p.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def ci95(vals: list[float]) -> float:
    n = len(vals)
    if n < 2:
        return 0.0
    sd = statistics.stdev(vals)
    if sd == 0.0 or not math.isfinite(sd):
        return 0.0
    return float(student_t.ppf(0.975, n - 1)) * sd / math.sqrt(n)


def pct(vals, q: float) -> float:
    return float(np.percentile(np.asarray(vals, dtype=float), q))  # numpy default 'linear' (type 7)


def nearest_rank_script(vals, q: float) -> float:
    """The estimator live_hil_experiment.py uses for p95_latency_ms: sorted[min(n-1, int(q*n))]."""
    s = sorted(vals)
    return float(s[min(len(s) - 1, int(q * len(s)))])


def effective_views(rows: list[dict]) -> list[dict]:
    """Same as live_hil_experiment._effective_views: an escalated 640 row replaces its 320 row."""
    eff: list[dict] = []
    for fr in sorted(rows, key=lambda r: int(r["req_id"])):
        if truthy(fr.get("escalated")) and eff:
            eff[-1] = fr
        else:
            eff.append(fr)
    return eff


def load_condition(dirname: str) -> dict[str, dict[int, dict]]:
    d = RUNS / dirname
    out: dict[str, dict[int, dict]] = {m: {} for m in MODES}
    for mode in MODES:
        for p in d.glob(f"live_hil_{mode}_r*.csv"):
            m = re.fullmatch(rf"live_hil_{mode}_r(\d+)\.csv", p.name)
            if not m:
                continue
            rep = int(m.group(1))
            out[mode][rep] = {
                "frames": read_csv(p),
                "orbits": read_csv(p.with_name(p.stem + "_orbits.csv")),
                "files": [p.name, p.stem + "_orbits.csv"],
            }
    return out


def conformance(cond: str, mode: str, reps: dict[int, dict], cap_threads: int) -> dict:
    """Replay the HEAD controller rules (edge/worker.py) against the logged frames of one condition/mode."""
    c = defaultdict(int)
    first_view_t: list[float] = []
    for rd in reps.values():
        by_s = defaultdict(list)
        for fr in rd["frames"]:
            by_s[int(fr["survey_idx"])].append(fr)
        for rows in by_s.values():
            rows.sort(key=lambda r: int(r["req_id"]))
            gov = mode == "cta_adaptive"
            prev = None
            expect_esc = False
            strong = 0
            views = 0
            for i, r in enumerate(rows):
                sz, thr, esc = int(r["imgsz"]), int(r["threads_used"]), truthy(r["escalated"])
                t_now = float(r["temp_c"]) if r["temp_c"] not in ("", "None") else None
                q_now = int(r["queue_depth"])
                if esc != expect_esc:
                    c["escalation_mismatch"] += 1
                if esc:
                    c["escalated_rows"] += 1
                    if (sz, thr) != (640, 4):
                        c["escalated_not_640_4T"] += 1
                else:
                    if i == 0:
                        c["first_views"] += 1
                        if (sz, thr) != (640, 4):
                            c["first_view_not_640_4T"] += 1
                        if t_now is not None:
                            first_view_t.append(t_now)
                    else:
                        c["later_views"] += 1
                        pt = float(prev["temp_c"]) if prev["temp_c"] not in ("", "None") else None
                        pq = int(prev["queue_depth"])
                        hot = pt is not None and pt >= 72.0
                        exp_sz = 640 if not gov else (320 if (hot or pq >= 1) else 640)
                        exp_thr = (cap_threads if hot else 4) if gov else 4
                        if sz != exp_sz:
                            c["imgsz_mismatch"] += 1
                        if thr != exp_thr:
                            c["threads_mismatch"] += 1
                    views += 1
                if esc:
                    pass
                # decide whether the next row must be an escalation (only for 320 rows under the governor)
                expect_esc = (
                    gov
                    and not esc
                    and sz <= 320
                    and int(r["detections"]) > 0
                    and 0.25 <= float(r["top_conf"]) < 0.55
                    and (t_now is None or t_now < 72.0)
                    and q_now < 1
                )
                # count strong views on the effective view (escalated row replaces its 320 row)
                if not expect_esc:
                    strong += 1 if float(r["top_conf"]) >= 0.55 else 0
                    stop_now = mode != "static_640" and strong >= 2
                    if stop_now and i != len(rows) - 1:
                        c["ran_past_early_exit"] += 1
                prev = r
            if expect_esc:
                c["missing_final_escalation"] += 1
            if mode != "static_640" and strong < 2 and views != 8:
                c["stopped_early_without_2_strong"] += 1
            if mode == "static_640" and views != 8:
                c["static_not_8_views"] += 1
    out = {"condition": cond, "mode": mode, "cap_threads": cap_threads, **c}
    if first_view_t:
        out["first_view_temp_max"] = max(first_view_t)
        out["first_views_at_ge_72C"] = sum(1 for t in first_view_t if t >= 72.0)
    return out


def fmt(x: float, nd: int = 3) -> str:
    return f"{x:.{nd}f}"


def main() -> None:
    reproduce_rows, pooled_rows, perrep_rows, conf_rows, check_rows, perrep_conf_rows = [], [], [], [], [], []
    files_used: list[str] = []
    conform_rows: list[dict] = []
    start_rows: list[dict] = []

    for cond, dirname in CONDITIONS.items():
        data = load_condition(dirname)
        full = json.loads((RUNS / dirname / "live_hil_summary.json").read_text(encoding="utf-8"))
        summary = full["summary"]
        cap = int(full["config"].get("cap_threads", 2))
        for mode in MODES:
            conform_rows.append(conformance(cond, mode, data[mode], cap))
        for mode in MODES:
            for run in full["runs"][mode]:
                start_rows.append(
                    {
                        "condition": cond,
                        "mode": mode,
                        "start_temp_c": run.get("start_temp_c"),
                        "peak_temp_c": run.get("peak_temp_c"),
                    }
                )
        files_used.append(f"{dirname}/  ({', '.join(f'{m}: {len(data[m])} repeats' for m in MODES)})")

        # ---------- integrity checks ----------
        site_lists: dict[int, dict[str, list]] = defaultdict(dict)
        for mode in MODES:
            for rep, rd in sorted(data[mode].items()):
                orbits, frames = rd["orbits"], rd["frames"]
                by_s = defaultdict(list)
                for fr in frames:
                    by_s[int(fr["survey_idx"])].append(fr)
                q_mismatch = sum(
                    1
                    for o in orbits
                    if abs(
                        float(o["total_queue_wait_ms"])
                        - sum(float(f["queue_wait_ms"]) for f in by_s[int(o["survey_idx"])])
                    )
                    > 0.05
                )
                lat_mismatch = sum(
                    1
                    for o in orbits
                    if abs(
                        float(o["total_latency_ms"]) - sum(float(f["latency_ms"]) for f in by_s[int(o["survey_idx"])])
                    )
                    > 0.05
                )
                confirmed_vs_any2 = sum(
                    1
                    for o in orbits
                    if truthy(o["confirmed"])
                    != (sum(1 for r in effective_views(by_s[int(o["survey_idx"])]) if int(r["detections"]) > 0) >= 2)
                )
                n_pos = sum(1 for o in orbits if truthy(o["gt_positive"]))
                site_lists[rep][mode] = sorted((int(o["survey_idx"]), o["site_id"]) for o in orbits)
                nz = [float(f["top_conf"]) for f in frames if int(f["detections"]) > 0]
                check_rows.append(
                    {
                        "condition": cond,
                        "mode": mode,
                        "repeat": rep,
                        "n_orbits": len(orbits),
                        "n_frames": len(frames),
                        "n_pos": n_pos,
                        "n_neg": len(orbits) - n_pos,
                        "orbit_qwait_ne_sum_frames": q_mismatch,
                        "orbit_latency_ne_sum_frames": lat_mismatch,
                        "confirmed_ne_any2": confirmed_vs_any2,
                        "min_nonzero_top_conf": min(nz) if nz else "",
                        "n_escalated": sum(1 for f in frames if truthy(f["escalated"])),
                        "max_threads_320": max(
                            (int(f["threads_used"]) for f in frames if int(f["imgsz"]) <= 320), default=""
                        ),
                        "min_threads": min(int(f["threads_used"]) for f in frames),
                    }
                )
        same_sites = all(len({tuple(v) for v in site_lists[r].values()}) == 1 for r in site_lists)
        check_rows.append(
            {
                "condition": cond,
                "mode": "ALL",
                "repeat": "",
                "n_orbits": f"same site list per repeat across modes: {same_sites}",
            }
        )

        # EE-640 vs Static-640 per-view determinism on common prefix (both fixed 640/4T, no escalation).
        mism = total = 0
        for rep in data["static_640"]:
            if rep not in data["early_exit_640"]:
                continue

            def views(rd):
                by = defaultdict(list)
                for fr in rd["frames"]:
                    by[next(o["site_id"] for o in rd["orbits"] if o["survey_idx"] == fr["survey_idx"])].append(fr)
                return {k: sorted(v, key=lambda row: int(row["req_id"])) for k, v in by.items()}

            sv, ev = views(data["static_640"][rep]), views(data["early_exit_640"][rep])
            for site, erows in ev.items():
                for a, b in zip(sv.get(site, []), erows, strict=False):
                    total += 1
                    if (
                        int(a["detections"]) != int(b["detections"])
                        or abs(float(a["top_conf"]) - float(b["top_conf"])) > 1e-3
                    ):
                        mism += 1
        check_rows.append(
            {
                "condition": cond,
                "mode": "static_vs_ee_view_prefix",
                "repeat": "",
                "n_orbits": f"{mism} of {total} views differ (detections or top_conf)",
            }
        )

        for mode in MODES:
            reps = sorted(data[mode])
            if not reps:
                continue
            # ---------- reproduce the script's estimators ----------
            rep_q = [statistics.mean(float(f["queue_wait_ms"]) for f in data[mode][r]["frames"]) for r in reps]
            rep_d = [
                sum(
                    (float(o["total_latency_ms"]) + float(o["total_queue_wait_ms"])) / 1000.0
                    for o in data[mode][r]["orbits"]
                )
                / N_SURVEYS
                for r in reps
            ]
            all_frames_q = [float(f["queue_wait_ms"]) for r in reps for f in data[mode][r]["frames"]]
            all_dwell = [
                (float(o["total_latency_ms"]) + float(o["total_queue_wait_ms"])) / 1000.0
                for r in reps
                for o in data[mode][r]["orbits"]
            ]
            s = summary.get(mode, {})
            pm = PAPER_MEANS.get(cond, {})
            reproduce_rows.append(
                {
                    "condition": cond,
                    "mode": mode,
                    "repeats": len(reps),
                    "qwait_ms_mean_of_repeat_means": round(statistics.mean(rep_q), 2),
                    "qwait_ms_ci95": round(ci95(rep_q), 2),
                    "qwait_ms_summary_json": s.get("mean_queue_wait_ms_mean"),
                    "qwait_ms_paper": pm.get("queue_wait_ms", {}).get(mode, ""),
                    "qwait_ms_pooled_frame_mean": round(statistics.mean(all_frames_q), 2),
                    "dwell_s_mean_of_repeat_means": round(statistics.mean(rep_d), 3),
                    "dwell_s_ci95": round(ci95(rep_d), 3),
                    "dwell_s_summary_json": s.get("mean_orbit_dwell_s_mean"),
                    "dwell_s_paper": pm.get("dwell_s", {}).get(mode, ""),
                    "frames_per_repeat_mean": round(statistics.mean(len(data[mode][r]["frames"]) for r in reps), 2),
                }
            )

            # ---------- E2 pooled ----------
            dwell_by_gt = {
                gtv: [
                    (float(o["total_latency_ms"]) + float(o["total_queue_wait_ms"])) / 1000.0
                    for r in reps
                    for o in data[mode][r]["orbits"]
                    if truthy(o["gt_positive"]) == gtv
                ]
                for gtv in (True, False)
            }
            for metric, vals, unit in (
                ("orbit_dwell_pos_sites", dwell_by_gt[True], "s"),
                ("orbit_dwell_neg_sites", dwell_by_gt[False], "s"),
            ):
                pooled_rows.append(
                    {
                        "condition": cond,
                        "mode": mode,
                        "metric": metric,
                        "unit": unit,
                        "n": len(vals),
                        "mean": round(statistics.mean(vals), 3),
                        "p50": round(pct(vals, 50), 3),
                        "p95": round(pct(vals, 95), 3),
                        "p99": round(pct(vals, 99), 3),
                        "max": round(max(vals), 3),
                        "p95_nearest_rank": round(nearest_rank_script(vals, 0.95), 3),
                        "p99_nearest_rank": round(nearest_rank_script(vals, 0.99), 3),
                    }
                )
            for metric, vals, unit in (("orbit_dwell", all_dwell, "s"), ("frame_queue_wait", all_frames_q, "ms")):
                pooled_rows.append(
                    {
                        "condition": cond,
                        "mode": mode,
                        "metric": metric,
                        "unit": unit,
                        "n": len(vals),
                        "mean": round(statistics.mean(vals), 3),
                        "p50": round(pct(vals, 50), 3),
                        "p95": round(pct(vals, 95), 3),
                        "p99": round(pct(vals, 99), 3),
                        "max": round(max(vals), 3),
                        "p95_nearest_rank": round(nearest_rank_script(vals, 0.95), 3),
                        "p99_nearest_rank": round(nearest_rank_script(vals, 0.99), 3),
                        "share_zero": round(sum(1 for v in vals if v <= 0.05) / len(vals), 3) if unit == "ms" else "",
                    }
                )
                # ---------- E2 per-repeat ----------
                per = []
                for r in reps:
                    if metric == "orbit_dwell":
                        v = [
                            (float(o["total_latency_ms"]) + float(o["total_queue_wait_ms"])) / 1000.0
                            for o in data[mode][r]["orbits"]
                        ]
                    else:
                        v = [float(f["queue_wait_ms"]) for f in data[mode][r]["frames"]]
                    per.append((len(v), pct(v, 50), pct(v, 95), pct(v, 99), max(v)))
                p50s, p95s, p99s, mxs = ([x[i] for x in per] for i in (1, 2, 3, 4))
                perrep_rows.append(
                    {
                        "condition": cond,
                        "mode": mode,
                        "metric": metric,
                        "unit": unit,
                        "repeats": len(reps),
                        "n_per_repeat_mean": round(statistics.mean(x[0] for x in per), 1),
                        "p50_mean": round(statistics.mean(p50s), 3),
                        "p50_ci95": round(ci95(p50s), 3),
                        "p95_mean": round(statistics.mean(p95s), 3),
                        "p95_ci95": round(ci95(p95s), 3),
                        "p99_mean": round(statistics.mean(p99s), 3),
                        "p99_ci95": round(ci95(p99s), 3),
                        "max_mean": round(statistics.mean(mxs), 3),
                        "max_ci95": round(ci95(mxs), 3),
                    }
                )

            # ---------- E3 ----------
            for rule, hit in RULES.items():
                pooled = {"tp": 0, "fp": 0, "tn": 0, "fn": 0}
                per_f1, per_counts = [], []
                fp_sites, fn_sites = set(), set()
                for r in reps:
                    by_s = defaultdict(list)
                    for fr in data[mode][r]["frames"]:
                        by_s[int(fr["survey_idx"])].append(fr)
                    c = {"tp": 0, "fp": 0, "tn": 0, "fn": 0}
                    for o in data[mode][r]["orbits"]:
                        gt = truthy(o["gt_positive"])
                        pred = sum(1 for v in effective_views(by_s[int(o["survey_idx"])]) if hit(v)) >= 2
                        k = ("tp" if pred else "fn") if gt else ("fp" if pred else "tn")
                        c[k] += 1
                        if k == "fp":
                            fp_sites.add(o["site_id"])
                        if k == "fn":
                            fn_sites.add(o["site_id"])
                    for k in c:
                        pooled[k] += c[k]
                    # paper/script convention: precision = 1.0 when TP+FP = 0
                    prec = round(c["tp"] / (c["tp"] + c["fp"]), 4) if c["tp"] + c["fp"] else 1.0
                    rec = round(c["tp"] / (c["tp"] + c["fn"]), 4) if c["tp"] + c["fn"] else 1.0
                    per_f1.append(round(2 * prec * rec / (prec + rec), 4) if prec + rec else 0.0)
                    per_counts.append(c)
                    perrep_conf_rows.append(
                        {"condition": cond, "mode": mode, "rule": rule, "repeat": r, **c, "f1": per_f1[-1]}
                    )
                tp, fp, tn, fn = pooled["tp"], pooled["fp"], pooled["tn"], pooled["fn"]
                prec = tp / (tp + fp) if tp + fp else float("nan")
                rec = tp / (tp + fn) if tp + fn else float("nan")
                f1 = 2 * prec * rec / (prec + rec) if prec + rec else float("nan")
                paper = PAPER_RULES.get(rule, {}).get(mode) if cond == "main_c3_cold" else None
                n = len(reps)
                conf_rows.append(
                    {
                        "condition": cond,
                        "mode": mode,
                        "rule": rule,
                        "repeats": n,
                        "TP": tp,
                        "FP": fp,
                        "TN": tn,
                        "FN": fn,
                        "TP_per_rep": round(tp / n, 2),
                        "FP_per_rep": round(fp / n, 2),
                        "TN_per_rep": round(tn / n, 2),
                        "FN_per_rep": round(fn / n, 2),
                        "precision": round(prec, 4),
                        "recall": round(rec, 4),
                        "FPR": round(fp / (fp + tn), 4),
                        "F1_pooled": round(f1, 4),
                        "F1_mean_of_repeats": round(statistics.mean(per_f1), 4),
                        "F1_ci95": round(ci95(per_f1), 4),
                        "unique_sites_ever_FP": len(fp_sites),
                        "unique_sites_ever_FN": len(fn_sites),
                        "paper_TP": paper[0] if paper else "",
                        "paper_FP": paper[1] if paper else "",
                        "paper_F1": paper[2] if paper else "",
                    }
                )

    def write(name: str, rows: list[dict]) -> None:
        keys: list[str] = []
        for r in rows:
            for k in r:
                if k not in keys:
                    keys.append(k)
        with (HERE / name).open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=keys)
            w.writeheader()
            w.writerows(rows)

    write("reproduce_means.csv", reproduce_rows)
    write("e2_pooled_percentiles.csv", pooled_rows)
    write("e2_per_repeat_percentiles.csv", perrep_rows)
    write("e3_confusion.csv", conf_rows)
    write("e3_confusion_per_repeat.csv", perrep_conf_rows)
    write("data_checks.csv", check_rows)
    write("algorithm_conformance.csv", conform_rows)
    st = defaultdict(list)
    for r in start_rows:
        if r["start_temp_c"] is not None:
            st[(r["condition"], r["mode"])].append(float(r["start_temp_c"]))
    write(
        "start_temps.csv",
        [
            {
                "condition": k[0],
                "mode": k[1],
                "n": len(v),
                "start_temp_mean": round(statistics.mean(v), 2),
                "start_temp_min": min(v),
                "start_temp_max": max(v),
            }
            for k, v in st.items()
        ],
    )
    (HERE / "files_used.txt").write_text("\n".join(files_used) + "\n", encoding="utf-8")
    print("wrote", len(reproduce_rows), len(pooled_rows), len(perrep_rows), len(conf_rows), len(check_rows))


if __name__ == "__main__":
    main()
