"""The dwell estimate: no look-ahead, and right when nothing is uncertain."""

import math
import random
from collections import defaultdict
from dataclasses import asdict
from pathlib import Path

import pytest

from app.services.event_dispatch import EventFlights
from app.services.paper_eval import PAPER_POLICIES, run_paper_episode
from edge.dwell_estimate import DwellEstimator
from edge.event_gateway import EventGateway
from edge.thermal_model import ThermalParams, VisionCalibration
from sim.urban_map import generate_urban_arrivals

RUNS = Path(__file__).resolve().parents[1] / "runs/paper"
PARAMS = ThermalParams.from_json(RUNS / "thermal_params.json")
VISION = VisionCalibration.from_json(RUNS / "vision_calibration.json")
POLICIES = {p.policy_id: p for p in PAPER_POLICIES}
CONTROL = {"fixed_imgsz": 640, "use_thermal_gov": False, "use_early_exit": False}  # every orbit takes 8 views


def _episode(spec, **kwargs):
    """Details of one episode, plus `beliefs`: at each decision, the forecast for every stop of every flight."""
    busy = {"workload": "osm_tropical_sustained", "seed": 103, "n_reports": 20, "span_s": 240.0, "n_drones": 8}
    beliefs = []

    class Watched(EventFlights):
        def refresh(self, db, now):
            super().refresh(db, now)
            stops = [(s.key, s.dwell_s, s.frames, s.served) for flight in self._open.values() for s in flight]
            beliefs.append((self.seconds(now), stops))

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("app.services.paper_eval.EventFlights", Watched)
        _, details = run_paper_episode(
            spec,
            gateway_mode="event",
            thermal_params=PARAMS,
            vision_cal=VISION,
            return_details=True,
            **(busy | {"t_ambient_c": 31.0} | kwargs),
        )
    return details | {"beliefs": beliefs}


def _until(details, t):
    """All that the dispatcher decided and expected up to `t`."""
    return [d for d in details["decisions"] if d.at_s <= t], [b for b in details["beliefs"] if b[0] <= t]


def _changed_after(change_s):
    """A Pi that is the same until `change_s`: every view whose result comes back later is slower and shows nothing."""

    class ChangedPi(EventGateway):
        _start_s = 0.0

        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            pi = self

            class Params(ThermalParams):
                def service_time_s(self, imgsz, temp_c, num_threads=4):
                    usual = super().service_time_s(imgsz, temp_c, num_threads=num_threads)
                    return 1.7 * usual if pi._start_s + usual > change_s else usual

            class Vision(VisionCalibration):
                def probs(self, imgsz):
                    return (0.0, 0.0, 0.0) if pi.frames[-1].end_s > change_s else super().probs(imgsz)

            self.params, self.vision = Params(**asdict(self.params)), Vision(**asdict(self.vision))

        def _find_free_slot(self, ready_s, duration_s):
            self._start_s = super()._find_free_slot(ready_s, duration_s)
            return self._start_s

    return ChangedPi


# --- No look-ahead ----------------------------------------------------------------------------------------------
def test_telemetry_does_not_reveal_a_view_before_its_result_is_back():
    def gateway_at(now_s, gateway_class=EventGateway):
        gateway = gateway_class(params=PARAMS, vision=VISION, seed=5)
        for i, arrival_s in enumerate([10.0, 10.5, 14.0, 15.0, 30.0]):
            gateway.submit(arrival_s, f"task-{i}")
        while gateway.advance(now_s) is not None:
            pass
        return gateway

    views = gateway_at(math.inf).frames
    assert len(views) >= 15
    for view in views:
        now_s = (view.ready_s + view.end_s) / 2  # this view is at the Pi and its result is not back
        assert gateway_at(now_s).telemetry() == gateway_at(now_s, _changed_after(now_s)).telemetry(), now_s


@pytest.mark.episode
@pytest.mark.parametrize("policy", ["SSI-Auction+EE+GW", "Insertion+EE+GW", "CTA-Dispatch"])
def test_decisions_until_t_do_not_depend_on_what_happens_after_t(policy, monkeypatch):
    base = _episode(POLICIES[policy])
    # Decisions taken while a view is in service: its result is the nearest piece of the future there is.
    moments = [d.at_s for d in base["decisions"] if any(f.ready_s <= d.at_s < f.end_s for f in base["gateway_frames"])]
    t = moments[len(moments) // 2 - 1]
    # The other future: another Pi, and other reports.
    known = [a for a in base["arrivals"] if a[0] <= t]
    others = [(t + 1.0 + 7.0 * i, lat, lon) for i, (_, lat, lon) in enumerate(known[:4])]
    monkeypatch.setattr("app.services.paper_eval.EventGateway", _changed_after(t))
    run = _episode(POLICIES[policy], report_arrivals=known + others)
    assert run["decisions"] != base["decisions"]
    assert _until(run, t) == _until(base, t)


@pytest.mark.episode
@pytest.mark.parametrize(
    ("policy", "n_reports", "span_s", "n_drones"),
    [("SSI-Auction+EE+GW", 10, 120.0, 3), ("Insertion+EE+GW", 14, 120.0, 3), ("CTA-Dispatch", 24, 240.0, 8)],
)
def test_no_decision_shows_whether_another_report_will_come(policy, n_reports, span_s, n_drones):
    """The reports stop after every single one of them in turn."""
    storm = {"workload": "osm_clustered_storm", "seed": 300, "n_drones": n_drones, "t_ambient_c": 25.0}
    reports = generate_urban_arrivals(workload="osm_clustered_storm", seed=300, n_reports=n_reports, span_s=span_s)[:10]
    reports[5] = (reports[5][0], *reports[4][1:])  # the same place again: this one joins an open task
    full = _episode(POLICIES[policy], report_arrivals=reports, **storm)
    for n in range(1, len(reports)):
        cut = _episode(POLICIES[policy], report_arrivals=reports[:n], **storm)
        before_next_s = reports[n][0] - 1e-3
        assert _until(cut, before_next_s) == _until(full, before_next_s), f"after report {n}"


@pytest.mark.episode
def test_no_forecast_knows_what_the_drones_will_see():
    """The same reports and other random detections. Nothing differs until an orbit ends early in one run only."""
    reports = generate_urban_arrivals(workload="osm_clustered_storm", seed=100, n_reports=12, span_s=60.0)
    one, two = (_episode(POLICIES["SSI-Auction+EE+GW"], seed=seed, report_arrivals=reports) for seed in (1, 2))
    ends_s = defaultdict(lambda: ([], []))
    for i, run in enumerate((one, two)):
        for f in run["gateway_frames"]:
            ends_s[f.task_key][i].append(f.end_s)
    before_s = min(min(a[-1], b[-1]) for a, b in ends_s.values() if len(a) != len(b)) - 1e-6
    assert _until(one, before_s) == _until(two, before_s)
    assert len(_until(one, before_s)[0]) >= 6


@pytest.mark.episode
@pytest.mark.parametrize("policy", ["SSI-Auction+EE+GW", "CTA-Dispatch"])
def test_a_report_far_in_the_future_changes_no_earlier_decision(policy):
    """One drone has to swap its battery while a report waits, and only a dispatcher tick sends it out again."""
    reports = generate_urban_arrivals(workload="osm_uniform_burst", seed=100, n_reports=8, span_s=60.0)
    alone = _episode(POLICIES[policy], seed=100, n_drones=1, report_arrivals=reports)["decisions"]
    late = (3000.0, *reports[0][1:])
    followed = _episode(POLICIES[policy], seed=100, n_drones=1, report_arrivals=[*reports, late])["decisions"]
    ticks_after_last_report = [(d.at_s - reports[-1][0]) / 15.0 for d in alone if d.at_s > reports[-1][0]]
    assert any(abs(n - round(n)) < 1e-6 for n in ticks_after_last_report)
    assert len(alone) == 8 and followed[:8] == alone


# --- The forecast itself ----------------------------------------------------------------------------------------
@pytest.mark.parametrize("ambient_c", [25.0, 34.0])
def test_forecast_is_right_when_nothing_is_uncertain(ambient_c):
    """Same parameters, always 8 views and no later launches: from any moment on, the forecast is what happens."""
    params = ThermalParams(**{**asdict(PARAMS), "t_ambient_c": ambient_c})
    rng = random.Random(3)
    arrivals = {f"task-{i}": rng.uniform(5.0, 90.0) for i in range(9)}

    def gateway_at(now_s):
        gateway = EventGateway(params=params, vision=VISION, **CONTROL)
        for key, arrival_s in arrivals.items():
            gateway.submit(arrival_s, key)
        ended = {}
        while (end := gateway.advance(now_s)) is not None:
            ended[end[0]] = end[1]
        return gateway, ended

    _, outcome = gateway_at(math.inf)
    estimator = DwellEstimator(params, VISION, **CONTROL)
    checked = 0
    for now_s in range(0, 160, 7):
        gateway, ended = gateway_at(now_s)
        estimator.update(gateway.telemetry())
        for key in outcome.keys() - ended.keys():
            dwell_s, frames = estimator.expected(key)
            assert frames == outcome[key].frames_used == 8
            assert dwell_s == pytest.approx(outcome[key].total_dwell_s, abs=0.01 if ambient_c == 25.0 else 0.5)
            checked += 1
    assert checked > 60
