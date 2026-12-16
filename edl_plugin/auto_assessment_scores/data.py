"""
Data assembly for the auto assessment scores report.

Reads the per-criterion scores Muzzy Lane posted over LTI 1.3 AGS. Each
criterion is one ``LtiAgsLineItem`` of the block's ``LtiConfiguration``, and each
learner's score for it is an ``LtiAgsScore``. Everything is read through
queries, never through the (single, overwritten) block grade.
"""

import uuid

from django.conf import settings
from django.contrib.auth.models import User  # pylint: disable=imported-auth-user
from django.db.models import Q

from . import report


def _norm(value):
    """Normalise an external user id so UUID strings with or without hyphens match."""
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, AttributeError, TypeError):
        return str(value)


def _lti_blocks_in_outline_order(course):
    """Return the course's ``lti_consumer`` blocks in outline order (depth first)."""
    blocks = []

    def walk(block):
        if block.category == "lti_consumer":
            blocks.append(block)
        for child in block.get_children():
            walk(child)

    walk(course)
    return blocks


def _excluded_labels():
    """Return the lower-cased labels to leave out, from ``EDL_AUTO_ASSESSMENT_EXCLUDED_LABELS``."""
    labels = getattr(settings, "EDL_AUTO_ASSESSMENT_EXCLUDED_LABELS", ["grade"])
    return {str(label).strip().lower() for label in labels}


OVERALL_COURSE_TEXT_SETTING = "EDL_CRITICAL_THINKING_COURSE_TITLE_TEXT"
OVERALL_CRITERION = "Overall score"
OVERALL_LABEL = "grade"
CAPSTONE_WORD = "capstone"


def _overall_course_text():
    """
    Return the lower-cased text that marks a course as overall score only, or ``""``.

    Read from the Site Configuration of the current site (Django admin, no deploy), then from Django
    settings. ``configuration_helpers.get_value`` reads only the site configuration, so settings are read here.
    """
    value = ""
    try:
        from openedx.core.djangoapps.site_configuration import helpers  # pylint: disable=import-outside-toplevel

        value = helpers.get_value(OVERALL_COURSE_TEXT_SETTING, "")
    except ImportError:
        pass
    value = value or getattr(settings, OVERALL_COURSE_TEXT_SETTING, "")
    return str(value or "").strip().lower()


def overall_rule(course):
    """
    Return ``is_overall(block)``: whether the block shows one overall score and no criteria.

    True for every block except a capstone (its title has the word "capstone") in a course whose title
    contains the text in ``EDL_CRITICAL_THINKING_COURSE_TITLE_TEXT``. Always False when that text is empty.
    """
    text = _overall_course_text()
    in_course = bool(text) and text in (course.display_name or "").lower()
    return lambda block: in_course and CAPSTONE_WORD not in (block.display_name or "").lower()


def get_columns(course_key, course=None):
    """
    Return one column per distinct criterion label of each Muzzy Lane block.

    Blocks are kept only if their ``LtiConfiguration`` has AGS line items.
    Line items whose label is in ``EDL_AUTO_ASSESSMENT_EXCLUDED_LABELS`` are
    ignored, and a block left with none is skipped.
    Line items of one block that share a label share a column. Columns are in
    outline order, then by the smallest line item id of the label.

    A block that ``overall_rule`` marks is overall score only: its criterion line items are left out and
    its ``grade`` line items become one column named "Overall score" with ``"overall": True``. A block
    without a ``grade`` line item has no columns then.

    Every column carries the course display name as its ``competency``: in
    this program the course is the competency, the subsection the sub
    competency and the criterion the sub sub competency.

    ``course`` is the course block loaded with all its descendants. It is
    loaded from the modulestore when it is not given.

    Returns ``[{"competency", "block_id", "assessment", "criterion", "line_item_ids"}]``.
    """
    # Imported here so the module loads (and unit tests run) outside edx-platform.
    from lti_consumer.models import LtiAgsLineItem, LtiConfiguration  # pylint: disable=import-outside-toplevel

    if course is None:
        from xmodule.modulestore.django import modulestore  # pylint: disable=import-outside-toplevel

        course = modulestore().get_course(course_key, depth=None)
    if course is None:
        return []

    blocks = _lti_blocks_in_outline_order(course)
    if not blocks:
        return []

    config_id_by_location = {
        str(cfg.location): cfg.id
        for cfg in LtiConfiguration.objects.filter(location__in=[b.location for b in blocks])
    }
    line_items = LtiAgsLineItem.objects.filter(
        lti_configuration_id__in=list(config_id_by_location.values())
    ).order_by("id")

    excluded = _excluded_labels()
    is_overall = overall_rule(course)
    overall_configs = {
        config_id_by_location[str(block.location)]
        for block in blocks
        if is_overall(block) and str(block.location) in config_id_by_location
    }
    items_by_config = {}
    overall_items = {}
    for item in line_items:
        if item.lti_configuration_id in overall_configs:
            if item.label.strip().lower() == OVERALL_LABEL:
                overall_items.setdefault(item.lti_configuration_id, []).append(item.id)
            continue
        if item.label.strip().lower() in excluded:
            continue
        items_by_config.setdefault(item.lti_configuration_id, []).append(item)

    competency = course.display_name or ""
    columns = []
    for block in blocks:
        config_id = config_id_by_location.get(str(block.location))
        if config_id in overall_configs:
            if overall_items.get(config_id):
                columns.append({
                    "competency": competency,
                    "block_id": str(block.location),
                    "assessment": block.display_name or "",
                    "criterion": OVERALL_CRITERION,
                    "line_item_ids": overall_items[config_id],
                    "overall": True,
                })
            continue
        items = items_by_config.get(config_id, [])
        by_label = {}
        for item in items:  # already ordered by id, so dict order is smallest id first
            by_label.setdefault(item.label, []).append(item.id)
        for label, ids in by_label.items():
            columns.append({
                "competency": competency,
                "block_id": str(block.location),
                "assessment": block.display_name or "",
                "criterion": label,
                "line_item_ids": ids,
            })
    return columns


def filter_columns(columns, assessment=None):
    """Return the columns of the block id ``assessment``, or all columns if it is empty. An unknown id gives none."""
    if not assessment:
        return columns
    return [c for c in columns if c["block_id"] == assessment]


def learners_queryset(course_key, query=None):
    """Return active enrollees ordered by username, optionally filtered by name, username or email."""
    users = User.objects.filter(
        courseenrollment__course_id=course_key,
        courseenrollment__is_active=True,
    )
    if query:
        users = users.filter(
            Q(username__icontains=query) | Q(email__icontains=query) | Q(profile__name__icontains=query)
        )
    return users.order_by("username").select_related("profile").distinct()


def get_cells(columns, users, threshold, external_ids=None):
    """
    Return ``(cells, dates)`` for ``users``.

    ``cells`` is ``{user.id: [cell | None, ...]}`` with one cell per column.
    ``dates`` is ``{user.id: {block_id: datetime}}``: the latest timestamp of
    the chosen scores across the block's columns. A block the learner has no
    score for has no key.

    Only fully graded scores with a usable maximum count. When several line
    items share a column label, the score with the latest timestamp wins.

    ``external_ids`` is an optional ``external_ids_for(users)`` result, to avoid
    reading the external ids again.
    """
    from lti_consumer.models import LtiAgsScore  # pylint: disable=import-outside-toplevel

    users = list(users)
    empty = {user.id: [None] * len(columns) for user in users}
    no_dates = {user.id: {} for user in users}
    if not columns or not users:
        return empty, no_dates

    user_by_external = external_ids if external_ids is not None else external_ids_for(users)
    if not user_by_external:
        return empty, no_dates

    line_item_ids = [i for column in columns for i in column["line_item_ids"]]
    scores = LtiAgsScore.objects.filter(
        line_item_id__in=line_item_ids,
        grading_progress=LtiAgsScore.FULLY_GRADED,
        score_given__isnull=False,
    )

    # Narrow the query to the requested learners. LtiAgsScore.user_id is the
    # external id as stored by the tool, so match on both common spellings.
    wanted = set()
    for external in user_by_external:
        wanted.add(external)
        wanted.add(external.replace("-", ""))
    scores = scores.filter(user_id__in=wanted)

    # Plain tuples instead of model instances keep memory low on large courses.
    latest = {}
    for external_id, line_item_id, given, maximum, timestamp in scores.values_list(
        "user_id", "line_item_id", "score_given", "score_maximum", "timestamp"
    ):
        user_id = user_by_external.get(_norm(external_id))
        if user_id is None:
            continue
        key = (user_id, line_item_id)
        if key not in latest or timestamp > latest[key][2]:
            latest[key] = (given, maximum, timestamp)

    cells = empty
    dates = no_dates
    for index, column in enumerate(columns):
        for user in users:
            candidates = [latest[(user.id, i)] for i in column["line_item_ids"] if (user.id, i) in latest]
            if not candidates:
                continue
            given, maximum, timestamp = max(candidates, key=lambda s: s[2])
            cells[user.id][index] = report.make_cell(given, maximum, threshold)
            block_dates = dates[user.id]
            block_id = column["block_id"]
            if block_id not in block_dates or timestamp > block_dates[block_id]:
                block_dates[block_id] = timestamp
    return cells, dates


def external_ids_for(users):
    """Return ``{normalised external id: user id}`` for the LTI external ids of ``users``."""
    from openedx.core.djangoapps.external_user_ids.models import ExternalId  # pylint: disable=import-outside-toplevel

    return {
        _norm(external_user_id): user_id
        for user_id, external_user_id in ExternalId.objects.filter(
            external_id_type__name="lti", user__in=users
        ).values_list("user_id", "external_user_id")
    }


def get_pending_blocks(columns, user, external_ids=None):
    """
    Return the block ids of ``columns`` where ``user`` has any score row, graded or not.

    ``get_cells`` reads fully graded scores only. A block with a score row but no
    graded cell is one the tool has not finished grading (the learner sees it as
    waiting). ``external_ids`` is an optional ``external_ids_for([user])`` result.
    """
    from lti_consumer.models import LtiAgsScore  # pylint: disable=import-outside-toplevel

    if not columns:
        return set()
    if external_ids is None:
        external_ids = external_ids_for([user])
    if not external_ids:
        return set()
    wanted = set()
    for external in external_ids:
        wanted.add(external)
        wanted.add(external.replace("-", ""))
    block_by_line_item = {i: column["block_id"] for column in columns for i in column["line_item_ids"]}
    line_item_ids = LtiAgsScore.objects.filter(
        line_item_id__in=list(block_by_line_item), user_id__in=wanted,
    ).values_list("line_item_id", flat=True)
    return {block_by_line_item[line_item_id] for line_item_id in line_item_ids}


def get_attempt_counts(columns, course_key):
    """
    Return ``({block_id: attempted}, total)`` across every active enrollee of the course.

    ``attempted`` is the number of learners with at least one fully graded score
    in the block, the same rule that gives a learner an Attempt Date in
    ``get_cells``. ``total`` is the number of active enrollees. Search and
    assessment filters never apply, so the numbers describe the whole course.

    Runs three queries: the enrollee count, the enrollees' LTI external ids and
    one distinct (user, line item) query. The scores are matched to learners in
    Python so no large ``IN`` list is sent to the database.
    """
    from lti_consumer.models import LtiAgsScore  # pylint: disable=import-outside-toplevel
    from openedx.core.djangoapps.external_user_ids.models import ExternalId  # pylint: disable=import-outside-toplevel

    total = learners_queryset(course_key).count()
    counts = {column["block_id"]: 0 for column in columns}
    if not columns or not total:
        return counts, total

    user_by_external = {}
    for user_id, external_user_id in ExternalId.objects.filter(
        external_id_type__name="lti",
        user__courseenrollment__course_id=course_key,
        user__courseenrollment__is_active=True,
    ).values_list("user_id", "external_user_id"):
        user_by_external[_norm(external_user_id)] = user_id
    if not user_by_external:
        return counts, total

    block_by_line_item = {i: column["block_id"] for column in columns for i in column["line_item_ids"]}
    attempted = {block_id: set() for block_id in counts}
    pairs = LtiAgsScore.objects.filter(
        line_item_id__in=list(block_by_line_item),
        grading_progress=LtiAgsScore.FULLY_GRADED,
        score_given__isnull=False,
    ).values_list("user_id", "line_item_id").distinct()
    for external_id, line_item_id in pairs:
        user_id = user_by_external.get(_norm(external_id))
        if user_id is not None:
            attempted[block_by_line_item[line_item_id]].add(user_id)
    return {block_id: len(users) for block_id, users in attempted.items()}, total


def learner_row(user, cells, dates=None, tz=None):
    """
    Return the report row for ``user``.

    ``dates`` is ``{block_id: datetime}`` from ``get_cells``. It becomes
    ``{block_id: {"date": "Oct 20, 2026", "note": ""}}`` in the row, with each
    date written in the zone named ``tz`` (UTC if empty or unknown).
    """
    profile = getattr(user, "profile", None)
    name = profile.name if profile is not None and profile.name else user.username
    return {
        "name": name,
        "username": user.username,
        "email": user.email,
        "cells": cells,
        "dates": {
            block_id: report.date_entry(report.format_date(value, tz)) for block_id, value in (dates or {}).items()
        },
    }


def build_report(course_key, threshold, tz=None):
    """Return ``{"columns": [...], "learners": [...]}`` for every active enrollee and every column."""
    columns = get_columns(course_key)
    users = list(learners_queryset(course_key))
    cells, dates = get_cells(columns, users, threshold)
    return {
        "columns": columns,
        "learners": [learner_row(user, cells[user.id], dates[user.id], tz) for user in users],
    }
