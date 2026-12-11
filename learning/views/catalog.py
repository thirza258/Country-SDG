from __future__ import annotations

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.http import require_POST

from ..services import presentation, progress
from .common import get_course, page


def _course_row(course, summary):
    lessons = [lesson for module in course.modules.all() for lesson in module.lessons.all()]
    return {
        "course": course,
        "modules": len(course.modules.all()),
        "lessons": len(lessons),
        "minutes": sum(lesson.minutes for lesson in lessons) or course.est_minutes,
        "summary": summary,
        "percent": summary["percent"] if summary else 0,
    }


def catalog(request):
    courses = list(presentation.published_courses())
    summaries = progress.user_course_progress(request.user)
    rows = [_course_row(course, summaries.get(course.slug)) for course in courses]
    return page(request, "learning/catalog.html", {
        "courses": rows,
        "summary": {
            "started": sum(1 for row in rows if row["summary"]),
            "completed": sum(1 for row in rows if row["summary"] and row["summary"]["is_complete"]),
        },
    })


def course_detail(request, course_slug):
    course = get_course(request, course_slug)
    outline = presentation.course_outline(course, request.user)
    final_quiz = course.final_quiz

    # Anonymous learners keep their position in localStorage.  The template
    # exposes this data attribute so learning.js can offer "Continue" without a
    # round trip or a server-side identity.
    continue_lesson = outline["next_lesson"]
    continue_url = presentation.lesson_url(continue_lesson) if continue_lesson else ""
    if request.user.is_authenticated:
        summary = outline["summary"]
        if summary["final_unlocked"] and final_quiz and not summary["is_complete"]:
            continue_url = f"/learn/{course.slug}/assessment/"
    else:
        summary = {
            "enrollment": None,
            "completed": 0,
            "total": len(outline["lessons"]),
            "percent": 0,
            "is_complete": False,
            "final_unlocked": False,
            "final_passed": False,
            "final_score": None,
            "certificate": None,
        }
    return page(request, "learning/course.html", {
        "course": course,
        "outline": outline,
        "summary": summary,
        "final_quiz": final_quiz,
        "continue_url": continue_url,
        "is_authenticated_learner": request.user.is_authenticated,
        "related_goal": course.goal,
        "course_jsonld": presentation.course_json_ld(course, request),
    })


@login_required
@require_POST
def merge_progress(request):
    import json

    try:
        payload = json.loads(request.body or b"{}")
    except (TypeError, ValueError, json.JSONDecodeError):
        return JsonResponse({"ok": False, "error": "invalid_json"}, status=400)
    items = payload.get("items") or payload.get("progress") or []
    if not isinstance(items, list):
        return JsonResponse({"ok": False, "error": "items_must_be_a_list"}, status=400)
    result = progress.merge_anonymous_progress(request.user, items)
    return JsonResponse({"ok": True, **result})