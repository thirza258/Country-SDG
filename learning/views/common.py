from __future__ import annotations

from django.http import Http404
from django.shortcuts import render as django_render

from ..i18n import LANGUAGES, current_language
from ..models import Course, Lesson


def page(request, template, context=None, status=200):
    payload = {
        "active": "learn",
        "learning_languages": LANGUAGES,
        "learning_language": current_language(),
    }
    payload.update(context or {})
    return django_render(request, template, payload, status=status)


def is_staff(request):
    return bool(request.user.is_authenticated and request.user.is_staff)


def get_course(request, slug):
    query = Course.objects.select_related("goal")
    if not is_staff(request):
        query = query.filter(published=True)
    try:
        return query.get(slug=slug)
    except Course.DoesNotExist as exc:
        raise Http404("Course not found") from exc


def get_lesson(request, course_slug, module_slug, lesson_slug):
    query = Lesson.objects.select_related(
        "module__course", "module__course__goal", "goal", "indicator"
    )
    if not is_staff(request):
        query = query.filter(
            published=True, module__course__published=True
        )
    try:
        return query.get(
            slug=lesson_slug,
            module__slug=module_slug,
            module__course__slug=course_slug,
        )
    except Lesson.DoesNotExist as exc:
        raise Http404("Lesson not found") from exc