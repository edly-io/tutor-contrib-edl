"""
Data for the learner score report: one learner's auto and manual assessment results.

The scores come from the same functions as the staff reports, called for one
learner: ``auto_assessment_scores.data`` for Muzzy Lane criteria and
``ora_criterion_scores.learner`` for ORA rubric criteria. This module adds what
the reports do not have: the visibility filter, the Show Results setting,
states, sub-competency grouping and the pass result.

The caller has already checked access.
"""

import logging
import re

from django.conf import settings
from django.urls import reverse

from edl_plugin.auto_assessment_scores import data as auto_data
from edl_plugin.auto_assessment_scores.constants import DEFAULT_THRESHOLD, STATUS_DEMONSTRATED

from . import summary

log = logging.getLogger(__name__)

AUTO_CATEGORY = "lti_consumer"
MANUAL_CATEGORY = "openassessment"
SUBSECTION_CATEGORY = "sequential"
UNIT_CATEGORY = "vertical"
LTI_1P3 = "lti_1p3"
CAPSTONE_WORD = "capstone"
ASSESSMENT_PREFIX = "assess:"


def _ora_learner():
    """Return ``ora_criterion_scores.learner``, or ``None`` when that plugin is not installed."""
    try:
        from ora_criterion_scores import learner  # pylint: disable=import-outside-toplevel
    except ImportError:
        log.info("ora_criterion_scores.learner is not installed, the learner score report has no manual group.")
        return None
    return learner


def key_str(key):
    """Return a usage key as a string without branch or version, so keys from different loaders compare equal."""
    try:
        key = key.for_branch(None).version_agnostic()
    except AttributeError:
        pass
    return str(key)


def assessment_blocks(course):
    """Return ``[(block, subsection)]`` for the Muzzy Lane and ORA blocks of ``course``, in outline order."""
    found = []

    def walk(block, subsection):
        if block.category == SUBSECTION_CATEGORY:
            subsection = block
        if block.category in (AUTO_CATEGORY, MANUAL_CATEGORY):
            found.append((block, subsection))
        for child in block.get_children():
            walk(child, subsection)

    walk(course, None)
    return found


def assessment_ora_ids(course):
    """
    Return the ids of the ORA blocks in ``course`` that are real assessments.

    A real assessment has "ASSESS:" at the start of its own title or of its unit's title. Other ORA blocks
    (for example the "SELF-ASSESSMENT: Practice ..." units) are practice and are left out of the report.
    """
    found = set()

    def starts_with_prefix(title):
        return (title or "").strip().lower().startswith(ASSESSMENT_PREFIX)

    def walk(block, unit_title):
        if block.category == UNIT_CATEGORY:
            unit_title = block.display_name
        titles = (block.display_name, unit_title)
        if block.category == MANUAL_CATEGORY and any(starts_with_prefix(title) for title in titles):
            found.add(key_str(block.location))
        for child in block.get_children():
            walk(child, unit_title)

    walk(course, "")
    return found


def visible_block_ids(student, course_key):
    """
    Return the ids of the course blocks ``student`` may see.

    ``get_course_blocks`` leaves out unreleased, staff only, other cohort and
    other group content. Course staff see everything unless they view the course
    as a learner.
    """
    # Imported here so the module loads (and unit tests run) outside edx-platform.
    from lms.djangoapps.course_blocks.api import get_course_blocks  # pylint: disable=import-outside-toplevel
    from xmodule.modulestore.django import modulestore  # pylint: disable=import-outside-toplevel

    blocks = get_course_blocks(student, modulestore().make_course_usage_key(course_key))
    return {key_str(key) for key in blocks}


def results_available(block, is_staff_view):
    """Return whether the block's Show Results setting lets this viewer see its scores now."""
    from xmodule.graders import ShowCorrectness  # pylint: disable=import-outside-toplevel

    return ShowCorrectness.correctness_available(
        getattr(block, "show_correctness", "") or "", getattr(block, "due", None), is_staff_view,
    )


def jump_url(course_key, block_id):
    """Return the absolute LMS link that opens the block."""
    path = reverse("jump_to", kwargs={"course_id": str(course_key), "location": block_id})
    return getattr(settings, "LMS_ROOT_URL", "").rstrip("/") + path


def _entry(course_key, block, subsection, state, criteria, *, submitted_at=None, scored_at=None, cancelled_at=None):
    block_id = str(block.location)
    return {
        "id": block_id,
        "title": block.display_name or "",
        "sub_competency": (
            {"id": str(subsection.location), "title": subsection.display_name or ""} if subsection else None
        ),
        "url": jump_url(course_key, block_id),
        "state": state,
        "submitted_at": submitted_at,
        "scored_at": scored_at,
        "cancelled_at": cancelled_at,
        "criteria": criteria,
    }


GRADE_PREFIX = re.compile(r"^\s*grade\s*:\s*", re.IGNORECASE)


def strip_grade_prefix(label):
    """Return the Muzzy Lane criterion label without its leading "grade:"."""
    return GRADE_PREFIX.sub("", label or "")


def auto_assessments(course, student, pairs, threshold):
    """
    Return ``[(block, entry)]`` for the Muzzy Lane blocks in ``pairs``.

    A block is ``scored`` with at least one fully graded criterion, ``waiting``
    with only other score rows, and ``not_attempted`` with none. A graded LTI 1.3
    block without criteria yet (nobody has launched it in this course run) is
    ``not_attempted`` with unknown criteria. Other LTI blocks are left out.
    """
    if not pairs:
        return []
    wanted = {str(block.location) for block, _subsection in pairs}
    columns = [c for c in auto_data.get_columns(course.id, course=course) if c["block_id"] in wanted]
    external_ids = auto_data.external_ids_for([student])
    cells, dates = auto_data.get_cells(columns, [student], threshold, external_ids=external_ids)
    user_cells, user_dates = cells[student.id], dates[student.id]

    criteria_by_block = {}
    is_overall = auto_data.overall_rule(course)
    scored = set()
    for column, cell in zip(columns, user_cells):
        criteria_by_block.setdefault(column["block_id"], []).append({
            "title": column["criterion"] if column.get("overall") else strip_grade_prefix(column["criterion"]),
            "description": "",
            "percent": cell["percent"] if cell else None,
            "demonstrated": None if cell is None else cell["status"] == STATUS_DEMONSTRATED,
        })
        if cell is not None:
            scored.add(column["block_id"])
    pending = auto_data.get_pending_blocks(
        [c for c in columns if c["block_id"] not in scored], student, external_ids=external_ids,
    )

    entries = []
    for block, subsection in pairs:
        block_id = str(block.location)
        if block_id in criteria_by_block:
            if block_id in scored:
                state = summary.STATE_SCORED
            elif block_id in pending:
                state = summary.STATE_WAITING
            else:
                state = summary.STATE_NOT_ATTEMPTED
            entry = _entry(
                course.id, block, subsection, state, criteria_by_block[block_id],
                scored_at=user_dates.get(block_id) if state == summary.STATE_SCORED else None,
            )
            entry["overall"] = is_overall(block)
        elif getattr(block, "has_score", False) and getattr(block, "lti_version", "") == LTI_1P3:
            entry = _entry(course.id, block, subsection, summary.STATE_NOT_ATTEMPTED, None)
            entry["overall"] = is_overall(block)
        else:
            continue
        entries.append((block, entry))
    return entries


def manual_assessments(course, student, pairs, threshold):
    """Return ``[(block, entry)]`` for the ORA blocks in ``pairs``. Empty when the ORA plugin is missing."""
    if not pairs:
        return []
    ora_learner = _ora_learner()
    if ora_learner is None:
        return []
    results = ora_learner.get_learner_assessments(
        course, student, {str(block.location) for block, _subsection in pairs}, threshold,
    )
    by_block = {result["block_id"]: result for result in results}
    entries = []
    for block, subsection in pairs:
        result = by_block.get(str(block.location))
        if result is None:
            continue
        criteria = [
            {
                "title": criterion["title"],
                "description": criterion["description"],
                "percent": None,
                "demonstrated": criterion["demonstrated"],
            }
            for criterion in result["criteria"]
        ]
        entries.append((block, _entry(
            course.id, block, subsection, result["state"], criteria,
            submitted_at=result["submitted_at"], scored_at=result["scored_at"],
            cancelled_at=result.get("cancelled_at"),
        )))
    return entries


def has_auto_assessments(pairs):
    """Return whether ``pairs`` hold any Muzzy Lane (LTI consumer) block, whatever its settings."""
    return any(block.category == AUTO_CATEGORY for block, _subsection in pairs)


def is_unattempted_capstone(entry):
    """Return whether ``entry`` is a capstone (its title has the word "capstone") the learner has not attempted."""
    return entry["state"] == summary.STATE_NOT_ATTEMPTED and CAPSTONE_WORD in entry["title"].lower()


def build_payload(course, student, is_staff_view):
    """
    Return the response body for ``student`` in ``course``.

    ``course`` is the course block loaded with all its descendants.
    ``is_staff_view`` is true when the viewer has staff access and is not
    viewing the course as a learner. It only decides the Show Results check.
    """
    threshold = getattr(settings, "EDL_AUTO_ASSESSMENT_THRESHOLD", DEFAULT_THRESHOLD)
    visible = visible_block_ids(student, course.id)
    all_pairs = assessment_blocks(course)
    pairs = [pair for pair in all_pairs if key_str(pair[0].location) in visible]
    # ORA blocks next to Muzzy Lane blocks are practice only, so a course with any LTI block reports only the
    # auto assessments. Whether it has one does not depend on what this learner can see.
    kinds = (summary.KIND_AUTO,) if has_auto_assessments(all_pairs) else (summary.KIND_AUTO, summary.KIND_MANUAL)
    # Of the ORA blocks, only the real assessments count. The practice and self-assessment blocks stay out.
    if summary.KIND_MANUAL in kinds:
        real_ora = assessment_ora_ids(course)
        pairs = [p for p in pairs if p[0].category != MANUAL_CATEGORY or key_str(p[0].location) in real_ora]

    groups = []
    for kind, build in ((summary.KIND_AUTO, auto_assessments), (summary.KIND_MANUAL, manual_assessments)):
        if kind not in kinds:
            continue
        category = AUTO_CATEGORY if kind == summary.KIND_AUTO else MANUAL_CATEGORY
        entries = build(course, student, [p for p in pairs if p[0].category == category], threshold)
        group = summary.build_group(kind, [
            summary.build_assessment(entry, hidden=not results_available(block, is_staff_view))
            for block, entry in entries
            if not is_unattempted_capstone(entry)
        ])
        if group is not None:
            groups.append(group)

    return {
        "enabled": True,
        "course": {"id": str(course.id), "title": course.display_name or ""},
        "threshold": threshold,
        "groups": groups,
    }
