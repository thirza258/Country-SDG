from __future__ import annotations

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import redirect
from django.views.decorators.http import require_POST

from intelligence.views.common import rate_limit

from ..i18n import current_language, translate
from ..models import Progress
from ..services import certificates, grading, presentation, progress
from .common import get_course, get_lesson, is_staff, page


def _wants_json(request):
    if request.headers.get("x-requested-with") == "XMLHttpRequest":
        return True
    accept = request.headers.get("accept", "")
    return "application/json" in accept


def _lesson_state(request, course, lesson):
    enrollment = (
        progress.get_enrollment(request.user, course, create=False)
        if request.user.is_authenticated
        else None
    )
    is_complete = bool(
        enrollment
        and enrollment.progress_rows.filter(lesson=lesson, completed_at__isnull=False).exists()
    )
    previous_lesson, next_lesson = presentation.adjacent_lessons(course, lesson)
    return {
        "enrollment": enrollment,
        "is_complete": is_complete,
        "previous_lesson": previous_lesson,
        "next_lesson": next_lesson,
        "summary": progress.enrollment_summary(enrollment),
    }


def lesson_detail(request, course_slug, module_slug, lesson_slug):
    lesson = get_lesson(request, course_slug, module_slug, lesson_slug)
    course = lesson.module.course
    quiz = getattr(lesson, "quiz", None)
    quiz_result = None
    state = _lesson_state(request, course, lesson)

    if request.method == "POST":
        action = request.POST.get("action") or ""
        if action == "complete":
            if request.user.is_authenticated:
                progress.mark_lesson_complete(request.user, lesson)
                state = _lesson_state(request, course, lesson)
                if _wants_json(request):
                    summary = state["summary"]
                    return JsonResponse({
                        "ok": True,
                        "saved": True,
                        "lesson_complete": True,
                        "completed": summary["completed"],
                        "total": summary["total"],
                        "percent": summary["percent"],
                        "course_complete": summary["is_complete"],
                    })
                messages.success(request, translate("Lesson complete"))
                return redirect(
                    "learning:lesson",
                    course_slug=course.slug,
                    module_slug=lesson.module.slug,
                    lesson_slug=lesson.slug,
                )
            if _wants_json(request):
                return JsonResponse({"ok": True, "saved": False, "anonymous": True})
            messages.info(request, translate("Sign in to save progress and earn a certificate."))
            return redirect(
                "learning:lesson",
                course_slug=course.slug,
                module_slug=lesson.module.slug,
                lesson_slug=lesson.slug,
            )
        if action == "quiz" and quiz and not quiz.is_final:
            if not rate_limit(request, "learning-quiz", 30, 60):
                return HttpResponse(
                    translate("Too many requests. Try again shortly."),
                    status=429,
                    content_type="text/plain; charset=utf-8",
                )
            quiz_result = grading.grade_quiz(quiz, grading.answers_from_post(request.POST))
            if request.user.is_authenticated and state["enrollment"]:
                Progress.objects.filter(
                    enrollment=state["enrollment"], lesson=lesson
                ).update(score=quiz_result["score"])

    course = lesson.module.course
    return page(request, "learning/lesson.html", {
        "course": course,
        "module": lesson.module,
        "lesson": lesson,
        "body_html": presentation.rendered_lesson_body(lesson),
        "quiz": quiz,
        "quiz_result": quiz_result,
        "is_complete": state["is_complete"],
        "previous_lesson": state["previous_lesson"],
        "next_lesson": state["next_lesson"],
        "summary": state["summary"],
        "related_goal": lesson.goal,
        "related_indicator": lesson.indicator,
        "is_draft_preview": not lesson.published and is_staff(request),
        "is_authenticated_learner": request.user.is_authenticated,
        "lesson_jsonld": presentation.lesson_json_ld(lesson, request),
        "body_translation_missing": (
            current_language() != "en"
            and current_language() not in (lesson.body_translations or {})
        ),
    })


@login_required
@require_POST
def lesson_complete(request, course_slug, module_slug, lesson_slug):
    lesson = get_lesson(request, course_slug, module_slug, lesson_slug)
    _, row = progress.mark_lesson_complete(request.user, lesson)
    summary = progress.enrollment_summary(row.enrollment)
    return JsonResponse({
        "ok": True,
        "saved": True,
        "completed": summary["completed"],
        "total": summary["total"],
        "percent": summary["percent"],
        "course_complete": summary["is_complete"],
        "certificate_url": (
            f"/learn/certificate/{summary['certificate'].uuid}/pdf/"
            if summary["certificate"]
            else None
        ),
    })


def final_assessment(request, course_slug):
    course = get_course(request, course_slug)
    quiz = course.final_quiz
    if quiz is None:
        raise Http404("This course has no final assessment")

    staff = is_staff(request)
    enrollment = (
        progress.get_enrollment(request.user, course, create=False)
        if request.user.is_authenticated
        else None
    )
    summary = progress.enrollment_summary(enrollment)
    anonymous = not request.user.is_authenticated
    locked = bool(request.user.is_authenticated and not staff and not summary["final_unlocked"])
    result = None
    certificate = None

    if request.method == "POST":
        if locked:
            return page(request, "learning/assessment.html", {
                "course": course,
                "quiz": quiz,
                "locked": True,
                "anonymous": anonymous,
                "summary": summary,
                "result": None,
                "certificate": None,
            }, status=403)
        if not rate_limit(request, "learning-assessment", 20, 60):
            return HttpResponse(
                translate("Too many requests. Try again shortly."),
                status=429,
                content_type="text/plain; charset=utf-8",
            )
        result = grading.grade_quiz(quiz, grading.answers_from_post(request.POST))
        if request.user.is_authenticated and not staff:
            enrollment = progress.record_final_assessment(request.user, course, result)
            summary = progress.enrollment_summary(enrollment)
            certificate = summary["certificate"]
            if result["passed"] and summary["is_complete"] and certificate is None:
                try:
                    certificate = certificates.issue_certificate(enrollment)
                except Exception:
                    certificate = None
            if result["passed"]:
                messages.success(request, translate("Passed"))

    return page(request, "learning/assessment.html", {
        "course": course,
        "quiz": quiz,
        "locked": locked,
        "anonymous": anonymous,
        "summary": summary,
        "result": result,
        "certificate": certificate,
        "is_staff_preview": staff,
    })