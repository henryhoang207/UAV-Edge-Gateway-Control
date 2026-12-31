"""Section 5.5 and Fig. 4 without the simulator faults: first the paper's episodes and numbers, then the verdicts."""

import json

import pytest

from run.double_booking import SSD, SSI
from run.fleet_tables import INSERTION
from run.reference_check import ROOT
from run.secondary_checks import TRACES, ZERO_WEIGHTS, jobs, judge, run_job, saved_rows, table, why_invalid


@pytest.fixture(scope="module")
def published():
    return saved_rows()


def _changed(rows, check, field, change, **only):
    """The rows with `field` changed in one check, for the variants and policies in `only`."""
    out = []
    for row in rows:
        hit = row["check"] == check and all(row[k] == v for k, v in only.items())
        out.append(row | {field: str(float(row[field]) + change)} if hit else row)
    return out


def test_the_saved_sweeps_give_the_numbers_quoted_in_the_paper(published):
    p = judge(published)
    assert [round(r, 3) for r in p["recalls"]] == [0.984, 0.961]
    assert [round(v, 1) for v in p["zero"][:2]] == [179.7, 180.4]
    assert 1.4 < abs(p["largest_shift"][1]) <= 1.5
    assert [round(p["scale_out"][x], 1) for x in (SSD, SSI, INSERTION)] == [153.6, 163.6, 202.8]
    assert round(p["rtt_s"], 1) == 0.1 and p["served"] == (1575, 1575)
    assert all(p["holds"].values())
    assert "does not hold" not in table(p, p)


def test_the_episodes_are_the_ones_behind_those_numbers(published):
    saved = {(r["check"], r["variant"], r["policy"], int(r["seed"])) for r in published}
    assert len(saved) == len(published) == 260
    for setting in ("published", "corrected"):
        assert {job[1:] for job in jobs(setting) if job[1] != "trace"} == saved
        assert [job[3] for job in jobs(setting) if job[1] == "trace"] == list(TRACES)


@pytest.mark.parametrize(
    ("statement", "change"),
    [
        ("recall", {"check": "recall", "field": "recall", "change": -0.011, "variant": "0.851"}),
        ("weights", {"check": "weights", "field": "mean_wait_s", "change": -4.0, "variant": ZERO_WEIGHTS}),
        ("weights", {"check": "weights", "field": "mean_wait_s", "change": 2.0, "variant": "w_T=4.0"}),
        ("scale_out", {"check": "scale_out", "field": "mean_wait_s", "change": 5.0, "policy": SSD}),
        ("rtt", {"check": "rtt", "field": "mean_wait_s", "change": 1.0, "variant": "100.0"}),
        ("faults", {"check": "faults", "field": "tasks_served", "change": -1, "variant": "s7_recall", "policy": SSD}),
    ],
)
def test_a_statement_falls_when_its_number_moves(published, statement, change):
    rows = _changed(published, change.pop("check"), change.pop("field"), change.pop("change"), **change)
    rows = [r | {"tasks_served": int(float(r["tasks_served"]))} for r in rows]
    before = judge(published)
    after = judge(rows, before)
    assert [name for name, holds in after["holds"].items() if not holds] == [statement]
    assert table(before, after).count("**does not hold**") == 1


def test_runs_that_differ_from_the_paper_or_keep_a_fault_are_not_used(published):
    clean = {"check": "rtt", "variant": "20.0", "policy": SSD, "seed": 100, "tasks_total": 18, "tasks_served": 18}
    clean |= {"double_booked": 0, "views_repeated": 0}
    faulty = [{"double_booked": 1}, {"views_repeated": 3}, {"tasks_served": 17}]
    assert why_invalid("corrected", [clean], {}) == []
    assert [len(why_invalid("corrected", [clean | f], {})) for f in faulty] == [1, 1, 1]
    # In the fault runs Insertion's repeated stops remain, and the share of served tasks is the result.
    fault_run = clean | {"check": "faults", "variant": "s7_recall"}
    assert [len(why_invalid("corrected", [fault_run | f], {})) for f in faulty] == [1, 0, 0]

    row = next(r for r in published if r["check"] == "rtt")
    assert why_invalid("published", [row], {}) == []
    assert len(why_invalid("published", [row | {"mean_wait_s": float(row["mean_wait_s"]) + 0.01}], {})) == 1
    snapshot = json.loads((ROOT / "runs/paper/trace_snapshot.json").read_text(encoding="utf-8"))
    trace = snapshot[f"osm_tropical_sustained__{SSD}"]["gateway_trace"]
    assert why_invalid("published", [], {SSD: trace}) == []
    assert why_invalid("published", [], {SSD: trace[:-1]}) == [f"published trace of {SSD} differs"]


@pytest.mark.episode
def test_each_kind_of_storm_run_matches_the_paper_and_loses_the_fault():
    kinds = [("recall", "0.851", SSD), ("rtt", "100.0", SSD), ("faults", "s10_offline", SSD)]
    kinds.append(("faults", "s8_edge_fail", "Insertion-640"))
    before = [run_job(("published", *kind, 100))[0] for kind in kinds]
    assert why_invalid("published", before, {}) == []
    assert all(row["double_booked"] > 0 for row in before)
    after = [run_job(("corrected", *kind, 100))[0] for kind in kinds]
    assert why_invalid("corrected", after, {}) == []
