"""
Pure rules for the learner score report.

Imports nothing from Django or edx-platform, like ``auto_assessment_scores/report.py``,
so the rules can be unit tested with only the standard library.
"""

from datetime import timezone

STATE_SCORED = "scored"
STATE_WAITING = "waiting"
STATE_NOT_ATTEMPTED = "not_attempted"
STATE_CANCELLED = "cancelled"
STATE_HIDDEN = "hidden"
HIDDEN_STATES = (STATE_SCORED, STATE_WAITING)

RESULT_PASSED = "passed"
RESULT_NOT_YET_PASSED = "not_yet_passed"

KIND_AUTO = "auto"
KIND_MANUAL = "manual"


def assessment_result(flags):
    """
    Return ``passed``, ``not_yet_passed`` or ``None`` for the demonstrated values of one assessment.

    ``flags`` holds one value per criterion: ``True``, ``False`` or ``None`` (no
    score). Any ``False`` gives ``not_yet_passed``. All ``True`` gives ``passed``.
    No criteria, no scores, or some criteria still without a score give ``None``.
    It never averages.
    """
    flags = list(flags)
    if not flags or all(flag is None for flag in flags):
        return None
    if any(flag is False for flag in flags):
        return RESULT_NOT_YET_PASSED
    return RESULT_PASSED if all(flag is True for flag in flags) else None


def iso(value):
    """Return ``value`` as an ISO 8601 UTC string such as ``2026-10-13T09:12:44Z``, or ``None``. Naive is UTC."""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _criterion(criterion, hidden):
    return {
        "title": criterion.get("title", ""),
        "description": criterion.get("description", ""),
        "percent": None if hidden else criterion.get("percent"),
        "demonstrated": None if hidden else criterion.get("demonstrated"),
    }


def build_assessment(entry, hidden=False):
    """
    Return the response item for one assessment.

    ``entry`` is ``{"id", "title", "sub_competency": {"id", "title"}, "url", "state",
    "submitted_at", "scored_at", "cancelled_at", "criteria"}``. ``cancelled_at`` is optional. ``overall`` is
    optional: true when the assessment shows one overall score and no criteria. ``criteria`` is a list of
    ``{"title", "description", "percent", "demonstrated"}``, or ``None`` when the
    criteria are not known yet (an auto assessment nobody has launched).

    ``hidden`` is set when the Show Results setting hides results from this
    viewer. Every score, count, result and the scored date are removed. A ``scored``
    or ``waiting`` assessment becomes ``hidden``. A ``not_attempted`` or ``cancelled``
    one keeps its state, so the learner still sees that nothing was done.
    """
    criteria = entry.get("criteria")
    known = criteria is not None
    criteria = [_criterion(criterion, hidden) for criterion in criteria or []]
    flags = [criterion["demonstrated"] for criterion in criteria]
    return {
        "id": entry["id"],
        "title": entry["title"],
        "sub_competency": entry["sub_competency"],
        "state": STATE_HIDDEN if hidden and entry["state"] in HIDDEN_STATES else entry["state"],
        "submitted_at": iso(entry.get("submitted_at")),
        "scored_at": None if hidden else iso(entry.get("scored_at")),
        "cancelled_at": iso(entry.get("cancelled_at")),
        "url": entry["url"],
        "overall": bool(entry.get("overall")),
        "criteria_total": len(criteria) if known else None,
        "demonstrated": None if hidden else sum(1 for flag in flags if flag is True),
        "result": None if hidden else assessment_result(flags),
        "criteria": criteria,
    }


def build_overview(assessments):
    """
    Return the counts shown above a group's list.

    ``sub_competency_count`` counts the distinct subsections. An assessment with no
    subsection adds none. The criteria per
    sub-competency range covers subsections whose criteria are known, and is
    ``None`` when none are. A hidden or unscored criterion counts as not scored.
    """
    per_subsection = {}
    subsections = set()
    total = demonstrated = not_yet = 0
    for assessment in assessments:
        subsection_id = (assessment.get("sub_competency") or {}).get("id")
        if subsection_id is not None:
            subsections.add(subsection_id)
        if assessment["criteria_total"] is None:
            continue
        per_subsection[subsection_id] = per_subsection.get(subsection_id, 0) + assessment["criteria_total"]
        for criterion in assessment["criteria"]:
            total += 1
            if criterion["demonstrated"] is True:
                demonstrated += 1
            elif criterion["demonstrated"] is False:
                not_yet += 1
    counts = list(per_subsection.values())
    return {
        "sub_competency_count": len(subsections),
        "criteria_per_sub_competency": {"min": min(counts), "max": max(counts)} if counts else None,
        "criteria_total": total,
        "criteria_scored": demonstrated + not_yet,
        "demonstrated": demonstrated,
        "not_yet": not_yet,
        "not_scored": total - demonstrated - not_yet,
    }


def build_group(kind, assessments):
    """Return ``{"kind", "overview", "assessments"}``, or ``None`` when there are no assessments."""
    if not assessments:
        return None
    return {"kind": kind, "overview": build_overview(assessments), "assessments": assessments}
