"""Section 5.3's simulated confirmation rules: the paper's means first, then whether its sentence still holds."""

import pytest

import app.services.paper_eval as paper_eval
from run.confirmation_rules import RULES, SAVED, TROPICAL, judge, means, run_job, saved_means, why_invalid
from run.double_booking import SEEDS, SSD, read_csv
from run.reference_check import ROOT


def _rows(**shift):
    """30 seeds per rule around the published means; `shift` moves one field of one rule, as in any_3__recall=-0.02."""
    rows = []
    for rule, saved in saved_means().items():
        for i, seed in enumerate(SEEDS):
            row = {k: v + shift.get(f"{rule}__{k}", 0.0) for k, v in saved.items()}
            row["mean_wait_s"] += 0.02 * (i - 14.5)
            row |= {"rule": rule, "seed": seed, "double_booked": 0, "views_repeated": 0, "tasks_served": 47}
            rows.append(row | {"tasks_total": 47})
    return rows


def test_the_default_rule_gives_the_means_the_paper_saved():
    main = read_csv(ROOT / "runs/paper/main_results.csv")
    rows = [r | {"rule": "any_2"} for r in main if (r["workload"], r["policy"]) == (TROPICAL, SSD)]
    assert len(rows) == 30 and means(rows, "any_2") == saved_means()["any_2"]


def test_the_numbers_quoted_in_the_paper_are_the_saved_ones():
    saved = saved_means()
    assert [round(saved["strong_2"]["recall"], 3), round(saved["any_3"]["recall"], 3)] == [0.779, 0.965]
    assert round(saved["any_3"]["confirmation_f1"], 3) == 0.915
    assert round(saved["any_3"]["mean_wait_s"] - saved["any_2"]["mean_wait_s"], 1) == 6.4


@pytest.mark.parametrize(
    ("shift", "holds"),
    [
        ({}, True),
        ({"any_3__mean_wait_s": 40.0}, True),  # a larger price is still a price
        ({"strong_2__recall": 0.02}, False),
        ({"any_3__recall": -0.02}, False),
        ({"any_3__confirmation_f1": -0.02}, False),
        ({"any_3__mean_wait_s": -6.43}, False),
    ],
)
def test_the_sentence_holds_only_with_the_same_quality_and_a_price_in_waiting_time(shift, holds):
    assert judge(_rows(**shift))["holds"] is holds


def test_runs_that_differ_from_the_paper_or_keep_a_fault_are_not_used():
    assert why_invalid("published", _rows()) == [] and why_invalid("corrected", _rows()) == []
    assert len(why_invalid("published", _rows(any_3__recall=0.0002))) == 1
    for fault in ({"double_booked": 1}, {"views_repeated": 2}, {"tasks_served": 46}):
        rows = _rows()
        rows[5] |= fault
        assert len(why_invalid("corrected", rows)) == 1


def test_each_rule_reaches_the_simulator(monkeypatch):
    seen = []

    def episode(spec, **kwargs):
        hits = kwargs["thermal_cfg"].early_exit_min_hits
        seen.append((kwargs["vision_cal"].confirm_rule, hits, kwargs["gateway_mode"]))
        raise InterruptedError

    monkeypatch.setattr(paper_eval, "run_paper_episode", episode)
    for setting in ("published", "corrected"):
        for rule in RULES:
            with pytest.raises(InterruptedError):
                run_job((setting, rule, 100))
    expected = [("any_2", 2), ("strong_2", 2), ("any_3", 3)]
    assert seen == [(*r, "conference") for r in expected] + [(*r, "event") for r in expected]
    assert set(SAVED) == {"precision", "recall", "fpr", "confirmation_f1", "mean_wait_s"}
