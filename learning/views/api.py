"""Public course API and authenticated learner-progress endpoints."""

from __future__ import annotations

import json
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse
from django.views.decorators.http import require_http_methods

from intelligence.views.common import api_error, json_response, rate_limit

from ..models import Course, Enrollment, Lesson, Progress
from ..services import certificates, presentation, progress

API_LIMIT = 120
API_WINDOW = 60


def api_endpoint(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if request.method == "OPTIONS":
            response = HttpResponse(status=204)
            response["Access-Control-Allow-Origin"] = "*"
            response["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
            response["Access-Control-Allow-Headers"] = "Content-Type"
            return response
        if not rate_limit(request, "learning-api", API_LIMIT, API_WINDOW):
            return api_error("Rate limit exceeded. Try again shortly.", status=429)
        return view(request, *args, **kwargs)

    return wrapper


def _published_courses():
    return Course.objects.filter(published=True).select_related("goal").order_by("order", "title")


def _lesson_payload(lesson):
    quiz = getattr(lesson, "quiz", None)
    return {
        "course": lesson.module.course.slug,
        "module": lesson.module.slug,
        "slug": lesson.slug,
        "title": lesson.localized_title,
        "minutes": lesson.minutes,
        "goal": lesson.goal.number if lesson.goal else None,
        "indicator": lesson.indicator.code if lesson.indicator else None,
        "url": f"/learn/{lesson.module.course.slug}/{lesson.module.slug}/{lesson.slug}/",
        "quiz": (
            {
                "title": quiz.title,
                "passing_score": quiz.passing_score,
                "questions": quiz.question_count,
            }
            if quiz
            else None
        ),
    }


def _course_payload(course, *, detail=False):
    payload = {
        "slug": course.slug,
        "title": course.localized_title,
        "description": course.localized_description,
        "level": course.level,
        "estimated_minutes": course.est_minutes,
        "goal": course.goal.number if course.goal else None,
        "modules": course.modules.count(),
        "lessons": course.total_lessons,
        "url": f"/learn/{course.slug}/",
    }
    if detail:
        payload["title_translations"] = course.title_translations
        payload["description_translations"] = course.description_translations
        payload["module_list"] = [
            {
                "slug": module.slug,
                "title": module.localized_title,
                "order": module.order,
                "lessons": [
                    _lesson_payload(lesson)
                    for lesson in module.lessons.filter(published=True).order_by("order", "title")
                ],
            }
            for module in course.modules.order_by("order", "title")
        ]
        final_quiz = course.final_quiz
        payload["final_assessment"] = (
            {
                "title": final_quiz.title,
                "passing_score": final_quiz.passing_score,
                "questions": final_quiz.question_count,
                "url": f"/learn/{course.slug}/assessment/",
            }
            if final_quiz
            else None
        )
    return payload


@api_endpoint
@require_http_methods(["GET"])
def courses_list(request):
    return json_response({
        "count": _published_courses().count(),
        "results": [_course_payload(course) for course in _published_courses()],
    })


@api_endpoint
@require_http_methods(["GET"])
def course_detail(request, course_slug):
    course = _published_courses().filter(slug=course_slug).first()
    if course is None:
        return api_error("Course not found", status=404)
    return json_response(_course_payload(course, detail=True))


@api_endpoint
@require_http_methods(["GET"])
def lesson_detail(request, course_slug, module_slug, lesson_slug):
    lesson = (
        Lesson.objects.filter(
            published=True,
            module__course__published=True,
            module__course__slug=course_slug,
            module__slug=module_slug,
            slug=lesson_slug,
        )
        .select_related("module__course", "goal", "indicator")
        .first()
    )
    if lesson is None:
        return api_error("Lesson not found", status=404)
    payload = _lesson_payload(lesson)
    payload["body_markdown"] = lesson.localized_body_md
    payload["body_html"] = presentation.rendered_lesson_body(lesson)
    return json_response(payload)


@api_endpoint
@require_http_methods(["GET"])
def certificate_verify(request, code):
    certificate = certificates.find_certificate(code)
    if certificate is None:
        return json_response({"valid": False, "error": "Certificate not found"}, status=404)
    return json_response({
        "valid": bool(certificate.is_valid),
        "uuid": str(certificate.uuid),
        "course": certificate.course_title,
        "learner": certificate.learner_name,
        "issued_at": certificate.issued_at.isoformat() if certificate.issued_at else None,
        "verification_url": f"/learn/verify/{certificate.uuid}/",
    })


def _enrollment_payload(enrollment):
    summary = progress.enrollment_summary(enrollment)
    return {
        "course": enrollment.course.slug,
        "course_title": enrollment.course.localized_title,
        "started_at": enrollment.started_at.isoformat(),
        "completed_at": enrollment.completed_at.isoformat() if enrollment.completed_at else None,
        "completed_lessons": summary["completed"],
        "total_lessons": summary["total"],
        "percent": summary["percent"],
        "final_score": enrollment.final_score,
        "final_passed": enrollment.final_passed,
        "certificate": (
            f"/learn/certificate/{summary['certificate'].uuid}/pdf/"
            if summary["certificate"]
            else None
        ),
        "lessons": [
            {
                "course": row.lesson.module.course.slug,
                "module": row.lesson.module.slug,
                "lesson": row.lesson.slug,
                "completed_at": row.completed_at.isoformat() if row.completed_at else None,
                "score": row.score,
            }
            for row in enrollment.progress_rows.exclude(completed_at=None).select_related(
                "lesson__module__course"
            )
        ],
    }


@api_endpoint
@login_required
@require_http_methods(["GET", "POST"])
def me_progress(request):
    if request.method == "GET":
        enrollments = Enrollment.objects.filter(user=request.user).select_related("course")
        return json_response(
            {"results": [_enrollment_payload(enrollment) for enrollment in enrollments]},
            public=False,
        )

    try:
        if request.content_type == "application/json":
            payload = json.loads(request.body or b"{}")
        else:
            payload = request.POST.dict()
    except (TypeError, ValueError, json.JSONDecodeError):
        return json_response({"error": "Invalid JSON body"}, status=400, public=False)

    completed = payload.get("completed", True)
    if str(completed).lower() in {"0", "false", "no"}:
        completed = False

    lesson = None
    if payload.get("lesson_id"):
        try:
            lesson = Lesson.objects.filter(
                pk=int(payload["lesson_id"]), published=True, module__course__published=True
            ).select_related("module__course").first()
        except (TypeError, ValueError):
            lesson = None
    if lesson is None and payload.get("course") and payload.get("lesson"):
        query = Lesson.objects.filter(
            published=True,
            module__course__published=True,
            module__course__slug=str(payload["course"]),
            slug=str(payload["lesson"]),
        )
        if payload.get("module"):
            query = query.filter(module__slug=str(payload["module"]))
        lesson = query.select_related("module__course").first()
    if lesson is None:
        return json_response({"error": "Unknown or unpublished lesson"}, status=404, public=False)

    enrollment = progress.get_enrollment(request.user, lesson.module.course, create=True)
    if completed:
        progress.mark_lesson_complete(request.user, lesson)
    else:
        Progress.objects.filter(enrollment=enrollment, lesson=lesson).delete()

    return json_response(
        {
            "ok": True,
            "course": lesson.module.course.slug,
            "lesson": lesson.slug,
            "completed": completed,
            "progress": _enrollment_payload(enrollment),
        },
        public=False,
    )