"""
Test bootstrap.

The plugin imports edx-platform modules (``lti_consumer``, ``xmodule``,
``lms``, ``common.djangoapps.edxmako``) that only exist inside the LMS. When
they are absent (running the suite standalone) install minimal stubs so the
modules import and their logic can be exercised with monkeypatched
dependencies. In the platform test environment the real modules are present and
the stubs are never used.
"""

import sys
import types


def _stub(name, **attrs):
    module = types.ModuleType(name)
    for key, value in attrs.items():
        setattr(module, key, value)
    sys.modules[name] = module
    parent, _, child = name.rpartition(".")
    if parent and parent in sys.modules:
        setattr(sys.modules[parent], child, module)
    return module


def _install_platform_stubs():
    try:
        import lms.djangoapps.courseware.courses  # noqa: F401  pylint: disable=unused-import
        return
    except Exception:  # pylint: disable=broad-except
        pass

    for name in (
        "lms", "lms.djangoapps", "lms.djangoapps.courseware",
        "lms.djangoapps.course_home_api", "lms.djangoapps.course_blocks",
        "common", "common.djangoapps", "common.djangoapps.edxmako", "common.djangoapps.student",
        "openedx", "openedx.core", "openedx.core.djangoapps",
        "xmodule", "xmodule.modulestore",
    ):
        _stub(name)

    _stub(
        "lms.djangoapps.courseware.courses",
        get_course_with_access=lambda *args, **kwargs: None,
    )
    _stub("common.djangoapps.edxmako.paths", lookup_template=lambda namespace, name: None)
    _stub("openedx.core.constants", COURSE_ID_PATTERN=r"(?P<course_id>[^/+]+(/|\+)[^/+]+(/|\+)[^/?]+)")

    # Used by the learner score report. Tests replace them with monkeypatch.
    _stub("lms.djangoapps.courseware.access", has_access=lambda *args, **kwargs: False)
    _stub("lms.djangoapps.courseware.masquerade", setup_masquerade=lambda request, *a, **k: (None, request.user))
    _stub("lms.djangoapps.course_home_api.utils", get_course_or_403=lambda *args, **kwargs: None)
    _stub("lms.djangoapps.course_blocks.api", get_course_blocks=lambda *args, **kwargs: [])
    _stub("common.djangoapps.student.models", CourseEnrollment=_CourseEnrollment)
    _stub("openedx.core.djangoapps.waffle_utils", CourseWaffleFlag=_CourseWaffleFlag)
    _stub("xmodule.modulestore.django", modulestore=lambda: None)
    _stub("xmodule.graders", ShowCorrectness=_ShowCorrectness)


class _CourseEnrollment:
    """Stand-in for ``CourseEnrollment``: nobody is enrolled."""

    @classmethod
    def is_enrolled(cls, user, course_key):
        return False


class _CourseWaffleFlag:
    """Stand-in for ``CourseWaffleFlag``: off unless a test turns it on."""

    def __init__(self, name, module_name, log_prefix=""):
        self.name = name
        self.module_name = module_name
        self.log_prefix = log_prefix

    def is_enabled(self, course_key=None):
        return False


class _ShowCorrectness:
    """Copy of ``xmodule.graders.ShowCorrectness`` (Ulmo) so the Show Results rule is tested as the LMS runs it."""

    ALWAYS = "always"
    PAST_DUE = "past_due"
    NEVER = "never"
    NEVER_BUT_INCLUDE_GRADE = "never_but_include_grade"

    @classmethod
    def correctness_available(cls, show_correctness="", due_date=None, has_staff_access=False):
        from datetime import datetime, timezone  # pylint: disable=import-outside-toplevel

        if show_correctness in (cls.NEVER, cls.NEVER_BUT_INCLUDE_GRADE):
            return False
        if has_staff_access:
            return True
        if show_correctness == cls.PAST_DUE:
            return due_date is None or due_date < datetime.now(timezone.utc)
        return True


_install_platform_stubs()
