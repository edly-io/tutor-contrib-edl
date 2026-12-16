"""Tests for the pure rules of the learner score report."""

from datetime import datetime, timedelta, timezone

import pytest

from edl_plugin.auto_assessment_scores import report
from edl_plugin.learner_scores import summary


@pytest.mark.parametrize("flags, expected", [
    ([True, True], "passed"),
    ([True, False], "not_yet_passed"),
    ([False, None], "not_yet_passed"),
    ([True, None], None),
    ([None, None], None),
    ([], None),
])
def test_assessment_result(flags, expected):
    assert summary.assessment_result(flags) == expected


@pytest.mark.parametrize("given, demonstrated", [(75, True), (74, False), (74.99, False), (74.995, True)])
def test_threshold_boundary_uses_the_report_rule(given, demonstrated):
    cell = report.make_cell(given, 100, 75)

    assert (cell["status"] == report.STATUS_DEMONSTRATED) is demonstrated
    assert summary.assessment_result([cell["status"] == report.STATUS_DEMONSTRATED]) == (
        "passed" if demonstrated else "not_yet_passed"
    )


def test_iso_writes_utc_with_z():
    assert summary.iso(None) is None
    assert summary.iso(datetime(2026, 10, 13, 9, 12, 44, 999)) == "2026-10-13T09:12:44Z"
    plus_five = timezone(timedelta(hours=5))
    assert summary.iso(datetime(2026, 10, 13, 14, 12, 44, tzinfo=plus_five)) == "2026-10-13T09:12:44Z"


def _entry(criteria, state="scored", subsection="s1", **extra):
    entry = {
        "id": "b-" + subsection, "title": "ASSESSMENT: Listen", "url": "https://lms/jump",
        "sub_competency": {"id": subsection, "title": "Listen"},
        "state": state, "submitted_at": None, "scored_at": datetime(2026, 10, 13, 9, 0, tzinfo=timezone.utc),
        "criteria": criteria,
    }
    entry.update(extra)
    return entry


def _crit(demonstrated, percent=None, title="C"):
    return {"title": title, "description": "", "percent": percent, "demonstrated": demonstrated}


def test_build_assessment_counts_and_result():
    item = summary.build_assessment(_entry([_crit(True, 80), _crit(False, 60), _crit(None)]))

    assert item["state"] == "scored"
    assert item["criteria_total"] == 3
    assert item["demonstrated"] == 1
    assert item["result"] == "not_yet_passed"
    assert item["scored_at"] == "2026-10-13T09:00:00Z"
    assert item["criteria"][0] == {"title": "C", "description": "", "percent": 80, "demonstrated": True}


def test_build_assessment_with_unknown_criteria():
    item = summary.build_assessment(_entry(None, state="not_attempted", scored_at=None))

    assert item["criteria"] == []
    assert item["criteria_total"] is None
    assert item["demonstrated"] == 0
    assert item["result"] is None


def test_build_assessment_cancelled_has_no_scores_or_result():
    item = summary.build_assessment(_entry([_crit(None), _crit(None)], state="cancelled", scored_at=None))

    assert item["state"] == summary.STATE_CANCELLED == "cancelled"
    assert item["result"] is None
    assert item["demonstrated"] == 0
    assert item["scored_at"] is None
    assert item["criteria_total"] == 2
    assert [(c["title"], c["percent"], c["demonstrated"]) for c in item["criteria"]] == [("C", None, None)] * 2


def test_build_overview_does_not_count_cancelled_as_scored():
    overview = summary.build_overview([
        summary.build_assessment(_entry([_crit(True)], subsection="s1")),
        summary.build_assessment(_entry([_crit(None), _crit(None)], subsection="s2", state="cancelled")),
    ])

    assert (overview["criteria_total"], overview["criteria_scored"]) == (3, 1)
    assert (overview["demonstrated"], overview["not_yet"], overview["not_scored"]) == (1, 0, 2)


def test_build_assessment_hidden_removes_every_score():
    item = summary.build_assessment(_entry([_crit(True, 90), _crit(False, 10)]), hidden=True)

    assert item["state"] == "hidden"
    assert item["result"] is None
    assert item["demonstrated"] is None
    assert item["scored_at"] is None
    assert [(c["percent"], c["demonstrated"]) for c in item["criteria"]] == [(None, None), (None, None)]


@pytest.mark.parametrize("state, expected", [
    ("scored", "hidden"),
    ("waiting", "hidden"),
    ("not_attempted", "not_attempted"),
    ("cancelled", "cancelled"),
])
def test_build_assessment_hidden_only_replaces_scored_and_waiting(state, expected):
    item = summary.build_assessment(_entry([_crit(None)], state=state), hidden=True)

    assert item["state"] == expected


def test_build_overview_counts():
    assessments = [
        summary.build_assessment(_entry([_crit(True), _crit(False), _crit(None)], subsection="s1")),
        summary.build_assessment(_entry([_crit(True)], subsection="s1", id="b2")),
        summary.build_assessment(_entry([_crit(None)] * 5, subsection="s2", state="waiting")),
        summary.build_assessment(_entry(None, subsection="s3", state="not_attempted")),
    ]

    assert summary.build_overview(assessments) == {
        "sub_competency_count": 3,
        "criteria_per_sub_competency": {"min": 4, "max": 5},
        "criteria_total": 9,
        "criteria_scored": 3,
        "demonstrated": 2,
        "not_yet": 1,
        "not_scored": 6,
    }


def test_build_overview_does_not_count_a_missing_subsection():
    assessments = [
        summary.build_assessment(_entry([_crit(True)], subsection="s1")),
        summary.build_assessment(_entry([_crit(False)], id="b-orphan", sub_competency=None)),
    ]

    assert summary.build_overview(assessments)["sub_competency_count"] == 1


def test_build_overview_with_no_known_criteria():
    overview = summary.build_overview([summary.build_assessment(_entry(None, state="not_attempted"))])

    assert overview["criteria_per_sub_competency"] is None
    assert overview["criteria_total"] == 0


def test_build_group_leaves_out_empty_groups():
    assert summary.build_group("auto", []) is None
    group = summary.build_group("manual", [summary.build_assessment(_entry([_crit(True)]))])
    assert group["kind"] == "manual"
    assert group["overview"]["demonstrated"] == 1
