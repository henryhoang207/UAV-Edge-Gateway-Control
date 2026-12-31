"""The corrected Tables 7 and 8 (`run.fleet_tables`): same statistics as the paper, and no fault goes unnoticed."""

import csv
from collections import Counter
from dataclasses import replace
from pathlib import Path

import pytest

from app.services.paper_eval import PAPER_POLICIES, run_paper_episode
from config import ENERGY
from edge.thermal_model import ThermalParams, VisionCalibration
from run.double_booking import SSD, SSI, problems
from run.fleet_tables import INSERTION, ZERO, bootstrap, jobs, run_job, summary_of, tables, verdict, why_invalid

RUNS = Path(__file__).resolve().parents[1] / "runs/paper"
STORM, TROPICAL = "osm_clustered_storm", "osm_tropical_sustained"


def _read(name):
    with (RUNS / name).open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


@pytest.fixture(scope="module")
def published():
    return _read("main_results.csv")


def test_the_published_episodes_give_the_published_summary(published):
    ours = {key: {k: "" if v is None else str(v) for k, v in row.items()} for key, row in summary_of(published).items()}
    assert ours == {(r["workload"], r["policy"]): r for r in _read("summary_table.csv")}


def test_the_bootstrap_gives_the_intervals_quoted_in_the_paper(published):
    got = {key: tuple(round(v, 2) for v in values[:3]) for key, values in bootstrap(published).items()}
    assert got[STORM, ZERO, SSD] == (2.9, -0.51, 7.66)
    assert got["osm_uniform_burst", SSI, ZERO] == (60.79, 50.42, 71.9)
    assert got[TROPICAL, INSERTION, ZERO] == (131.64, 120.56, 142.65)  # the last one the paper's script draws
    assert len(got) == 24 and round(bootstrap(published)[TROPICAL, SSI, SSD][3], 1) == 43.7


def _with_waits(rows, change):
    return [row | {"mean_wait_s": str(float(row["mean_wait_s"]) + change(row))} for row in rows]


def test_tables_show_both_versions_and_say_what_no_longer_holds(published):
    old = summary_of(published)
    same = tables(old, old, {}, published, published)
    assert "| SSI+ET+GW | 224.0 ± 8.8 [1.17] | 224.0 ± 8.8 [1.17] | - | <1e-6 | <1e-6 | holds (higher) |" in same
    waits = "| Without queue trigger | 162.5 ± 12.7 -> 162.5 ± 12.7 | - |"
    assert f"{waits} 78.0 -> 78.0 | 0.08 -> 0.08 | 0.0002 -> 0.0002 | holds (higher) |" in same
    assert "->" in same and "**" not in same

    # SSD 120 s slower on the tropical load: SSI becomes the faster one there, and only there.
    slower = _with_waits(published, lambda r: 120.0 if (r["workload"], r["policy"]) == (TROPICAL, SSD) else 0.0)
    changed = [line for line in tables(old, summary_of(slower), {}, published, slower).splitlines() if "**" in line]
    assert all(TROPICAL in line or line.startswith("| W") or line.startswith("| Zero") for line in changed)
    assert any("SSI+ET+GW" in line and "**higher -> lower**" in line for line in changed)
    assert any("Zero bid weights" in line and "**no difference -> lower**" in line for line in changed)
    assert any(f"| {SSI} | {SSD} |" in line and "**higher -> lower**" in line for line in changed)
    assert not any(f"| {SSI} | {ZERO} |" in line for line in changed)


def test_a_conclusion_holds_only_if_it_stays_the_same():
    assert verdict("higher", "higher") == "holds (higher)"
    assert verdict("higher", "no difference") == "**higher -> no difference**"


def test_the_campaign_is_the_papers(published):
    paper = Counter((r["workload"], r["policy"], int(r["seed"])) for r in published)
    assert Counter(job[1:] for job in jobs("published")) == Counter(job[1:] for job in jobs("event_mode")) == paper
    assert len(paper) == 1800
    left_out = {policy for _, policy, _ in paper} - {job[2] for job in jobs("blocked")}
    assert left_out == {"Insertion-640", "Insertion-640+EE", "Insertion+EE+GW", "Insertion-320"}


@pytest.mark.episode
def test_stops_served_twice_are_found_in_the_conference_gateway_and_absent_in_event_mode():
    conference, event = (run_job((setting, STORM, INSERTION, 104)) for setting in ("published", "event_mode"))
    assert (conference["tasks_total"], conference["views_repeated"]) == (17, 56)
    assert event["views_repeated"] == event["double_booked"] == event["tasks_left"] == 0
    assert why_invalid("event_mode", [event], {}) == []
    assert "56 views served twice" in why_invalid("event_mode", [event | {"views_repeated": 56}], {})[0]
    assert "flights still overlap" in why_invalid("event_mode", [event | {"double_booked": 1}], {})[0]


def _served(policy, **kwargs):
    kwargs |= {"thermal_params": ThermalParams.from_json(RUNS / "thermal_params.json")}
    kwargs |= {"vision_cal": VisionCalibration.from_json(RUNS / "vision_calibration.json")}
    episode = run_paper_episode({p.policy_id: p for p in PAPER_POLICIES}[policy], **kwargs)
    return episode.tasks_total, episode.tasks_served, episode.tasks_left


def test_an_episode_waits_for_tasks_that_are_on_hold_until_a_battery_is_charged():
    burst = {"workload": "osm_uniform_burst", "seed": 107, "n_reports": 8, "n_drones": 1}
    assert _served("Insertion-640", gateway_mode="event", **burst) == (8, 8, 0)
    # A full battery below the 30 % launch minimum: every task stays on hold for good, and must count as left.
    flat = replace(ENERGY, power_model="multirotor", full_battery_pct=29.0, reserve_pct=0.0)
    assert _served("SSI-Auction", n_reports=3, energy_cfg=flat) == (3, 0, 3)


@pytest.mark.episode
def test_the_published_episode_with_tasks_on_hold_comes_out_again(published):
    job = ("published", TROPICAL, "Insertion-640", 104)
    saved = {job[1:]: next(r for r in published if (r["workload"], r["policy"], int(r["seed"])) == job[1:])}
    assert problems("published", [run_job(job)], saved) == []
