"""
Learner score report endpoint.

``GET /api/edl/v1/learner-scores/<course_id>/`` returns the signed-in learner's
own results. ``GET /api/edl/v1/learner-scores/<course_id>/<student_id>/`` is for
course staff opening a learner's Progress page. Anyone else asking for another
user's id gets 404, the same rule as the Progress API.
"""

from django.contrib.auth import get_user_model
from django.http import Http404
from opaque_keys import InvalidKeyError
from opaque_keys.edx.keys import CourseKey
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from common.djangoapps.student.models import CourseEnrollment
from lms.djangoapps.course_home_api.utils import get_course_or_403
from lms.djangoapps.courseware.access import has_access
from lms.djangoapps.courseware.masquerade import setup_masquerade
from xmodule.modulestore.django import modulestore

from . import service
from .toggles import learner_scores_enabled


def _authentication_classes():
    """Return the Progress API's authentication classes, falling back to DRF session auth outside the LMS."""
    classes = []
    try:
        from edx_rest_framework_extensions.auth.jwt.authentication import (  # pylint: disable=import-outside-toplevel
            JwtAuthentication,
        )
        classes.append(JwtAuthentication)
    except ImportError:
        pass
    try:
        from openedx.core.lib.api.authentication import (  # pylint: disable=import-outside-toplevel
            BearerAuthenticationAllowInactiveUser,
        )
        classes.append(BearerAuthenticationAllowInactiveUser)
    except ImportError:
        pass
    try:
        # pylint: disable-next=import-outside-toplevel
        from edx_rest_framework_extensions.auth.session.authentication import SessionAuthenticationAllowInactiveUser
        classes.append(SessionAuthenticationAllowInactiveUser)
    except ImportError:
        from rest_framework.authentication import SessionAuthentication  # pylint: disable=import-outside-toplevel
        classes.append(SessionAuthentication)
    return classes


class LearnerScoresView(APIView):
    """
    Return one learner's auto and manual assessment results for a course.

    **Responses**

    * 200: the results. ``{"enabled": false, "groups": []}`` when the
      ``edl_plugin.learner_scores`` course flag is off.
    * 401: not signed in.
    * 403: no access to the course, or not enrolled (course staff are exempt).
    * 404: bad or unknown course id, or another user's id without staff access.

    The user always comes from the session or token. Query parameters are
    ignored. "View this course as" a specific learner returns that learner's
    results. The response holds no name, username, email or class count.
    """

    authentication_classes = _authentication_classes()
    permission_classes = (IsAuthenticated,)

    def finalize_response(self, request, response, *args, **kwargs):
        """Prevent caching, including for error responses."""
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "no-store"
        return response

    @staticmethod
    def _resolve_student(request, course_key, student_id, is_staff):
        """
        Return ``(student, is_staff_view)``.

        Without ``student_id`` (or with the caller's own id) the student is the
        caller, or the learner staff are masquerading as. Another id needs staff
        access to the course, otherwise 404.
        """
        if student_id is not None:
            try:
                student_id = int(student_id)
            except ValueError as error:
                raise Http404 from error
            if student_id != request.user.id:
                if not is_staff:
                    raise Http404
                try:
                    return get_user_model().objects.get(id=student_id), True
                except get_user_model().DoesNotExist as error:
                    raise Http404 from error

        # The Progress API call on the same page resets the masquerade data, so it is not reset here.
        _masquerade, student = setup_masquerade(request, course_key, staff_access=is_staff)
        # False while staff view the course as a learner, because the masquerade is now set up.
        return student, bool(has_access(request.user, "staff", course_key))

    def get(self, request, course_id, student_id=None):
        """Return the results."""
        try:
            course_key = CourseKey.from_string(course_id)
        except InvalidKeyError as error:
            raise Http404 from error

        is_staff = bool(has_access(request.user, "staff", course_key))
        student, is_staff_view = self._resolve_student(request, course_key, student_id, is_staff)

        # 404 for an unknown course, 403 when the student may not load it.
        get_course_or_403(student, "load", course_key, check_if_enrolled=False)
        if not is_staff and not CourseEnrollment.is_enrolled(student, course_key):
            raise PermissionDenied("User not enrolled.")

        if not learner_scores_enabled(course_key):
            return Response({"enabled": False, "groups": []})

        course = modulestore().get_course(course_key, depth=None)
        if course is None:
            raise Http404
        return Response(service.build_payload(course, student, is_staff_view))
