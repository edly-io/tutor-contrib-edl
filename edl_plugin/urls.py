"""LMS URL routing for the auto assessment scores report and the learner score report (mounted at the site root)."""

from django.urls import re_path

from openedx.core.constants import COURSE_ID_PATTERN

from edl_plugin.auto_assessment_scores import views
from edl_plugin.learner_scores.views import LearnerScoresView

app_name = "edl_plugin"

urlpatterns = [
    re_path(
        r"^courses/{course_id}/instructor/auto_assessments/csv$".format(course_id=COURSE_ID_PATTERN),
        views.auto_assessment_scores_csv,
        name="auto_assessment_scores_csv",
    ),
    re_path(
        r"^courses/{course_id}/instructor/auto_assessments/data$".format(course_id=COURSE_ID_PATTERN),
        views.auto_assessment_scores_data,
        name="auto_assessment_scores_data",
    ),
    re_path(
        r"^api/edl/v1/learner-scores/{course_id}/$".format(course_id=COURSE_ID_PATTERN),
        LearnerScoresView.as_view(),
        name="learner_scores",
    ),
    re_path(
        r"^api/edl/v1/learner-scores/{course_id}/(?P<student_id>\d+)/$".format(course_id=COURSE_ID_PATTERN),
        LearnerScoresView.as_view(),
        name="learner_scores_for_student",
    ),
]
