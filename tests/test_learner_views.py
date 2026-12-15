"""
Tests for the learner score endpoint: authentication, own data only, staff access,
masquerade, enrollment, the course flag and what the response may hold.

The platform access functions are replaced with fakes that follow the LMS rules
the view relies on: ``has_access`` denies staff access while the masquerade
says "view as learner", and ``setup_masquerade`` returns the specific learner.
"""

import json
from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model
from django.http import Http404
from django.urls import Resolver404, resolve
from rest_framework.exceptions import PermissionDenied
from rest_framework.test import APIRequestFactory, force_authenticate

from edl_plugin.learner_scores import service, views

COURSE_ID = "course-v1:EDL+CAA+2026"
UNKNOWN_COURSE_ID = "course-v1:EDL+Nope+2026"


@pytest.fixture
def lms(monkeypatch, db):
    """Fake LMS state. Tests change ``staff``, ``enrolled``, ``flag`` and ``masquerade_as``."""
    users = get_user_model().objects
    state = SimpleNamespace(
        learner=users.create(username="learner", email="learner@example.com", first_name="Lea"),
        other=users.create(username="other", email="other@example.com"),
        staff_user=users.create(username="staff", email="staff@example.com"),
        staff=set(), enrolled=set(), flag=True, masquerade_as=None, no_load=set(),
        payload_calls=[], store_calls=[],
    )
    state.staff.add(state.staff_user.id)
    state.enrolled.update({state.learner.id, state.other.id})

    def has_access(user, level, course_key):
        assert level == "staff"
        if getattr(user, "masquerade_settings", None) == "learner":
            return False
        return user.id in state.staff

    def setup_masquerade(request, course_key, staff_access=False, reset_masquerade_data=False):
        assert not reset_masquerade_data
        if not staff_access or state.masquerade_as is None:
            return None, request.user
        request.user.masquerade_settings = "learner"
        if state.masquerade_as == "generic":
            return SimpleNamespace(), request.user
        return SimpleNamespace(), state.masquerade_as

    def get_course_or_403(user, action, course_key, check_if_enrolled=True):
        assert action == "load" and not check_if_enrolled
        if str(course_key) == UNKNOWN_COURSE_ID:
            raise Http404
        if user.id in state.no_load:
            raise PermissionDenied("no access")

    def build_payload(course, student, is_staff_view):
        state.payload_calls.append((student.id, is_staff_view))
        return {"enabled": True, "course": {"id": COURSE_ID, "title": "Course"}, "threshold": 75,
                "groups": [], "for": student.id}

    def modulestore():
        return SimpleNamespace(get_course=lambda key, depth=None: state.store_calls.append(depth) or SimpleNamespace(
            id=key, display_name="Course"))

    monkeypatch.setattr(views, "has_access", has_access)
    monkeypatch.setattr(views, "setup_masquerade", setup_masquerade)
    monkeypatch.setattr(views, "get_course_or_403", get_course_or_403)
    monkeypatch.setattr(views.CourseEnrollment, "is_enrolled", classmethod(
        lambda cls, user, course_key: user.id in state.enrolled))
    monkeypatch.setattr(views, "learner_scores_enabled", lambda course_key: state.flag)
    monkeypatch.setattr(views, "modulestore", modulestore)
    monkeypatch.setattr(views.service, "build_payload", build_payload)
    return state


def _get(user, course_id=COURSE_ID, student_id=None, params=None):
    path = "/api/edl/v1/learner-scores/{}/".format(course_id)
    request = APIRequestFactory().get(path, params or {})
    if user is not None:
        force_authenticate(request, user=user)
    return views.LearnerScoresView.as_view()(request, course_id=course_id, student_id=student_id)


def _body(response):
    response.render()
    return json.loads(response.content)


# --- routing --------------------------------------------------------------------------

def test_urls_route_to_the_view():
    own = resolve("/api/edl/v1/learner-scores/{}/".format(COURSE_ID))
    other = resolve("/api/edl/v1/learner-scores/{}/42/".format(COURSE_ID))

    assert own.func.view_class is views.LearnerScoresView
    assert own.kwargs["course_id"] == COURSE_ID
    assert other.kwargs == {"course_id": COURSE_ID, "student_id": "42"}
    with pytest.raises(Resolver404):
        resolve("/api/edl/v1/learner-scores/{}/learner/".format(COURSE_ID))


# --- authentication and course access ------------------------------------------------------

class _TokenAuth:
    """An authenticator that finds no credentials and asks for a token, as JWT authentication does."""

    def authenticate(self, request):
        return None

    def authenticate_header(self, request):
        return 'JWT realm="api"'


def test_anonymous_gets_401(lms, monkeypatch):
    monkeypatch.setattr(views.LearnerScoresView, "authentication_classes", [_TokenAuth])

    response = _get(None)

    assert response.status_code == 401
    assert response["Cache-Control"] == "no-store"
    assert not lms.payload_calls


def test_bad_course_id_gets_404(lms):
    assert _get(lms.learner, course_id="not-a-course").status_code == 404


def test_unknown_course_gets_404(lms):
    assert _get(lms.learner, course_id=UNKNOWN_COURSE_ID).status_code == 404


def test_no_course_access_gets_403(lms):
    lms.no_load.add(lms.learner.id)

    assert _get(lms.learner).status_code == 403
    assert not lms.payload_calls


def test_not_enrolled_gets_403(lms):
    lms.enrolled.discard(lms.learner.id)

    response = _get(lms.learner)

    assert response.status_code == 403
    assert not lms.payload_calls


def test_staff_need_no_enrollment(lms):
    assert _get(lms.staff_user).status_code == 200
    assert lms.payload_calls == [(lms.staff_user.id, True)]


# --- own data only --------------------------------------------------------------------------

def test_learner_gets_own_data(lms):
    response = _get(lms.learner)

    assert response.status_code == 200
    assert response["Cache-Control"] == "no-store"
    assert _body(response)["for"] == lms.learner.id
    assert lms.payload_calls == [(lms.learner.id, False)]
    assert lms.store_calls == [None]


def test_learner_with_own_id_gets_own_data(lms):
    response = _get(lms.learner, student_id=str(lms.learner.id))

    assert response.status_code == 200
    assert lms.payload_calls == [(lms.learner.id, False)]


def test_learner_never_gets_another_learners_data(lms):
    assert _get(lms.learner, student_id=str(lms.other.id)).status_code == 404
    assert _get(lms.learner, student_id="999999").status_code == 404
    assert _get(lms.learner, student_id="abc").status_code == 404
    assert not lms.payload_calls


def test_query_parameters_change_nothing(lms):
    params = {"user": lms.other.id, "username": "other", "student_id": lms.other.id, "user_id": lms.other.id}

    response = _get(lms.learner, params=params)

    assert response.status_code == 200
    assert lms.payload_calls == [(lms.learner.id, False)]


def test_masquerade_is_ignored_for_learners(lms):
    lms.masquerade_as = lms.other

    _get(lms.learner)

    assert lms.payload_calls == [(lms.learner.id, False)]


# --- staff --------------------------------------------------------------------------------------

def test_staff_with_student_id_gets_that_learner(lms):
    response = _get(lms.staff_user, student_id=str(lms.learner.id))

    assert response.status_code == 200
    assert lms.payload_calls == [(lms.learner.id, True)]


def test_staff_with_unknown_student_id_gets_404(lms):
    assert _get(lms.staff_user, student_id="999999").status_code == 404


def test_staff_viewing_as_a_specific_learner_gets_that_learner(lms):
    lms.masquerade_as = lms.learner

    response = _get(lms.staff_user)

    assert response.status_code == 200
    assert lms.payload_calls == [(lms.learner.id, False)]


def test_staff_viewing_as_generic_learner_gets_own_data_as_a_learner(lms):
    lms.masquerade_as = "generic"

    _get(lms.staff_user)

    assert lms.payload_calls == [(lms.staff_user.id, False)]


# --- course flag ---------------------------------------------------------------------------------

def test_flag_off_returns_disabled_without_reading_scores(lms):
    lms.flag = False

    response = _get(lms.learner)

    assert response.status_code == 200
    assert _body(response) == {"enabled": False, "groups": []}
    assert not lms.payload_calls
    assert not lms.store_calls


def test_flag_is_checked_after_access(lms):
    lms.flag = False
    lms.enrolled.discard(lms.learner.id)

    assert _get(lms.learner).status_code == 403


def test_course_missing_from_modulestore_gets_404(lms, monkeypatch):
    monkeypatch.setattr(views, "modulestore", lambda: SimpleNamespace(get_course=lambda key, depth=None: None))

    assert _get(lms.learner).status_code == 404


def test_toggle_reads_the_course_flag(monkeypatch):
    from edl_plugin.learner_scores import toggles  # pylint: disable=import-outside-toplevel

    assert toggles.LEARNER_SCORES.name == "edl_plugin.learner_scores"
    assert toggles.learner_scores_enabled(COURSE_ID) is False
    monkeypatch.setattr(toggles.LEARNER_SCORES, "is_enabled", lambda course_key=None: course_key == COURSE_ID)
    assert toggles.learner_scores_enabled(COURSE_ID) is True


# --- response content ----------------------------------------------------------------------------

def test_response_holds_no_personal_data_or_class_counts(lms, monkeypatch, settings):
    """Run the real payload builder for one auto and one manual assessment and scan the JSON."""
    settings.EDL_AUTO_ASSESSMENT_THRESHOLD = 75
    settings.LMS_ROOT_URL = "https://lms.example.org"
    monkeypatch.undo()  # drop the fake build_payload, then patch the platform again without it
    lms_again = lms
    monkeypatch.setattr(views, "has_access", lambda user, level, key: False)
    monkeypatch.setattr(views, "setup_masquerade", lambda request, key, staff_access=False: (None, request.user))
    monkeypatch.setattr(views, "get_course_or_403", lambda *a, **k: None)
    monkeypatch.setattr(views.CourseEnrollment, "is_enrolled", classmethod(lambda cls, user, key: True))
    monkeypatch.setattr(views, "learner_scores_enabled", lambda key: True)

    def block(category, location, name, **fields):
        return SimpleNamespace(category=category, location=location, display_name=name,
                               get_children=lambda: [], **fields)

    auto = block("lti_consumer", "a1", "Auto", has_score=True, lti_version="lti_1p3")
    manual = block("openassessment", "m1", "Manual")
    sequential = SimpleNamespace(category="sequential", location="s1", display_name="Listen",
                                 get_children=lambda: [auto, manual])
    course = SimpleNamespace(category="course", location="root", display_name="Course", id=COURSE_ID,
                             get_children=lambda: [sequential])
    monkeypatch.setattr(views, "modulestore", lambda: SimpleNamespace(get_course=lambda key, depth=None: course))
    monkeypatch.setattr(service, "visible_block_ids", lambda student, key: {"a1", "m1"})
    monkeypatch.setattr(service, "reverse", lambda name, kwargs: "/jump/" + kwargs["location"])
    monkeypatch.setattr(service.auto_data, "get_columns", lambda key, course=None: [
        {"competency": "Course", "block_id": "a1", "assessment": "Auto", "criterion": "C1", "line_item_ids": [1]},
    ])
    monkeypatch.setattr(service.auto_data, "get_cells", lambda columns, users, threshold, external_ids=None: (
        {users[0].id: [{"percent": 80, "status": "demonstrated"}]}, {users[0].id: {}},
    ))
    monkeypatch.setattr(service.auto_data, "get_pending_blocks", lambda columns, user, external_ids=None: set())
    monkeypatch.setattr(service.auto_data, "external_ids_for", lambda users: {})
    ora = SimpleNamespace(get_learner_assessments=lambda course, user, allowed, threshold: [
        {"block_id": "m1", "state": "not_attempted", "submitted_at": None, "scored_at": None,
         "criteria": [{"title": "Paraphrasing", "description": "", "demonstrated": None}]},
    ])
    monkeypatch.setattr(service, "_ora_learner", lambda: ora)

    response = _get(lms_again.learner)
    text = json.dumps(_body(response))

    assert response.status_code == 200
    assert [g["kind"] for g in _body(response)["groups"]] == ["auto", "manual"]
    for secret in ("learner", "@example.com", "Lea", "username", "email", "\"attempted\"", "\"total\""):
        assert secret not in text
