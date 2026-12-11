"""Progress, enrolment and completion rules.

Registered learners have DB rows.  Anonymous learners keep a small JSON object
in ``localStorage``; the merge endpoint accepts that object and validates every
lesson against the published catalogue before anything is written, so a
crafted request cannot create progress for a draft lesson.
"""

from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from ..models import Course, Enrollment, Lesson, Progress


def get_enrollment(user, course, *, create=True):
    if not user or not user.is_authenticated:
        return None
    if create:
        enrollment, _ = Enrollment.objects.get_or_create(user=user, course=course)
        return enrollment
    return Enrollment.objects.filter(user=user, course=course).first()


def progress_map(enrollment):
    if enrollment is None:
        return {}
    return {
        row.lesson_id: row
        for row in enrollment.progress_rows.exclude(completed_at=None).select_related("lesson")
    }


def course_lessons(course):
    return Lesson.objects.filter(module__course=course, published=True)


def enrollment_summary(enrollment):
    if enrollment is None:
        return {
            "enrollment": None,
            "completed": 0,
            "total": 0,
            "percent": 0,
            "is_complete": False,
            "final_unlocked": False,
            "final_passed": False,
            "final_score": None,
            "certificate": None,
        }
    total = course_lessons(enrollment.course).count()
    completed = (
        enrollment.progress_rows.exclude(completed_at=None)
        .filter(lesson__published=True)
        .count()
    )
    final_unlocked = total > 0 and completed >= total
    return {
        "enrollment": enrollment,
        "completed": completed,
        "total": total,
        "percent": round(completed / total * 100) if total else 0,
        "is_complete": enrollment.completed_at is not None,
        "final_unlocked": final_unlocked,
        "final_passed": enrollment.final_passed,
        "final_score": enrollment.final_score,
        "certificate": getattr(enrollment, "certificate", None) if enrollment.completed_at else None,
    }


@transaction.atomic
def mark_lesson_complete(user, lesson, *, score=None):
    """Create the enrolment/progress rows if needed and return the summary."""
    enrollment = get_enrollment(user, lesson.module.course, create=True)
    progress, _ = Progress.objects.update_or_create(
        enrollment=enrollment,
        lesson=lesson,
        defaults={"completed_at": timezone.now(), "score": score},
    )
    maybe_complete_course(enrollment)
    return enrollment, progress


@transaction.atomic
def record_final_assessment(user, course, result):
    enrollment = get_enrollment(user, course, create=True)
    enrollment.final_attempted_at = timezone.now()
    enrollment.final_score = result["score"]
    enrollment.final_passed = result["passed"]
    enrollment.save(update_fields=["final_attempted_at", "final_score", "final_passed"])
    maybe_complete_course(enrollment)
    return enrollment


def course_is_ready(enrollment):
    if enrollment is None:
        return False
    summary = enrollment_summary(enrollment)
    if not summary["final_unlocked"]:
        return False
    final_quiz = enrollment.course.final_quiz
    if final_quiz is None:
        return True
    return enrollment.final_passed


@transaction.atomic
def maybe_complete_course(enrollment):
    """Mark completion once every lesson and the final assessment are done."""
    if enrollment is None or enrollment.completed_at is not None:
        return enrollment
    if not course_is_ready(enrollment):
        return enrollment
    enrollment.completed_at = timezone.now()
    enrollment.save(update_fields=["completed_at"])
    # Short courses can be completed without a certificate; only a course with
    # a final assessment issues one.  Generation must never block completion
    # (NFR-4): the row is created first and the PDF is retried on download.
    if enrollment.course.final_quiz is None:
        return enrollment
    from .certificates import issue_certificate

    try:
        issue_certificate(enrollment)
    except Exception:  # pragma: no cover - defensive; retried on download
        pass
    return enrollment


def merge_anonymous_progress(user, items):
    """Merge a list of anonymous progress items into a user's account.

    Each item accepts either ``lesson_id`` or the slug triple
    ``course``/``module``/``lesson``.  Unknown, unpublished and duplicate items
    are ignored.  Returns ``{"merged": n, "skipped": n, "courses": [...]}``.
    """
    merged = 0
    skipped = 0
    course_slugs = set()
    for item in items or []:
        lesson = None
        if not isinstance(item, dict):
            skipped += 1
            continue
        if item.get("lesson_id"):
            try:
                lesson = Lesson.objects.filter(
                    pk=int(item["lesson_id"]),
                    published=True,
                    module__course__published=True,
                ).select_related("module__course").first()
            except (TypeError, ValueError):
                lesson = None
        if lesson is None and item.get("course") and item.get("lesson"):
            query = Lesson.objects.filter(
                published=True,
                module__course__published=True,
                slug=str(item["lesson"]),
                module__course__slug=str(item["course"]),
            )
            if item.get("module"):
                query = query.filter(module__slug=str(item["module"]))
            lesson = query.select_related("module__course").first()
        if lesson is None:
            skipped += 1
            continue
        enrollment = get_enrollment(user, lesson.module.course, create=True)
        _, created = Progress.objects.get_or_create(
            enrollment=enrollment,
            lesson=lesson,
            defaults={"completed_at": timezone.now()},
        )
        if created:
            merged += 1
            course_slugs.add(lesson.module.course.slug)
        else:
            skipped += 1
        maybe_complete_course(enrollment)
    return {"merged": merged, "skipped": skipped, "courses": sorted(course_slugs)}


def user_course_progress(user):
    """A mapping of course slug -> summary, used by the catalogue."""
    if not user or not user.is_authenticated:
        return {}
    summaries = {}
    for enrollment in Enrollment.objects.filter(user=user).select_related("course"):
        summaries[enrollment.course.slug] = enrollment_summary(enrollment)
    return summaries