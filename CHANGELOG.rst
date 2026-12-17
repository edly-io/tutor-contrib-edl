Change Log
##########

..
   All enhancements and patches to edl_plugin will be documented
   in this file.  It adheres to the structure of https://keepachangelog.com/ ,
   but in reStructuredText instead of Markdown (for ease of incorporation into
   Sphinx documentation and the PyPI description).

   This project adheres to Semantic Versioning (https://semver.org/).

.. There should always be an "Unreleased" section for changes pending release.

Unreleased
**********

Added
=====

* Turn the learner score report on for every course and remove the ``edl_plugin.learner_scores`` flag.
* Strip a leading ``grade:`` from auto criterion titles in the learner score report.
* Add the overall score only mode: in a course whose title contains the ``EDL_CRITICAL_THINKING_COURSE_TITLE_TEXT`` Site Configuration value, every auto assessment except a capstone shows one overall score and no criteria in the learner report and the Auto Assessments table (``overall`` on the assessment in the learner response).
* Add ``cancelled_at`` (when course staff cancelled the submission) to each assessment of the learner score response. It is ``null`` for any other state.
* Keep the "not attempted" and "cancelled" states in the learner score response when Show Results hides results, so the learner still gets the link to the assessment. Only scored and waiting results become hidden.
* Update the Auto Assessments table: a new overview text, the line "Goal: Score 75% or higher on each criterion below." under each assessment title, and a "Skill status" column (Demonstrated or Not Yet over the attempt date) in place of "Attempt date". The CSV is unchanged.
* Leave an assessment out of the learner score response while it is a capstone (its title has the word "capstone") the learner has not attempted.
* Add the learner score endpoint ``GET /api/edl/v1/learner-scores/<course_id>/`` (and ``.../<student_id>/`` for course staff) with one learner's auto and manual assessment results for the Progress page.
* Add an "Attempt date" column (for example "Oct 20, 2026", in the viewer's browser time zone) as the first column of every assessment in the Auto Assessments table and CSV.
* Add ``attempted`` and ``total`` (learners with a graded attempt, and all active enrollees, over the whole course) to each ``assessments`` item of the data JSON.
* Add a "Clear filters" button while a search is active, a "Showing X of Y learners" count line and a "No learners match" empty state.
* Allow Studio users to rerun courses they can edit when they have a course creation grant for the course's organization (EDLINTERNA-32).

Changed
=======

* In a course with no Muzzy Lane block, the learner score report lists an ORA block only when its title or its unit's title starts with ``ASSESS:``. The practice and self-assessment ORA blocks are left out. The staff tables are not affected.
* Leave the ORA blocks out of the learner score response in a course that has any Muzzy Lane (LTI consumer) block, because they are practice there. A course with no LTI block still reports its assessment ORA blocks as the manual group.
* Write the Attempt Date in the viewer's browser time zone, on screen and in the CSV. The browser sends its time zone as ``tz`` and an unknown or missing value falls back to UTC.
* Redesign the scores table: one toolbar row (search, assessment, Download CSV), no legend, lighter colours, plain headers without hyphenation, a learner column with a one-line email that shows in full on hover, and faint dividers between criteria with stronger ones between assessments.
* Show "No attempt yet" instead of "No score" in empty cells. A learner with no attempt in an assessment gets one merged cell across that assessment.
* Replace the Competency band in the table with the page heading "Auto Assessments for <course name>". The CSV keeps its Competency row.
* Show the attempted count in the assessment dropdown ("<name> (X of Y attempted)") and start on "All assessments".
* Write the date as "Oct 20, 2026" on screen and in the CSV (was MM/DD/YYYY).
* Write the status as "Not demonstrated" (sentence case) on screen and in the CSV, for example ``40% (Not demonstrated)``.
* Load the Inter font from Google Fonts. The table falls back to the system font if it is blocked.
* Add a Competency row (the course title) above the assessment name in the CSV. The CSV header is now three rows.
* Show the Auto Assessments tab only for courses with LTI blocks.
* Polish the scores table styling.
* Show percents with up to 2 decimals (half up) instead of whole numbers.
  Demonstrated is decided on the displayed value.
* Build the CSV from plain score values instead of model instances, and load the
  course tree once per request, to cut memory and time on large courses.

Fixed
=====

* CSV: also escape cells that start with a tab or carriage return.
* CI: put the repo root on pytest's path so ``test_settings`` is found.

0.1.1 – 2026-10-08
**********************************************

Added
=====

* Leave the overall ``grade`` line item out of the report, configurable through
  ``EDL_AUTO_ASSESSMENT_EXCLUDED_LABELS``.

0.1.0 – 2026-10-08
**********************************************

Added
=====

* First release on PyPI.
