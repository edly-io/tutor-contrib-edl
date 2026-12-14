"""Course flag for the learner score report."""

from openedx.core.djangoapps.waffle_utils import CourseWaffleFlag

# .. toggle_name: edl_plugin.learner_scores
# .. toggle_implementation: CourseWaffleFlag
# .. toggle_default: False
# .. toggle_description: Shows the learner score report (auto and manual assessment criteria) on the
#   Progress page of the course. Turn it on per course or per organization with a waffle flag course or
#   org override in Django admin. While it is off, the learner scores endpoint returns ``enabled: false``.
# .. toggle_use_cases: opt_in
# .. toggle_creation_date: 2026-12-14
LEARNER_SCORES = CourseWaffleFlag("edl_plugin.learner_scores", __name__)


def learner_scores_enabled(course_key):
    """Return whether the learner score report is turned on for the course."""
    return LEARNER_SCORES.is_enabled(course_key)
