"""Presentation helpers shared by the learning views and templates."""

from __future__ import annotations

import json

from django.core.cache import cache
from django.db.models import Prefetch
from django.urls import reverse

from ..i18n import current_language
from ..markdown import render_markdown
from ..models import Course, Lesson, Module
from . import progress


def published_courses():
    return (
        Course.objects.filter(published=True)
        .select_related("goal")
        .prefetch_related(
            Prefetch(
                "modules",
                queryset=Module.objects.order_by("order", "title").prefetch_related(
                    Prefetch(
                        "lessons",
                        queryset=Lesson.objects.filter(published=True).order_by("order", "title"),
                    )
                ),
            )
        )
        .order_by("order", "title")
    )


def published_lessons():
    return Lesson.objects.filter(published=True, module__course__published=True).select_related(
        "module__course", "goal", "indicator"
    )


def rendered_lesson_body(lesson):
    """Render a lesson body once per edition and language."""
    language = current_language()
    key = f"learning:body:{lesson.pk}:{lesson.updated_at.timestamp()}:{language}"
    html = cache.get(key)
    if html is None:
        html = render_markdown(lesson.localized_body_md)
        cache.set(key, html, 60 * 60 * 6)
    return html


def course_lesson_list(course):
    return list(
        Lesson.objects.filter(
            module__course=course, published=True
        )
        .select_related("module")
        .order_by("module__order", "order", "title")
    )


def course_outline(course, user=None):
    """Modules with published lessons, progress marks and the resume target."""
    lessons = course_lesson_list(course)
    completed_ids = set()
    summary = None
    enrollment = progress.get_enrollment(user, course, create=False) if user and user.is_authenticated else None
    if enrollment:
        completed_ids = {
            row.lesson_id
            for row in enrollment.progress_rows.exclude(completed_at=None)
        }
        summary = progress.enrollment_summary(enrollment)
    else:
        summary = progress.enrollment_summary(None)

    modules = []
    current_module = None
    for lesson in lessons:
        if current_module is None or current_module["module"].pk != lesson.module_id:
            current_module = {"module": lesson.module, "lessons": []}
            modules.append(current_module)
        current_module["lessons"].append(
            {
                "lesson": lesson,
                "completed": lesson.pk in completed_ids,
            }
        )

    next_lesson = next((lesson for lesson in lessons if lesson.pk not in completed_ids), None)
    if next_lesson is None and lessons:
        next_lesson = lessons[-1]
    return {
        "modules": modules,
        "lessons": lessons,
        "completed_ids": completed_ids,
        "summary": summary,
        "next_lesson": next_lesson,
        "total_minutes": sum(lesson.minutes for lesson in lessons),
    }


def adjacent_lessons(course, lesson):
    lessons = course_lesson_list(course)
    previous_lesson = None
    next_lesson = None
    for index, candidate in enumerate(lessons):
        if candidate.pk == lesson.pk:
            previous_lesson = lessons[index - 1] if index > 0 else None
            next_lesson = lessons[index + 1] if index + 1 < len(lessons) else None
            break
    return previous_lesson, next_lesson


def lesson_url(lesson):
    return reverse(
        "learning:lesson",
        kwargs={
            "course_slug": lesson.module.course.slug,
            "module_slug": lesson.module.slug,
            "lesson_slug": lesson.slug,
        },
    )


def related_lessons_for_goal(goal_number, limit=3):
    """Published lessons that reference a goal, for the goal page card."""
    return list(
        Lesson.objects.filter(
            published=True,
            module__course__published=True,
            goal__number=goal_number,
        )
        .select_related("module__course", "goal")
        .order_by("module__course__order", "module__order", "order")[:limit]
    )


def _json_ld(payload):
    """Serialise JSON-LD and prevent a ``</script>`` sequence ending the tag."""
    return json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")


def course_json_ld(course, request):
    from ..i18n import current_language

    url = request.build_absolute_uri(reverse("learning:course", args=[course.slug]))
    payload = {
        "@context": "https://schema.org",
        "@type": "Course",
        "name": course.localized_title,
        "description": course.localized_description,
        "url": url,
        "inLanguage": current_language(),
        "isAccessibleForFree": True,
        "provider": {
            "@type": "Organization",
            "name": "Country-SDG",
            "url": request.build_absolute_uri("/"),
        },
        "hasCourseInstance": {
            "@type": "CourseInstance",
            "courseMode": "online",
            "courseWorkload": f"PT{course.total_minutes}M",
        },
    }
    if course.goal:
        payload["about"] = {
            "@type": "Thing",
            "name": f"SDG {course.goal.number}: {course.goal.title}",
        }
    return _json_ld(payload)


def lesson_json_ld(lesson, request):
    from ..i18n import current_language

    course = lesson.module.course
    url = request.build_absolute_uri(lesson_url(lesson))
    description = " ".join(lesson.localized_body_md.split())[:300]
    payload = {
        "@context": "https://schema.org",
        "@type": "LearningResource",
        "name": lesson.localized_title,
        "description": description,
        "url": url,
        "learningResourceType": "Lesson",
        "inLanguage": current_language(),
        "isAccessibleForFree": True,
        "timeRequired": f"PT{lesson.minutes}M",
        "isPartOf": {
            "@type": "Course",
            "name": course.localized_title,
            "url": request.build_absolute_uri(reverse("learning:course", args=[course.slug])),
        },
    }
    if lesson.goal:
        payload["about"] = {
            "@type": "Thing",
            "name": f"SDG {lesson.goal.number}: {lesson.goal.title}",
        }
    if lesson.indicator:
        payload["about"] = {
            "@type": "DefinedTerm",
            "name": lesson.indicator.name,
            "identifier": lesson.indicator.code,
        }
    return _json_ld(payload)