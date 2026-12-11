"""Sitemap entries for published courses and lessons (FR-28)."""

from __future__ import annotations

from django.contrib.sitemaps import Sitemap
from django.urls import reverse

from .models import Course, Lesson


class LearningSitemap(Sitemap):
    limit = 50000

    def items(self):
        # The learning tables may not exist yet during a partial deploy, and
        # some legacy sitemap tests run without database access.  A sitemap
        # must never take the whole site down, so an unavailable catalogue
        # simply contributes no learning URLs.
        try:
            courses = list(Course.objects.filter(published=True))
            lessons = list(
                Lesson.objects.filter(
                    published=True, module__course__published=True
                ).select_related("module__course")
            )
        except Exception:
            return []

        rows = [("learning:catalog", None)]
        rows.extend(("learning:course", course.slug) for course in courses)
        rows.extend(
            (
                "learning:lesson",
                (
                    lesson.module.course.slug,
                    lesson.module.slug,
                    lesson.slug,
                ),
            )
            for lesson in lessons
        )
        return rows

    def location(self, item):
        name, value = item
        if value is None:
            return reverse(name)
        if isinstance(value, tuple):
            return reverse(name, args=list(value))
        return reverse(name, args=[value])

    def lastmod(self, item):
        name, value = item
        if name == "learning:course":
            return Course.objects.filter(slug=value).values_list("updated_at", flat=True).first()
        if name == "learning:lesson":
            course_slug, module_slug, lesson_slug = value
            return (
                Lesson.objects.filter(
                    module__course__slug=course_slug,
                    module__slug=module_slug,
                    slug=lesson_slug,
                )
                .values_list("updated_at", flat=True)
                .first()
            )
        return None

    def priority(self, item):
        name, _ = item
        if name == "learning:catalog":
            return 0.9
        if name == "learning:course":
            return 0.8
        return 0.7

    def changefreq(self, item):
        return "monthly"