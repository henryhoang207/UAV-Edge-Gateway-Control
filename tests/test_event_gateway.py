"""Event-ordered gateway: checks."""

import random
from collections import defaultdict
from dataclasses import asdict
from pathlib import Path

import pytest

from app.services.flight_planner import extract_route_targets
from app.services.paper_eval import PAPER_POLICIES, run_paper_episode
from config import ENERGY, FLEET, MOCK, ThermalEdgeConfig
from edge.event_gateway import EventGateway
from edge.thermal_model import GatewayQueueSimulator, ThermalParams, VisionCalibration
from edge.worker import AdaptiveEdgePolicy
from sim.energy import destination, estimate, haversine_m

RUNS = Path(__file__).resolve().parents[1] / "runs/paper"
PARAMS = ThermalParams.from_json(RUNS / "thermal_params.json")
VISION = VisionCalibration.from_json(RUNS / "vision_calibration.json")
POLICIES = {p.policy_id: p for p in PAPER_POLICIES}
BASE = (FLEET.base_lat, FLEET.base_lon)


class _StartsLow(AdaptiveEdgePolicy):
    """Always 320 px first, so that unclear views are run again at 640 px. The real governor hardly ever does that."""

    def __init__(self):
        super().__init__(ThermalEdgeConfig(t_warn_c=500.0, t_thread_cap_c=500.0))

    def choose_imgsz(self, **_):
        return 320


def _gateway(cls, *, ambient_c=25.0, **kwargs):
    params = ThermalParams(**{**asdict(PARAMS), "t_ambient_c": ambient_c})
    return cls(params=params, vision=VISION, **kwargs)


def _episode(policy, mode, **kwargs):
    kwargs = {"workload": "osm_clustered_storm", "seed": 100, "n_reports": 8, "tail_step_s": 15.0} | kwargs
    return run_paper_episode(
        POLICIES[policy], gateway_mode=mode, thermal_params=PARAMS, vision_cal=VISION, return_details=True, **kwargs
    )


def _double_booked(routes):
    """Flights that leave before the same drone's previous flight has ended."""
    by_drone = defaultdict(list)
    for r in routes:
        by_drone[r["drone_id"]].append((r["launched_s"], r["finished_s"]))
    return sum(b[0] < a[1] - 1e-3 for ms in by_drone.values() for a, b in zip(sorted(ms), sorted(ms)[1:], strict=False))


# --- One drone alone gives the conference result ---------------------------------------------------------------
@pytest.mark.parametrize("ambient_c", [25.0, 34.0])
@pytest.mark.parametrize(
    "control",
    [
        {},  # adaptive resolution, 2-thread cap, early exit, escalation
        {"use_early_exit": False},
        {"fixed_imgsz": 640, "use_thermal_gov": False},
        {"fixed_imgsz": 320, "use_thermal_gov": False, "use_early_exit": False},
        {"policy": _StartsLow()},
    ],
)
def test_orbits_that_never_overlap_give_the_conference_result(control, ambient_c):
    conference = _gateway(GatewayQueueSimulator, ambient_c=ambient_c, seed=7, **control)
    event = _gateway(EventGateway, ambient_c=ambient_c, seed=7, **control)
    rng = random.Random(1)
    arrival_s = 3.0
    modes = set()
    for i in range(40):  # one after the other with short gaps, so the Pi heats up
        expected = conference.execute_survey(arrival_s, task_key=f"task-{i}")
        event.submit(arrival_s, f"task-{i}")
        assert event.advance(float("inf")) == (f"task-{i}", expected)
        event.now_s = expected.finish_s
        modes |= set(expected.imgsz_history)
        arrival_s = expected.finish_s + rng.uniform(0.5, 6.0)
    for total in ("latencies_ms", "throttled_time_s", "total_service_s", "peak_temp_c", "frames_320_2t", "trace"):
        assert getattr(event, total) == getattr(conference, total), total
    if not control and ambient_c == 34.0:  # the test is only worth something if the control really switched
        assert modes == {320, 640}
        assert conference.frames_320_2t > 0
    if "policy" in control:
        assert sum(f.downlink_s == 0.0 for f in event.frames) > 5  # escalations


@pytest.mark.episode
@pytest.mark.parametrize(
    ("policy", "workload", "seed"),
    [
        ("FIFO-Idle", "osm_clustered_storm", 101),
        ("SSI-Auction+EE+GW", "osm_clustered_storm", 102),
        ("CTA-Dispatch", "light", 100),
    ],
)
def test_an_episode_with_one_drone_gives_the_conference_result(policy, workload, seed):
    conference, details = _episode(policy, "conference", workload=workload, seed=seed, n_drones=1)
    # The first dispatcher can launch a busy drone in the past (docs/simulator_faults.md): such a run is no reference.
    assert _double_booked(details["mission_routes"]) == 0
    event, _ = _episode(policy, "event", workload=workload, seed=seed, n_drones=1)
    assert asdict(event) == asdict(conference)


# --- Queueing in arrival order ---------------------------------------------------------------------------------
def test_two_drones_arriving_together_second_waits_one_service_time():
    gateway = _gateway(EventGateway, fixed_imgsz=640, use_thermal_gov=False)
    gateway.submit(100.0, "task-1")
    gateway.submit(100.0, "task-2")
    gateway.advance(102.5)
    first, second = gateway.frames[:2]
    assert (first.task_key, second.task_key) == ("task-1", "task-2")
    assert first.start_s == first.ready_s == second.ready_s
    assert second.start_s - second.ready_s == pytest.approx(PARAMS.l_base_640_s, abs=1e-9)


def test_an_escalation_waits_behind_the_views_that_reached_the_pi_before_it():
    waited = 0
    for seed in range(20):
        gateway = _gateway(EventGateway, seed=seed, policy=_StartsLow())
        rng = random.Random(seed)
        for i in range(12):
            gateway.submit(rng.uniform(0.0, 25.0), f"task-{i}")
        while gateway.advance(float("inf")) is not None:
            pass
        in_service_order = sorted(gateway.frames, key=lambda f: f.start_s)
        ready_s = [f.ready_s for f in in_service_order]
        assert ready_s == sorted(ready_s), seed
        waited += sum(f.downlink_s == 0.0 and f.start_s > f.ready_s for f in in_service_order)
    assert waited > 20


def _late_launch_early_arrival():
    """Drone 1 flies to a far target; drone 2 launches much later to a near one and gets there 0.4 s earlier."""
    far, near = destination(BASE, 0.0, 1500.0), destination(BASE, 90.0, 300.0)
    lead_s = (haversine_m(BASE, far) - haversine_m(BASE, near)) / ENERGY.cruise_speed_mps
    return [(0.0, *far), (lead_s - 0.4, *near)]


def test_a_drone_that_launches_later_but_arrives_first_makes_the_earlier_one_wait():
    run = {"report_arrivals": _late_launch_early_arrival(), "n_drones": 2}
    _, details = _episode("FIFO-Idle", "event", **run)
    orbits = details["survey_executions"]
    launch_s = {r["report_ids"][0]: r["launched_s"] for r in details["mission_routes"]}
    assert launch_s[1] < launch_s[2]
    assert orbits[1]["arrival_s"] - orbits[2]["arrival_s"] == pytest.approx(0.4, abs=0.01)
    first_view = {k: next(f for f in details["gateway_frames"] if f.task_key == f"task-{k}") for k in (1, 2)}
    assert first_view[2].start_s == first_view[2].ready_s
    assert first_view[1].start_s == first_view[2].end_s > first_view[1].ready_s

    # The conference gateway fixes drone 1's orbit at launch, so drone 1 never waits.
    _, conference = _episode("FIFO-Idle", "conference", **run)
    assert conference["survey_executions"][1]["queue_wait_s"] == 0.0


# --- End time and battery come from the shared flight estimate --------------------------------------------------
def _served(frames, downlink_s):
    """Gateway time and views per task, rebuilt from the raw log of inferences."""
    by_task = defaultdict(list)
    for f in frames:
        by_task[int(f.task_key.removeprefix("task-"))].append(f)
    out = {}
    for task_id, fs in by_task.items():
        # An escalation re-runs the same view at once: no new downlink.
        views = 1 + sum(b.ready_s > a.end_s + 1e-9 for a, b in zip(fs, fs[1:], strict=False))
        out[task_id] = (sum(f.end_s - f.ready_s for f in fs) + views * downlink_s, min(MOCK.survey_points, len(fs)))
    return out


@pytest.mark.episode
@pytest.mark.parametrize("policy", ["SSI-Auction+EE+GW", "CTA-Dispatch", "Insertion+EE+GW"])
def test_mission_end_and_battery_equal_the_shared_estimate_with_what_really_happened(policy):
    ep, details = _episode(policy, "event", workload="osm_tropical_sustained", n_reports=20, span_s=60.0, n_drones=4)
    assert ep.tasks_served == ep.tasks_total
    routes = details["mission_routes"]
    assert _double_booked(routes) == 0
    served = _served(details["gateway_frames"], PARAMS.downlink_s)
    where = {i: (lat, lon) for i, (_, lat, lon) in enumerate(details["arrivals"], 1)}
    energy = ENERGY.__class__(power_model="multirotor", time_scale=1.0)

    end_battery = {}
    for r in routes:
        stops = [
            min(served, key=lambda t, xy=xy: haversine_m(where[t], xy)) for xy in extract_route_targets(r["route"])
        ]
        start = r["start"]
        est = estimate(
            r["route"],
            start["battery_pct"],
            start_pos=(start["lat"], start["lon"], start["alt_m"]),
            cfg=energy,
            extra_survey_dwell_s=[served[t][0] for t in stops],
            max_survey_waypoints_per_stop=[served[t][1] for t in stops],
        )
        assert r["finished_s"] - r["dispatch_s"] == pytest.approx(est.duration_s, abs=0.011)  # both are rounded
        end_battery[r["drone_id"], round(r["finished_s"], 3)] = est.end_battery_pct

    # The battery the simulation really used: a drone that launches again right away starts with what was left.
    chained = [
        (r["start"]["battery_pct"], end_battery[key])
        for r in routes
        if (key := (r["drone_id"], round(r["dispatch_s"], 3))) in end_battery
    ]
    assert len(chained) >= 3
    for used, expected in chained:
        assert used == pytest.approx(expected, abs=0.011)
    if policy == "Insertion+EE+GW":
        assert max(len(extract_route_targets(r["route"])) for r in routes) >= 2
    assert ep.mean_queue_wait_s > 0.0

    # Waiting time: from the report to the arrival that the gateway saw, plus the gateway time of the orbit.
    reached_pi_s = {}
    for f in details["gateway_frames"]:
        reached_pi_s.setdefault(int(f.task_key.removeprefix("task-")), f.ready_s)
    waits = [
        reached_pi_s[t] - PARAMS.downlink_s + dwell_s - details["arrivals"][t - 1][0]
        for t, (dwell_s, _) in served.items()
    ]
    assert ep.mean_wait_s == pytest.approx(sum(waits) / len(waits), abs=0.011)
    assert ep.worst_wait_s == pytest.approx(max(waits), abs=0.011)
