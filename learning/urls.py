from django.urls import path

from .views import accounts, catalog, certificates, lessons

app_name = "learning"

urlpatterns = [
    # Catalog and authenticated actions
    path("learn/", catalog.catalog, name="catalog"),
    path("learn/progress/merge/", catalog.merge_progress, name="merge_progress"),
    path(
        "learn/certificate/<uuid:code>/pdf/",
        certificates.certificate_download,
        name="certificate_download",
    ),
    path("learn/verify/<uuid:code>/", certificates.certificate_verify, name="certificate_verify"),

    # Account flows.  The admin remains at /admin/; these are learner-facing.
    path("accounts/login/", accounts.signin, name="signin"),
    path("accounts/signup/", accounts.signup, name="signup"),
    path("accounts/logout/", accounts.signout, name="signout"),

    # Course delivery.  More specific two-segment routes come before the
    # course detail route.
    path(
        "learn/<slug:course_slug>/assessment/",
        lessons.final_assessment,
        name="assessment",
    ),
    path(
        "learn/<slug:course_slug>/<slug:module_slug>/<slug:lesson_slug>/complete/",
        lessons.lesson_complete,
        name="lesson_complete",
    ),
    path(
        "learn/<slug:course_slug>/<slug:module_slug>/<slug:lesson_slug>/",
        lessons.lesson_detail,
        name="lesson",
    ),
    path("learn/<slug:course_slug>/", catalog.course_detail, name="course"),
]