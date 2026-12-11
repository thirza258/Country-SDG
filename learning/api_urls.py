from django.urls import path

from .views import api

urlpatterns = [
    path("api/v1/courses/", api.courses_list, name="api_courses"),
    path("api/v1/courses/<slug:course_slug>/", api.course_detail, name="api_course"),
    path(
        "api/v1/lessons/<slug:course_slug>/<slug:module_slug>/<slug:lesson_slug>/",
        api.lesson_detail,
        name="api_lesson",
    ),
    path(
        "api/v1/certificates/<uuid:code>/verify/",
        api.certificate_verify,
        name="api_certificate_verify",
    ),
    path("api/v1/me/progress/", api.me_progress, name="api_me_progress"),
]