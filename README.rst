tutor-contrib-edl
=================

EDL Open edX LMS plugin. The first feature is the **Auto Assessments** tab on the
instructor dashboard: it shows and downloads the per-criterion scores that Muzzy
Lane posts over LTI 1.3 AGS (one score per learning criterion per assessment),
which the gradebook cannot keep because each line item overwrites the block grade.

How it works
------------

* **Tab**: an ``InstructorDashboardRenderStarted`` filter step
  (``edl_plugin.auto_assessment_scores.pipeline.AddAutoAssessmentsTab``) appends an
  ``auto_assessments`` section with its own Mako template. Shown only to users with
  course staff access.
* **Download**: ``/courses/<course_id>/instructor/auto_assessments/csv``, built in
  the request from ``LtiAgsLineItem`` and ``LtiAgsScore``. Course staff only.
  It holds every learner and criterion. ``tz`` sets the zone of the dates.
* **CSV layout**: one row per learner, one column per learning criterion. Row 1
  repeats the competency (the course title) above each criterion, row 2 the
  assessment name, and row 3 holds ``Learner, Username, Email`` and the criteria
  names. The table shows the course name in its heading and the assessment and
  criterion as two header rows, with the goal line under each assessment title. The
  first column of an assessment is **Skill status**: **Passed** (every criterion
  Demonstrated) or **Not Yet Passed** (any criterion not) over the attempt date.
  A learner with no attempt in an assessment gets one
  merged "No attempt yet" cell. Dates read like ``Oct 20, 2026``.
* **Cells**: ``87% (Demonstrated)`` or ``53% (Not demonstrated)``. Demonstrated at
  or above ``EDL_AUTO_ASSESSMENT_THRESHOLD`` (default 75). Blank means no fully
  graded score.
* **Excluded labels**: line items whose label is in
  ``EDL_AUTO_ASSESSMENT_EXCLUDED_LABELS`` (default ``["grade"]``, compared
  case-insensitively) are left out. ``grade`` is the overall line item some launch
  paths add next to the per-criterion ones.

Learner score report
--------------------

``GET /api/edl/v1/learner-scores/<course_id>/`` returns the signed-in learner's
auto (Muzzy Lane) and manual (ORA) assessment results for the course, for a
widget on the Progress page. Course staff can call
``GET /api/edl/v1/learner-scores/<course_id>/<student_id>/`` for a learner's
Progress page, and "View this course as" a specific learner returns that
learner's results.

* **Flag**: the ``edl_plugin.learner_scores`` course waffle flag, off by default.
  Turn it on for a course or an organization in Django admin (Waffle flag course
  or org overrides). While it is off the endpoint returns
  ``{"enabled": false, "groups": []}``.
* **Access**: signed in (JWT or session), able to load the course, and enrolled
  (course staff are exempt). Another user's id gets 404 unless the caller is
  course staff. The response holds no names, emails or class counts.
* **States**: ``scored``, ``waiting``, ``not_attempted``, ``cancelled`` (a manual
  submission staff removed, no scores and no result) and ``hidden``.
* **Content**: only blocks the learner can see (``get_course_blocks``). Scores
  are hidden (``state: "hidden"``) while the Show Results setting hides them.
* **Capstones**: an assessment whose title contains the word "capstone" (any
  case) is left out of the response while the learner has not attempted it. Once
  it has any other state it is listed like the rest. The staff tables are not
  affected.
* **Scores**: the latest stored score, from the same functions as the staff
  reports. Demonstrated at or above ``EDL_AUTO_ASSESSMENT_THRESHOLD``. Manual
  results come from ``ora-criterion-scores-report`` (0.4.0 or later). Without it
  the endpoint returns auto results only.

Installation
------------

.. code-block:: bash

    pip install -e /path/to/tutor-contrib-edl

Then restart the LMS. The plugin is auto-discovered through the ``lms.djangoapp``
entry point. In Tutor, add the git URL to ``OPENEDX_EXTRA_PIP_REQUIREMENTS``.

Tests
-----

.. code-block:: bash

    pip install django pytest pytest-django pytest-cov web-fragments openedx-filters
    pytest
