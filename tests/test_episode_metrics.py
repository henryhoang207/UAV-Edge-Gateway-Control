"""Episode metrics: each one recomputed another way."""

from collections import defaultdict
from dataclasses import replace
from pathlib import Path

import pytest

from app.services.event_dispatch import EventFlights
from app.services.paper_eval import PAPER_POLICIES, run_paper_episode
from config import ENERGY, FLEET, UAV
from edge.event_gateway import EventGateway
from edge.thermal_model import ThermalParams, VisionCalibration
from sim.energy import estimate

RUNS = Path(__file__).resolve().parents[1] / "runs/paper"
PARAMS = ThermalParams.from_json(RUNS / "thermal_params.json")
HOT = replace(PARAMS, **{k: getattr(PARAMS, k) * 1.1 for k in ("dt_idle_c", "dt_320_c", "dt_320_2t_c", "dt_640_c")})
SLOW = replace(PARAMS, **{k: getattr(PARAMS, k) * 40.0 for k in ("l_base_320_s", "l_base_320_2t_s", "l_base_640_s")})
VISION = VisionCalibration.from_json(RUNS / "vision_calibration.json")
POLICIES = {p.policy_id: p for p in PAPER_POLICIES}
BASE = (FLEET.base_lat, FLEET.base_lon, FLEET.base_alt_m)


def _episode(policy, **kwargs):
    kwargs = {"workload": "osm_clustered_storm", "seed": 100, "n_reports": 8, "gateway_mode": "event"} | kwargs
    kwargs = {"thermal_params": PARAMS, "vision_cal": VISION, "return_details": True} | kwargs
    return run_paper_episode(POLICIES[policy], **kwargs)


def test_time_at_80_c_matches_a_fine_sampling_of_the_temperature_curve():
    gateway = EventGateway(params=HOT, vision=VISION, fixed_imgsz=640, use_thermal_gov=False)
    arrivals = [5.0 + 3.0 * i for i in range(30)] + [400.0 + 2.0 * i for i in range(30)]  # two bursts and a pause
    for i, arrival_s in enumerate(arrivals):
        gateway.submit(arrival_s, f"task-{i}")
    while gateway.advance(700.0) is not None:
        pass
    step_s = 0.02
    sampled_s = sum(gateway._temp_at((n + 0.5) * step_s) >= 80.0 for n in range(int(700.0 / step_s))) * step_s
    assert 20.0 < sampled_s < 600.0
    assert gateway.seconds_at_or_above(80.0, until_s=700.0) == pytest.approx(sampled_s, abs=0.1)
    assert gateway.seconds_at_or_above(200.0, until_s=700.0) == 0.0
    assert gateway.seconds_at_or_above(0.0, until_s=700.0) == pytest.approx(700.0)


def _landings(routes, launched_s, energy):
    """(battery at take-off, battery at landing, ready again at) for each landing, from the recorded flights alone."""
    by_drone = defaultdict(list)
    for r in routes:
        by_drone[r["drone_id"]].append(r)
    landed = []
    for flights in by_drone.values():
        flights.sort(key=lambda r: launched_s[r["mission_id"]])
        level = 100.0
        for r, after in zip(flights, [*flights[1:], None], strict=True):
            start = r["start"]
            flight = estimate(
                r["route"],
                start["battery_pct"],
                start_pos=(start["lat"], start["lon"], start["alt_m"]),
                cfg=energy,
                extra_survey_dwell_s=start["stop_dwell_s"],
                max_survey_waypoints_per_stop=start["stop_frames"],
            )
            home = [
                {"lat": BASE[0], "lon": BASE[1], "alt": UAV.default_altitude_m, "action": "fly"},
                {"lat": BASE[0], "lon": BASE[1], "alt": BASE[2], "action": "land"},
            ]
            back = estimate(home, flight.end_battery_pct, start_pos=flight.legs[-1].end, cfg=energy)
            landed_s = r["finished_s"] + back.duration_s
            if after is None or launched_s[after["mission_id"]] >= landed_s:
                swap = back.end_battery_pct < 60.0
                landed.append((level, back.end_battery_pct, landed_s + (energy.swap_duration_s if swap else 0.0)))
                level = 100.0 if swap else back.end_battery_pct
    return landed


@pytest.mark.episode
@pytest.mark.parametrize(
    ("policy", "run"),
    [
        # Inference 40 times slower: drones hover for minutes, which the reserve check of SSI does not expect.
        ("SSI-Auction+EE", {"n_drones": 2, "thermal_params": SLOW}),
        # Flights that gain stops in the air. Their time and battery still count from the launch.
        ("Insertion+EE+GW", {"n_drones": 2, "seed": 107, "n_reports": 10, "span_s": 120.0}),
    ],
)
def test_mission_landing_and_battery_metrics_match_the_recorded_flights(policy, run, monkeypatch):
    decided_s, refresh = [], EventFlights.refresh
    monkeypatch.setattr(
        EventFlights, "refresh", lambda self, db, now: decided_s.append(self.seconds(now)) or refresh(self, db, now)
    )
    ep, details = _episode(policy, **run)
    m, routes = details["metrics"], details["mission_routes"]
    launched_s = {}
    for d in details["decisions"]:  # a stop added in flight is a later entry for the same mission
        launched_s.setdefault(d.mission_id, d.at_s)
    assert (len(details["decisions"]) > len(routes)) == (policy == "Insertion+EE+GW")

    flown = _landings(routes, launched_s, ENERGY.__class__(power_model="multirotor", time_scale=1.0))
    landed = [after for _, after, _ in flown]
    assert m.landings == len(landed) > 0
    assert m.lowest_landing_battery_pct == pytest.approx(min(landed), abs=0.011)
    assert m.landings_below_reserve == sum(b < 25.0 for b in landed)
    assert (m.landings_below_reserve > 0) == (policy == "SSI-Auction+EE")
    assert ep.battery_swaps == sum(b < 60.0 for b in landed)
    assert ep.battery_used_pct == pytest.approx(sum(before - after for before, after, _ in flown), abs=0.05)
    times = [r["finished_s"] - launched_s[r["mission_id"]] for r in routes]
    assert m.mission_time_mean_s == pytest.approx(sum(times) / len(times), abs=0.011)
    assert m.all_served_s == pytest.approx(max(r["finished_s"] for r in routes), abs=0.011)

    # Every decision has a cause: a report, a tick every 15 s after it, the end of a survey, a drone ready at base.
    causes = [r["finished_s"] for r in routes] + [ready_s for _, _, ready_s in flown]
    reports = [0.0, *(at_s for at_s, _, _ in details["arrivals"])]
    for at_s in decided_s:
        since_report_s = at_s - max(r for r in reports if r <= at_s + 1e-6)
        assert min([abs(since_report_s - 15.0 * round(since_report_s / 15.0)), *(abs(at_s - c) for c in causes)]) < 0.01
