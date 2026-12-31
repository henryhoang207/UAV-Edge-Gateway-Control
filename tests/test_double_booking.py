"""The conference dispatcher can put one drone on two flights at once; `block_double_booking` stops that."""

from pathlib import Path

import pytest

import app.services.dispatcher as dispatcher
from app.services.episode_metrics import diverted_flights, double_booked_flights
from app.services.paper_eval import PAPER_POLICIES, run_paper_episode
from edge.thermal_model import ThermalParams, VisionCalibration
from run.double_booking import OTHER_METRICS, SSD, SSI, compare, main, problems

RUNS = Path(__file__).resolve().parents[1] / "runs/paper"
POLICIES = {p.policy_id: p for p in PAPER_POLICIES}


def _flight(drone_id, launched_s, finished_s, alt_m=0.0):
    return {"drone_id": drone_id, "launched_s": launched_s, "finished_s": finished_s, "start": {"alt_m": alt_m}}


def test_flights_of_one_drone_that_overlap_are_counted():
    apart = [_flight("a", 0.0, 50.0), _flight("a", 50.0, 90.0), _flight("b", 10.0, 60.0)]
    assert double_booked_flights(apart) == 0
    # The second and the third start during the first one, the fourth does not. Order in the list does not matter.
    nested = [_flight("a", 70.0, 90.0), _flight("a", 0.0, 100.0), _flight("a", 100.0, 120.0), _flight("a", 10.0, 20.0)]
    assert double_booked_flights(nested) == 2


def test_only_a_drone_called_back_on_its_way_home_counts_as_diverted():
    from_base, straight_on = _flight("a", 0.0, 50.0), _flight("a", 50.0, 90.0, alt_m=60.0)
    on_the_way, still_flying = _flight("a", 95.0, 140.0, alt_m=40.0), _flight("a", 120.0, 160.0, alt_m=60.0)
    assert diverted_flights([from_base, straight_on, _flight("a", 200.0, 250.0), _flight("b", 60.0, 90.0)]) == 0
    assert diverted_flights([still_flying, on_the_way, straight_on, from_base]) == 1
    long_flight, short_flight = _flight("a", 0.0, 100.0), _flight("a", 10.0, 20.0)
    assert diverted_flights([long_flight, short_flight, _flight("a", 50.0, 70.0, alt_m=60.0)]) == 0


@pytest.mark.episode
@pytest.mark.parametrize(("policy", "overlaps"), [(SSD, 2), ("Insertion+EE+GW", 1)])
def test_no_drone_is_on_two_flights_at_once_when_that_is_blocked(policy, overlaps, monkeypatch):
    launched_at, log_launch = [], dispatcher._log_launch
    monkeypatch.setattr(
        dispatcher, "_log_launch", lambda db, at, *a, **k: launched_at.append(at) or log_launch(db, at, *a, **k)
    )

    def episode(**options):
        launched_at.clear()
        ep, details = run_paper_episode(
            POLICIES[policy],
            seed=101,
            n_reports=10,
            thermal_params=ThermalParams.from_json(RUNS / "thermal_params.json"),
            vision_cal=VisionCalibration.from_json(RUNS / "vision_calibration.json"),
            return_details=True,
            **options,
        )
        assert (ep.tasks_served, ep.tasks_left) == (ep.tasks_total, 0)
        return double_booked_flights(details["mission_routes"]), launched_at == sorted(launched_at)

    assert episode() == (overlaps, False)  # as published: some launches lie before the launch made just before them
    assert episode(block_double_booking=True) == (0, True)
    assert episode(block_double_booking=True, tail_step_s=15.0) == (0, True)


def test_event_mode_refuses_the_option():
    with pytest.raises(ValueError, match="conference mode"):
        run_paper_episode(POLICIES[SSD], n_reports=1, gateway_mode="event", block_double_booking=True)


def _rows(gaps):
    """30 seeds per workload: SSI's wait, and SSD's, which differs by the workload's gap plus noise around zero."""
    rows = []
    for workload, gap_s in gaps.items():
        for seed in range(100, 130):
            ssi_s = 200.0 + 3.0 * (seed % 7)
            for policy, wait_s in ((SSD, ssi_s + gap_s + 0.1 * (seed - 114.5)), (SSI, ssi_s)):
                row = {"workload": workload, "policy": policy, "seed": seed, "mean_wait_s": wait_s, "flights": 20}
                row |= {"double_booked": 5, "diverted": 4} if policy == SSD else {"double_booked": 0, "diverted": 0}
                rows.append(row | dict.fromkeys(OTHER_METRICS, 1.0))
    return rows


def test_comparison_gives_the_paired_gap_and_says_when_it_holds():
    gaps = {"light": -20.0, "osm_uniform_burst": 0.0, "osm_clustered_storm": 20.0, "osm_tropical_sustained": -0.6}
    table = {r["workload"]: r for r in compare("blocked", _rows(gaps))}
    assert [table[w]["verdict"] for w in gaps] == ["SSD better", "no difference", "SSD worse", "SSD better"]
    assert [table[w]["ssd_minus_ssi_s"] for w in gaps] == pytest.approx(list(gaps.values()), abs=0.01)
    assert [table[w]["seeds_ssd_better"] for w in gaps] == [30, 15, 0, 21]
    light = table["light"]
    assert (light["ssd_double_booked_pct"], light["ssi_double_booked_pct"]) == (25.0, 0.0)
    assert (light["ssd_diverted_pct"], light["ssi_diverted_pct"]) == (20.0, 0.0)
    # Holm: the third smallest of four p values is doubled, the largest stays.
    weak = table["osm_tropical_sustained"]
    assert weak["holm_p"] == pytest.approx(2 * weak["wilcoxon_p"], abs=2e-6)
    assert table["osm_uniform_burst"]["holm_p"] == table["osm_uniform_burst"]["wilcoxon_p"]


def test_runs_that_do_not_match_the_paper_or_still_overlap_are_not_used(tmp_path):
    row = {"workload": "light", "policy": SSD, "seed": 100, "mean_wait_s": 150.0, "double_booked": 0}
    row |= {"tasks_total": 10, "tasks_served": 10}
    saved = {("light", SSD, 100): {"workload": "light", "seed": "100", "mean_wait_s": "150.0"}}
    assert problems("published", [row], saved) == problems("blocked", [row], saved) == []
    assert "mean_wait_s saved 150.0 now 150.01" in problems("published", [row | {"mean_wait_s": 150.01}], saved)[0]
    assert "2 flights still overlap" in problems("blocked", [row | {"double_booked": 2}], saved)[0]
    assert "1 tasks not served" in problems("blocked", [row | {"tasks_served": 9}], saved)[0]
    with pytest.raises(ValueError, match="published setting first"):
        main(["blocked", "--seeds", "0", "--out-dir", str(tmp_path)])
