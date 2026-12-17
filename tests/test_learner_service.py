"""
Tests for the learner score report data layer (``edl_plugin.learner_scores.service``).

The auto path runs the real ``get_columns``, ``get_cells`` and ``get_pending_blocks``
on the fake LTI models of ``test_data``. The ORA path uses a fake
``ora_criterion_scores.learner`` module.
"""

import sys
import uuid
from datetime import datetime, timedelta, timezone
from types import ModuleType, SimpleNamespace

import pytest

from edl_plugin.learner_scores import service

from .test_data import _install, _item, _Rows, _score

COURSE_KEY = "course-v1:EDL+CAA+2026"
LEARNER = SimpleNamespace(id=1)
EXT = uuid.uuid4()
OTHER_EXT = uuid.uuid4()


def _blk(category, location, name="", children=(), **fields):
    return SimpleNamespace(
        category=category, location=location, display_name=name, get_children=lambda: list(children), **fields,
    )


def _lti(location, name, has_score=True, lti_version="lti_1p3", **fields):
    return _blk("lti_consumer", location, name, has_score=has_score, lti_version=lti_version, **fields)


def _ora(location, name, **fields):
    return _blk("openassessment", location, name, **fields)


def _course(*sequentials):
    return _blk(
        "course", "course-root", "C-Auto Assessment", id=COURSE_KEY,
        children=[_blk("chapter", "ch", children=list(sequentials))],
    )


def _seq(location, name, *children):
    return _blk("sequential", location, name, children=[_blk("vertical", location + "-v", children=list(children))])


@pytest.fixture(autouse=True)
def _common(monkeypatch, settings):
    settings.EDL_AUTO_ASSESSMENT_THRESHOLD = 75
    settings.EDL_AUTO_ASSESSMENT_EXCLUDED_LABELS = ["grade"]
    settings.LMS_ROOT_URL = "https://lms.example.org"
    monkeypatch.setattr(
        service, "reverse",
        lambda name, kwargs: "/courses/{course_id}/jump_to/{location}".format(**kwargs),
    )


def _visible(monkeypatch, *block_ids):
    monkeypatch.setattr(service, "visible_block_ids", lambda student, course_key: set(block_ids))


def _install_auto(monkeypatch, course, configs, line_items, scores):
    _install(
        monkeypatch, blocks=course, line_items=line_items, scores=scores,
        external_ids=[SimpleNamespace(user_id=1, external_user_id=EXT),
                      SimpleNamespace(user_id=2, external_user_id=OTHER_EXT)],
    )
    rows = _Rows(SimpleNamespace(id=cid, location=loc) for cid, loc in configs)
    monkeypatch.setattr(sys.modules["lti_consumer.models"].LtiConfiguration.objects, "filter", lambda **kw: rows)


def _no_ora(monkeypatch):
    monkeypatch.setattr(service, "_ora_learner", lambda: None)


def _group(payload, kind):
    return next(group for group in payload["groups"] if group["kind"] == kind)


# --- outline walk and visibility ------------------------------------------------

def test_assessment_blocks_keep_outline_order_and_subsection():
    first = _lti("a1", "A1")
    second = _ora("m1", "M1")
    course = _course(_seq("s1", "Listen", first), _seq("s2", "Focus", second))

    pairs = service.assessment_blocks(course)

    assert [(block.location, sub.location) for block, sub in pairs] == [("a1", "s1"), ("m1", "s2")]


def test_visible_block_ids_uses_course_blocks_for_the_student(monkeypatch):
    calls = {}

    def get_course_blocks(user, root):
        calls["args"] = (user, root)
        return ["a1", "s1"]

    monkeypatch.setattr(sys.modules["lms.djangoapps.course_blocks.api"], "get_course_blocks", get_course_blocks)
    monkeypatch.setattr(
        sys.modules["xmodule.modulestore.django"], "modulestore",
        lambda: SimpleNamespace(make_course_usage_key=lambda key: "root:" + key),
    )

    assert service.visible_block_ids(LEARNER, COURSE_KEY) == {"a1", "s1"}
    assert calls["args"] == (LEARNER, "root:" + COURSE_KEY)


def test_key_str_drops_branch_and_version():
    class Key:
        def __init__(self, text):
            self.text = text

        def for_branch(self, branch):
            return Key(self.text.split("+branch")[0])

        def version_agnostic(self):
            return self

        def __str__(self):
            return self.text

    assert service.key_str(Key("block-v1:A+B+C+branch@published+type@x+block@y")) == "block-v1:A+B+C"
    assert service.key_str("plain") == "plain"


def test_blocks_missing_from_course_blocks_are_not_returned(monkeypatch):
    shown, hidden = _lti("a1", "Shown"), _lti("a2", "Staff only")
    course = _course(_seq("s1", "Listen", shown, hidden))
    _install_auto(monkeypatch, course, [(1, "a1"), (2, "a2")],
                  [_item(10, 1, "C1"), _item(20, 2, "C2")], [_score(20, EXT, 90, 100)])
    _visible(monkeypatch, "a1")
    _no_ora(monkeypatch)

    payload = service.build_payload(course, LEARNER, is_staff_view=False)

    assert [a["id"] for a in _group(payload, "auto")["assessments"]] == ["a1"]


# --- auto assessments ---------------------------------------------------------------

def test_auto_states_scores_and_threshold(monkeypatch):
    scored = _lti("a1", "ASSESSMENT: Focus on Solutions")
    partly = _lti("a2", "Partly")
    pending = _lti("a3", "Pending")
    untouched = _lti("a4", "Untouched")
    course = _course(_seq("s1", "Focus", scored, partly), _seq("s2", "Listen", pending, untouched))
    _install_auto(
        monkeypatch, course, [(1, "a1"), (2, "a2"), (3, "a3"), (4, "a4")],
        [
            _item(10, 1, "Define"), _item(11, 1, "Grade"), _item(12, 1, "Pick"), _item(13, 1, "Define"),
            _item(20, 2, "X"), _item(21, 2, "Y"),
            _item(30, 3, "P"),
            _item(40, 4, "U"),
        ],
        [
            _score(10, EXT, 60, 100, minutes=1),
            _score(13, EXT, 75, 100, minutes=9),   # same label, later post wins
            _score(11, EXT, 10, 100, minutes=20),  # "grade" is excluded
            _score(12, EXT, 100, 100, minutes=2),
            _score(20, EXT, 74, 100),
            _score(30, EXT, None, None, progress="Pending"),
            _score(40, OTHER_EXT, 100, 100),       # another learner's score
        ],
    )
    _visible(monkeypatch, "a1", "a2", "a3", "a4")
    _no_ora(monkeypatch)

    group = _group(service.build_payload(course, LEARNER, is_staff_view=False), "auto")
    items = {item["id"]: item for item in group["assessments"]}

    assert items["a1"]["state"] == "scored"
    assert items["a1"]["result"] == "passed"
    assert items["a1"]["criteria_total"] == 2
    assert items["a1"]["demonstrated"] == 2
    assert [(c["title"], c["percent"], c["demonstrated"]) for c in items["a1"]["criteria"]] == [
        ("Define", 75, True), ("Pick", 100, True),
    ]
    assert items["a1"]["scored_at"] == "2026-01-01T00:09:00Z"
    assert items["a1"]["sub_competency"] == {"id": "s1", "title": "Focus"}
    assert items["a1"]["url"] == "https://lms.example.org/courses/{}/jump_to/a1".format(COURSE_KEY)

    assert items["a2"]["state"] == "scored"
    assert items["a2"]["result"] == "not_yet_passed"
    assert [c["demonstrated"] for c in items["a2"]["criteria"]] == [False, None]

    assert items["a3"]["state"] == "waiting"
    assert items["a3"]["result"] is None
    assert items["a3"]["scored_at"] is None

    assert items["a4"]["state"] == "not_attempted"
    assert items["a4"]["criteria_total"] == 1
    assert items["a4"]["criteria"][0]["demonstrated"] is None

    assert group["overview"] == {
        "sub_competency_count": 2,
        "criteria_per_sub_competency": {"min": 2, "max": 4},
        "criteria_total": 6,
        "criteria_scored": 3,
        "demonstrated": 2,
        "not_yet": 1,
        "not_scored": 3,
    }


def test_auto_block_without_criteria_yet(monkeypatch):
    unlaunched = _lti("a1", "New run")
    ungraded = _lti("a2", "Ungraded", has_score=False)
    legacy = _lti("a3", "LTI 1.1", lti_version="lti_1p1")
    course = _course(_seq("s1", "Listen", unlaunched, ungraded, legacy))
    _install_auto(monkeypatch, course, [], [], [])
    _visible(monkeypatch, "a1", "a2", "a3")
    _no_ora(monkeypatch)

    group = _group(service.build_payload(course, LEARNER, is_staff_view=False), "auto")

    assert [a["id"] for a in group["assessments"]] == ["a1"]
    item = group["assessments"][0]
    assert item["state"] == "not_attempted"
    assert item["criteria"] == []
    assert item["criteria_total"] is None
    assert group["overview"]["criteria_per_sub_competency"] is None


def test_get_pending_blocks_reads_only_this_learner(monkeypatch):
    from edl_plugin.auto_assessment_scores import data  # pylint: disable=import-outside-toplevel

    _install(
        monkeypatch,
        external_ids=[SimpleNamespace(user_id=1, external_user_id=EXT),
                      SimpleNamespace(user_id=2, external_user_id=OTHER_EXT)],
        scores=[_score(10, str(EXT).replace("-", ""), None, None, progress="Pending"),
                _score(20, OTHER_EXT, None, None, progress="Pending")],
    )
    columns = [{"block_id": "a1", "line_item_ids": [10]}, {"block_id": "a2", "line_item_ids": [20]}]

    assert data.get_pending_blocks(columns, LEARNER) == {"a1"}
    assert data.get_pending_blocks([], LEARNER) == set()
    assert data.get_pending_blocks(columns, SimpleNamespace(id=3)) == set()


def test_get_columns_uses_the_passed_course(monkeypatch):
    from edl_plugin.auto_assessment_scores import data  # pylint: disable=import-outside-toplevel

    course = _course(_seq("s1", "Listen", _lti("a1", "A1")))
    _install_auto(monkeypatch, None, [(1, "a1")], [_item(10, 1, "C1")], [])

    assert [c["block_id"] for c in data.get_columns(COURSE_KEY, course=course)] == ["a1"]
    assert data.get_columns(COURSE_KEY) == []  # the modulestore fake has no course


# --- manual assessments -----------------------------------------------------------------

def _fake_ora(monkeypatch, results):
    calls = {}

    def get_learner_assessments(course, user, allowed, threshold):
        calls["args"] = (user, set(allowed), threshold)
        return [r for r in results if r["block_id"] in allowed]

    module = ModuleType("ora_criterion_scores.learner")
    module.get_learner_assessments = get_learner_assessments
    monkeypatch.setattr(service, "_ora_learner", lambda: module)
    return calls


def test_manual_group_from_the_ora_plugin(monkeypatch):
    waiting, done = _ora("m1", "ASSESS: Listen Actively"), _ora("m2", "ASSESS: Focus")
    course = _course(_seq("s1", "Listen", waiting), _seq("s2", "Focus", done))
    _visible(monkeypatch, "m1", "m2")
    submitted = datetime(2026, 10, 20, 11, 2, 10, tzinfo=timezone.utc)
    calls = _fake_ora(monkeypatch, [
        {"block_id": "m1", "state": "waiting", "submitted_at": submitted, "scored_at": None,
         "criteria": [{"title": "Paraphrasing", "description": "Paraphrases concerns", "demonstrated": None}]},
        {"block_id": "m2", "state": "scored", "submitted_at": submitted, "scored_at": submitted + timedelta(days=1),
         "criteria": [{"title": "A", "description": "", "demonstrated": True},
                      {"title": "B", "description": "", "demonstrated": True}]},
    ])

    payload = service.build_payload(course, LEARNER, is_staff_view=False)

    assert [g["kind"] for g in payload["groups"]] == ["manual"]
    items = _group(payload, "manual")["assessments"]
    assert calls["args"] == (LEARNER, {"m1", "m2"}, 75)
    assert items[0]["state"] == "waiting"
    assert items[0]["submitted_at"] == "2026-10-20T11:02:10Z"
    assert items[0]["criteria"] == [
        {"title": "Paraphrasing", "description": "Paraphrases concerns", "percent": None, "demonstrated": None},
    ]
    assert items[1]["result"] == "passed"
    assert items[1]["scored_at"] == "2026-10-21T11:02:10Z"
    assert all(c["percent"] is None for c in items[1]["criteria"])
    overview = _group(payload, "manual")["overview"]
    assert (overview["criteria_scored"], overview["demonstrated"], overview["not_scored"]) == (2, 2, 1)


def test_cancelled_manual_submission_has_no_scores_or_result(monkeypatch):
    cancelled, done = _ora("m1", "ASSESS: Listen Actively"), _ora("m2", "ASSESS: Focus")
    course = _course(_seq("s1", "Listen", cancelled, done))
    _visible(monkeypatch, "m1", "m2")
    submitted = datetime(2026, 10, 20, 11, 2, 10, tzinfo=timezone.utc)
    _fake_ora(monkeypatch, [
        {"block_id": "m1", "state": "cancelled", "submitted_at": submitted, "scored_at": None,
         "cancelled_at": submitted + timedelta(days=2),
         "criteria": [{"title": "Paraphrasing", "description": "Paraphrases concerns", "demonstrated": None},
                      {"title": "Summarizing", "description": "", "demonstrated": None}]},
        {"block_id": "m2", "state": "scored", "submitted_at": submitted, "scored_at": submitted,
         "criteria": [{"title": "A", "description": "", "demonstrated": True}]},
    ])

    group = _group(service.build_payload(course, LEARNER, is_staff_view=False), "manual")

    item = group["assessments"][0]
    assert item["state"] == "cancelled"
    assert (item["result"], item["scored_at"], item["demonstrated"]) == (None, None, 0)
    assert item["cancelled_at"] == "2026-10-22T11:02:10Z"
    assert item["criteria"] == [
        {"title": "Paraphrasing", "description": "Paraphrases concerns", "percent": None, "demonstrated": None},
        {"title": "Summarizing", "description": "", "percent": None, "demonstrated": None},
    ]
    overview = group["overview"]
    assert (overview["criteria_total"], overview["criteria_scored"], overview["demonstrated"]) == (3, 1, 1)
    assert overview["not_scored"] == 2


def test_course_with_auto_assessments_reports_no_practice_ora(monkeypatch):
    lti, ora = _lti("a1", "ASSESSMENT: Focus"), _ora("m1", "Practice: Focus")
    course = _course(_seq("s1", "Focus", lti, ora))
    _install_auto(monkeypatch, course, [], [], [])
    _visible(monkeypatch, "a1", "m1")
    calls = _fake_ora(monkeypatch, [_scored_ora("m1")])

    payload = service.build_payload(course, LEARNER, is_staff_view=False)

    assert [g["kind"] for g in payload["groups"]] == ["auto"]
    assert calls == {}  # the ORA plugin is not even asked


def test_practice_ora_stays_out_even_when_the_learner_cannot_see_the_auto_block(monkeypatch):
    course = _course(_seq("s1", "Focus", _lti("a1", "ASSESSMENT: Focus"), _ora("m1", "Practice: Focus")))
    _install_auto(monkeypatch, course, [], [], [])
    _visible(monkeypatch, "m1")
    _fake_ora(monkeypatch, [_scored_ora("m1")])

    assert service.build_payload(course, LEARNER, is_staff_view=False)["groups"] == []


def test_any_lti_block_keeps_the_ora_blocks_out_whatever_its_settings(monkeypatch):
    ungraded = _lti("a1", "Link", has_score=False)
    legacy = _lti("a2", "LTI 1.1", lti_version="lti_1p1")
    course = _course(_seq("s1", "Focus", ungraded, legacy, _ora("m1", "Practice: Focus")))
    _install_auto(monkeypatch, course, [], [], [])
    _visible(monkeypatch, "a1", "a2", "m1")
    calls = _fake_ora(monkeypatch, [_scored_ora("m1")])

    payload = service.build_payload(course, LEARNER, is_staff_view=False)

    assert payload["groups"] == []  # neither LTI block is an auto assessment, and the ORA blocks are practice
    assert calls == {}


def _unit(location, name, *children):
    return _blk("vertical", location, name, children=list(children))


def test_only_assess_ora_blocks_are_reported_and_practice_blocks_stay_out(monkeypatch):
    real = _ora("m1", "ASSESS: Gather Information")
    practice = _ora("m2", "Question 2")
    sequential = _blk("sequential", "s1", "Gather", children=[
        _unit("u1", "ASSESS: Gather Information", real),
        _unit("u2", "SELF-ASSESSMENT: Practice Gather Information", practice),
    ])
    course = _course(sequential)
    _visible(monkeypatch, "m1", "m2")
    calls = _fake_ora(monkeypatch, [_scored_ora("m1"), _scored_ora("m2")])

    payload = service.build_payload(course, LEARNER, is_staff_view=False)

    assert [a["id"] for a in _group(payload, "manual")["assessments"]] == [service.key_str("m1")]
    assert calls["args"][1] == {"m1"}  # the ORA plugin is asked only about the real assessment


def test_ora_counts_when_only_its_unit_title_starts_with_assess(monkeypatch):
    block = _ora("m1", "Question 1")
    course = _course(_blk("sequential", "s1", "Focus", children=[_unit("u1", "ASSESS: Focus", block)]))
    _visible(monkeypatch, "m1")
    _fake_ora(monkeypatch, [_scored_ora("m1")])

    assert len(_group(service.build_payload(course, LEARNER, is_staff_view=False), "manual")["assessments"]) == 1


def test_assess_prefix_ignores_case_and_leading_spaces():
    course = _course(_blk("sequential", "s1", "Focus", children=[
        _unit("u1", "  assess: Focus", _ora("m1", "x")),
        _unit("u2", "SELF-ASSESSMENT: Practice", _ora("m2", "Question 2")),
        _unit("u3", "Reassess: Focus", _ora("m3", "Question 2")),
    ]))

    assert service.assessment_ora_ids(course) == {"m1"}


def test_ora_edge_cases_in_the_assessment_filter():
    untitled = _ora("m1", None)
    course = _course(_blk("sequential", "s1", "Focus", children=[
        _unit("u1", None, untitled),
        _unit("u2", "ASSESS: Two in one unit", _ora("m2", "Question 1"), _ora("m3", "Question 2")),
        _ora("m4", "ASSESS: Directly under a sequential"),
        _ora("m5", "Question 2"),
    ]))

    assert service.assessment_ora_ids(course) == {"m2", "m3", "m4"}


def test_course_with_only_practice_ora_blocks_has_no_manual_group(monkeypatch):
    course = _course(_seq("s1", "Practice", _ora("m1", "Question 2")))
    _visible(monkeypatch, "m1")
    _fake_ora(monkeypatch, [_scored_ora("m1")])

    assert service.build_payload(course, LEARNER, is_staff_view=False)["groups"] == []


def test_no_manual_group_without_the_ora_plugin(monkeypatch):
    course = _course(_seq("s1", "Listen", _ora("m1", "M1")))
    _visible(monkeypatch, "m1")
    monkeypatch.setitem(sys.modules, "ora_criterion_scores", None)  # import fails

    assert service.build_payload(course, LEARNER, is_staff_view=False)["groups"] == []


def test_ora_learner_is_imported_when_installed(monkeypatch):
    package = ModuleType("ora_criterion_scores")
    module = ModuleType("ora_criterion_scores.learner")
    package.learner = module
    monkeypatch.setitem(sys.modules, "ora_criterion_scores", package)
    monkeypatch.setitem(sys.modules, "ora_criterion_scores.learner", module)

    assert service._ora_learner() is module  # pylint: disable=protected-access


# --- Show Results ---------------------------------------------------------------------

def _scored_ora(block_id):
    return {"block_id": block_id, "state": "scored", "submitted_at": None,
            "scored_at": datetime(2026, 10, 1, tzinfo=timezone.utc),
            "criteria": [{"title": "A", "description": "", "demonstrated": False}]}


@pytest.mark.parametrize("show, due, staff_view, hidden", [
    ("never", None, False, True),
    ("never", None, True, True),
    ("past_due", datetime.now(timezone.utc) + timedelta(days=3), False, True),
    ("past_due", datetime.now(timezone.utc) + timedelta(days=3), True, False),
    ("past_due", datetime.now(timezone.utc) - timedelta(days=3), False, False),
    ("always", None, False, False),
])
def test_show_results_setting_hides_scores(monkeypatch, show, due, staff_view, hidden):
    block = _ora("m1", "ASSESS: M1", show_correctness=show, due=due)
    course = _course(_seq("s1", "Listen", block))
    _visible(monkeypatch, "m1")
    _fake_ora(monkeypatch, [_scored_ora("m1")])

    item = _group(service.build_payload(course, LEARNER, is_staff_view=staff_view), "manual")["assessments"][0]

    if hidden:
        assert item["state"] == "hidden"
        assert item["result"] is None
        assert item["demonstrated"] is None
        assert item["criteria"][0]["demonstrated"] is None
    else:
        assert item["state"] == "scored"
        assert item["result"] == "not_yet_passed"


# --- payload ------------------------------------------------------------------------------

def test_payload_course_threshold_and_empty_groups(monkeypatch, settings):
    settings.EDL_AUTO_ASSESSMENT_THRESHOLD = 80
    course = _course(_seq("s1", "Intro", _blk("problem", "p1")))
    _visible(monkeypatch, "p1")
    _no_ora(monkeypatch)

    assert service.build_payload(course, LEARNER, is_staff_view=False) == {
        "enabled": True,
        "course": {"id": COURSE_KEY, "title": "C-Auto Assessment"},
        "threshold": 80,
        "groups": [],
    }


def test_jump_url_reverses_jump_to(monkeypatch):
    assert service.jump_url(COURSE_KEY, "a1") == "https://lms.example.org/courses/{}/jump_to/a1".format(COURSE_KEY)


# --- capstones ------------------------------------------------------------------------

def test_unattempted_capstones_are_hidden_but_other_capstones_stay(monkeypatch):
    skill = _lti("a1", "ASSESSMENT: Listen Actively")
    skill_open = _lti("a2", "ASSESSMENT: Focus on Solutions")
    cap_untouched = _lti("a3", "Collaboration Capstone - IT")
    cap_scored = _lti("a4", "Collaboration CAPSTONE - Healthcare")
    cap_pending = _lti("a5", "Collaboration Capstone - Construction")
    course = _course(_seq("s1", "Skills", skill, skill_open), _seq("s2", "Capstones", cap_untouched, cap_scored, cap_pending))
    _install_auto(
        monkeypatch, course, [(1, "a1"), (2, "a2"), (3, "a3"), (4, "a4"), (5, "a5")],
        [_item(10, 1, "A"), _item(20, 2, "B"), _item(30, 3, "C"), _item(40, 4, "D"), _item(50, 5, "E")],
        [_score(40, EXT, 90, 100), _score(50, EXT, None, None, progress="Pending")],
    )
    _visible(monkeypatch, "a1", "a2", "a3", "a4", "a5")
    _no_ora(monkeypatch)

    items = _group(service.build_payload(course, LEARNER, is_staff_view=False), "auto")["assessments"]

    assert [(item["id"], item["state"]) for item in items] == [
        ("a1", "not_attempted"), ("a2", "not_attempted"), ("a4", "scored"), ("a5", "waiting"),
    ]


def test_group_disappears_when_only_unattempted_capstones_are_left(monkeypatch):
    capstone = _ora("m1", "ASSESS: Final Capstone")
    course = _course(_seq("s1", "Capstone", capstone))
    _visible(monkeypatch, "m1")
    _fake_ora(monkeypatch, [
        {"block_id": "m1", "state": "not_attempted", "submitted_at": None, "scored_at": None,
         "criteria": [{"title": "Reflects", "description": "", "demonstrated": None}]},
    ])

    assert service.build_payload(course, LEARNER, is_staff_view=False)["groups"] == []


def test_manual_capstone_with_a_submission_stays(monkeypatch):
    capstone = _ora("m1", "ASSESS: Final Capstone")
    course = _course(_seq("s1", "Capstone", capstone))
    _visible(monkeypatch, "m1")
    submitted = datetime(2026, 10, 20, 11, 2, 10, tzinfo=timezone.utc)
    _fake_ora(monkeypatch, [
        {"block_id": "m1", "state": "waiting", "submitted_at": submitted, "scored_at": None,
         "criteria": [{"title": "Reflects", "description": "", "demonstrated": None}]},
    ])

    items = _group(service.build_payload(course, LEARNER, is_staff_view=False), "manual")["assessments"]

    assert [item["id"] for item in items] == ["m1"]


def test_grade_prefix_is_stripped_from_auto_criterion_titles(monkeypatch):
    block = _lti("a1", "ASSESSMENT: Focus")
    course = _course(_seq("s1", "Focus", block))
    _install_auto(
        monkeypatch, course, [(1, "a1")],
        [_item(10, 1, "grade: Identify Core Issues"), _item(11, 1, "Grade:  Account for Bias"), _item(12, 1, "Plain")],
        [_score(10, EXT, 80, 100), _score(11, EXT, 90, 100), _score(12, EXT, 70, 100)],
    )
    _visible(monkeypatch, "a1")
    _no_ora(monkeypatch)

    group = _group(service.build_payload(course, LEARNER, is_staff_view=False), "auto")

    assert [c["title"] for c in group["assessments"][0]["criteria"]] == [
        "Identify Core Issues", "Account for Bias", "Plain",
    ]


def test_overall_only_assessment_shows_the_grade_line_and_no_criteria(monkeypatch):
    monkeypatch.setattr(service.auto_data, "_overall_course_text", lambda: "c-auto")
    sub = _lti("a1", "ASSESSMENT: Question Assumptions")
    capstone = _lti("a2", "Critical Thinking Capstone - IT")
    course = _course(_seq("s1", "Question", sub), _seq("s2", "Capstone", capstone))
    _install_auto(
        monkeypatch, course, [(1, "a1"), (2, "a2")],
        [_item(10, 1, "grade"), _item(11, 1, "grade: Identify assumptions"), _item(12, 1, "grade: Verify information"),
         _item(20, 2, "grade"), _item(21, 2, "grade: t Identifies core issues")],
        [_score(10, EXT, 70, 100), _score(11, EXT, 100, 100), _score(12, EXT, 100, 100),
         _score(20, EXT, 90, 100), _score(21, EXT, 80, 100)],
    )
    _visible(monkeypatch, "a1", "a2")
    _no_ora(monkeypatch)

    group = _group(service.build_payload(course, LEARNER, is_staff_view=False), "auto")
    items = {item["id"]: item for item in group["assessments"]}

    assert items["a1"]["overall"] is True
    assert items["a1"]["result"] == "not_yet_passed"
    assert [(c["title"], c["percent"], c["demonstrated"]) for c in items["a1"]["criteria"]] == [
        ("Overall score", 70, False),
    ]
    assert items["a2"]["overall"] is False
    assert [c["title"] for c in items["a2"]["criteria"]] == ["t Identifies core issues"]


def test_overall_only_assessment_without_a_grade_line_has_unknown_criteria(monkeypatch):
    monkeypatch.setattr(service.auto_data, "_overall_course_text", lambda: "c-auto")
    sub = _lti("a1", "ASSESSMENT: Question Assumptions")
    course = _course(_seq("s1", "Question", sub))
    _install_auto(monkeypatch, course, [(1, "a1")], [_item(11, 1, "grade: Identify assumptions")], [])
    _visible(monkeypatch, "a1")
    _no_ora(monkeypatch)

    group = _group(service.build_payload(course, LEARNER, is_staff_view=False), "auto")

    assert group["assessments"][0]["state"] == "not_attempted"
    assert group["assessments"][0]["criteria_total"] is None
    assert group["assessments"][0]["overall"] is True


def test_unlaunched_overall_assessment_is_still_overall_next_to_a_scored_one(monkeypatch):
    monkeypatch.setattr(service.auto_data, "_overall_course_text", lambda: "c-auto")
    scored = _lti("a1", "ASSESSMENT: One")
    unlaunched = _lti("a2", "ASSESSMENT: Two")
    course = _course(_seq("s1", "One", scored), _seq("s2", "Two", unlaunched))
    _install_auto(monkeypatch, course, [(1, "a1"), (2, "a2")], [_item(10, 1, "grade")], [_score(10, EXT, 80, 100)])
    _visible(monkeypatch, "a1", "a2")
    _no_ora(monkeypatch)

    group = _group(service.build_payload(course, LEARNER, is_staff_view=False), "auto")

    assert [(item["id"], item["state"], item["overall"]) for item in group["assessments"]] == [
        ("a1", "scored", True), ("a2", "not_attempted", True),
    ]
