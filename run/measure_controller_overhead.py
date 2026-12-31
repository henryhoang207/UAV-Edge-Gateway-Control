"""Measure controller decision overhead (E4) for Adaptive-GW (Pi 3B) and SSD dispatch (coordinator)."""

from __future__ import annotations

import argparse
import json
import math
import statistics
import time
from pathlib import Path
from typing import Any

from app.services.allocators import CTADispatchAllocator
from app.services.paper_eval import PAPER_POLICIES, run_paper_episode
from config import FLEET, ROOT
from edge.thermal_model import ThermalParams, VisionCalibration


def _summary_stats(values_ms: list[float]) -> dict[str, Any]:
    if not values_ms:
        return {"n": 0, "mean_ms": 0.0, "p50_ms": 0.0, "p95_ms": 0.0, "p99_ms": 0.0, "max_ms": 0.0}
    ordered = sorted(values_ms)
    n = len(ordered)

    def _pct(q: float) -> float:
        idx = min(n - 1, max(0, math.ceil(q * n) - 1))
        return round(ordered[idx], 4)

    return {
        "n": n,
        "mean_ms": round(statistics.mean(ordered), 4),
        "p50_ms": round(statistics.median(ordered), 4),
        "p95_ms": _pct(0.95),
        "p99_ms": _pct(0.99),
        "max_ms": round(ordered[-1], 4),
    }


def measure_ssd_overhead(
    *,
    thermal_params: ThermalParams,
    vision_cal: VisionCalibration,
) -> dict[str, Any]:
    """Measure per-decision SSD scoring/allocation time across 30-seed tropical & 10-seed N=10 runs."""
    orig_fn = CTADispatchAllocator.allocate_with_gateway
    records: dict[str, list[float]] = {
        "cta_tropical_n6": [],
        "cta_zerobid_tropical_n6": [],
        "cta_scaleout_n10": [],
    }
    active_bucket = ["cta_tropical_n6"]

    def _wrapped(
        self: CTADispatchAllocator, db: Any, tasks: list[Any], fleet: list[Any], now: Any, **kwargs: Any
    ) -> Any:
        if not tasks or not fleet:
            return orig_fn(self, db, tasks, fleet, now, **kwargs)
        t0 = time.perf_counter_ns()
        res = orig_fn(self, db, tasks, fleet, now, **kwargs)
        elapsed_ms = (time.perf_counter_ns() - t0) / 1_000_000.0
        # Record active dispatch evaluations (tasks waiting & at least one feasible bid returned or considered).
        if res or any(getattr(d, "status", None) is not None for d in fleet):
            records[active_bucket[0]].append(elapsed_ms)
        return res

    CTADispatchAllocator.allocate_with_gateway = _wrapped  # type: ignore[method-assign]
    try:
        cta_spec = next(s for s in PAPER_POLICIES if s.policy_id == "CTA-Dispatch")
        zerobid_spec = next(s for s in PAPER_POLICIES if s.policy_id == "CTA-ZeroBid")

        active_bucket[0] = "cta_tropical_n6"
        for seed in range(100, 130):
            run_paper_episode(
                cta_spec,
                workload="osm_tropical_sustained",
                seed=seed,
                n_reports=48,
                span_s=240.0,
                n_drones=6,
                t_ambient_c=31.0,
                thermal_params=thermal_params,
                vision_cal=vision_cal,
                fleet_cfg=FLEET,
            )

        active_bucket[0] = "cta_zerobid_tropical_n6"
        for seed in range(100, 130):
            run_paper_episode(
                zerobid_spec,
                workload="osm_tropical_sustained",
                seed=seed,
                n_reports=48,
                span_s=240.0,
                n_drones=6,
                t_ambient_c=31.0,
                thermal_params=thermal_params,
                vision_cal=vision_cal,
                fleet_cfg=FLEET,
            )

        active_bucket[0] = "cta_scaleout_n10"
        for seed in range(100, 110):
            run_paper_episode(
                cta_spec,
                workload="osm_tropical_sustained",
                seed=seed,
                n_reports=36,
                span_s=180.0,
                n_drones=10,
                t_ambient_c=31.0,
                thermal_params=thermal_params,
                vision_cal=vision_cal,
                fleet_cfg=FLEET,
            )
    finally:
        CTADispatchAllocator.allocate_with_gateway = orig_fn  # type: ignore[method-assign]

    return {key: _summary_stats(vals) for key, vals in records.items()}


def main() -> None:
    p = argparse.ArgumentParser(description="Measure E4 controller decision overhead (SSD + Adaptive-GW).")
    p.add_argument("--pi-json", type=Path, default=None, help="Optional Pi Adaptive-GW measurement JSON to merge.")
    p.add_argument("--out", type=Path, default=ROOT / "runs" / "paper" / "e4_controller_overhead.json")
    a = p.parse_args()

    tp_path = ROOT / "runs" / "paper" / "thermal_params.json"
    vc_path = ROOT / "runs" / "paper" / "vision_calibration.json"
    thermal_params = ThermalParams.from_json(tp_path) if tp_path.is_file() else ThermalParams()
    vision_cal = VisionCalibration.from_json(vc_path) if vc_path.is_file() else VisionCalibration()

    ssd_stats = measure_ssd_overhead(thermal_params=thermal_params, vision_cal=vision_cal)
    payload: dict[str, Any] = {"ssd_dispatch": ssd_stats}
    if a.pi_json is not None and a.pi_json.is_file():
        payload["pi_adaptive_gw"] = json.loads(a.pi_json.read_text(encoding="utf-8"))
    elif a.out.is_file():
        existing = json.loads(a.out.read_text(encoding="utf-8"))
        if "pi_adaptive_gw" in existing:
            payload["pi_adaptive_gw"] = existing["pi_adaptive_gw"]

    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Wrote E4 overhead results -> {a.out}")
    print(json.dumps(payload, indent=2))


if __name__ == "__main__":
    main()
