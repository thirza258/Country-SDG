"""Native learning layer for Country-SDG.

The models are deliberately small: a course is an ordered collection of
modules and lessons, a lesson may carry one quiz, and a registered learner has
one enrolment per course with a progress row per completed lesson.  Course
content itself lives in Markdown files under ``learning/content`` and is loaded
by ``python manage.py seed_courses``; the database rows are the indexed,
queryable projection of that content.

Translations are stored as JSON maps on the content rows.  ``en`` is always the
source language and the four additional locales (id, es, pt and fr) fall back
to English when a translation is missing, so a partially translated course is
still usable.
"""

from __future__ import annotations

import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils.translation import get_language

# The locales the learning layer ships with.  English is the source language.
SUPPORTED_LANGUAGES = ("en", "id", "es", "pt", "fr")


def localized(mapping, default="", language=None):
    """Return the translation for the active language, falling back to English.

    ``mapping`` is the JSON translation map stored on the model.  A missing or
    empty value always falls back to the source text rather than to a blank
    string, which keeps the pages readable while translations are in progress.
    """
    if not mapping:
        return default
    code = (language or get_language() or "en").split("-")[0].lower()
    value = mapping.get(code)
    if value:
        return value
    if code != "en":
        value = mapping.get("en")
        if value:
            return value
    return default


class Course(models.Model):
    LEVELS = [
        ("beginner", "Beginner"),
        ("intermediate", "Intermediate"),
        ("advanced", "Advanced"),
    ]

    slug = models.SlugField(max_length=120, unique=True)
    title = models.CharField(max_length=250)
    description = models.TextField(blank=True)
    goal = models.ForeignKey(
        "intelligence.SDGGoal",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="learning_courses",
    )
    level = models.CharField(max_length=20, choices=LEVELS, default="beginner")
    est_minutes = models.PositiveIntegerField(default=0)
    order = models.PositiveIntegerField(default=0)
    published = models.BooleanField(default=False, db_index=True)
    source_path = models.CharField(max_length=500, blank=True)
    title_translations = models.JSONField(default=dict, blank=True)
    description_translations = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["order", "title"]

    def __str__(self):
        return self.title

    @property
    def localized_title(self):
        return localized(self.title_translations, self.title)

    @property
    def localized_description(self):
        return localized(self.description_translations, self.description)

    @property
    def total_lessons(self):
        return Lesson.objects.filter(module__course=self, published=True).count()

    @property
    def total_minutes(self):
        if self.est_minutes:
            return self.est_minutes
        return (
            Lesson.objects.filter(module__course=self, published=True).aggregate(
                total=models.Sum("minutes")
            )["total"]
            or 0
        )

    @property
    def final_quiz(self):
        return self.quizzes.filter(is_final=True).first()


class Module(models.Model):
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="modules")
    slug = models.SlugField(max_length=120)
    title = models.CharField(max_length=250)
    order = models.PositiveIntegerField(default=0)
    source_path = models.CharField(max_length=500, blank=True)
    title_translations = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["order", "title"]
        constraints = [
            models.UniqueConstraint(fields=["course", "slug"], name="unique_module_slug"),
        ]

    def __str__(self):
        return f"{self.course.title} — {self.title}"

    @property
    def localized_title(self):
        return localized(self.title_translations, self.title)


class Lesson(models.Model):
    module = models.ForeignKey(Module, on_delete=models.CASCADE, related_name="lessons")
    slug = models.SlugField(max_length=120)
    title = models.CharField(max_length=250)
    order = models.PositiveIntegerField(default=0)
    minutes = models.PositiveIntegerField(default=5)
    body_md = models.TextField(blank=True)
    goal = models.ForeignKey(
        "intelligence.SDGGoal",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="learning_lessons",
    )
    indicator = models.ForeignKey(
        "intelligence.Indicator",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="learning_lessons",
    )
    published = models.BooleanField(default=False, db_index=True)
    source_path = models.CharField(max_length=500, blank=True)
    front_matter = models.JSONField(default=dict, blank=True)
    title_translations = models.JSONField(default=dict, blank=True)
    body_translations = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["order", "title"]
        constraints = [
            models.UniqueConstraint(
                fields=["module", "slug"], name="unique_lesson_slug"
            ),
        ]

    def __str__(self):
        return self.title

    @property
    def course(self):
        return self.module.course

    @property
    def localized_title(self):
        return localized(self.title_translations, self.title)

    @property
    def localized_body_md(self):
        return localized(self.body_translations, self.body_md)

    @property
    def is_draft(self):
        return not self.published


class Quiz(models.Model):
    lesson = models.OneToOneField(
        Lesson,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="quiz",
    )
    course = models.ForeignKey(
        Course, on_delete=models.CASCADE, null=True, blank=True, related_name="quizzes"
    )
    slug = models.SlugField(max_length=120, blank=True)
    title = models.CharField(max_length=250, blank=True)
    description = models.TextField(blank=True)
    passing_score = models.PositiveSmallIntegerField(default=70)
    is_final = models.BooleanField(default=False)
    source_path = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ["course", "lesson"]
        constraints = [
            models.UniqueConstraint(
                fields=["course"],
                condition=models.Q(is_final=True),
                name="unique_final_quiz_per_course",
            ),
        ]

    def __str__(self):
        if self.is_final and self.course:
            return f"Final assessment — {self.course.title}"
        if self.lesson:
            return f"Quiz — {self.lesson.title}"
        return self.title or "Quiz"

    @property
    def question_count(self):
        return self.questions.count()

    def clean(self):
        if self.lesson and self.course:
            raise ValidationError("A quiz belongs to a lesson or a course, not both.")
        if self.lesson is None and self.course is None:
            raise ValidationError("A quiz must belong to a lesson or a course.")
        if self.is_final and self.course is None:
            raise ValidationError("Only a course final assessment can be final.")
        if self.lesson and self.is_final:
            raise ValidationError("A lesson quiz cannot be marked as a final assessment.")


class Question(models.Model):
    TYPES = [
        ("mcq", "Multiple choice"),
        ("truefalse", "True or false"),
    ]

    quiz = models.ForeignKey(Quiz, on_delete=models.CASCADE, related_name="questions")
    order = models.PositiveIntegerField(default=0)
    text = models.TextField()
    type = models.CharField(max_length=20, choices=TYPES, default="mcq")
    options_json = models.JSONField(default=list, blank=True)
    correct_index = models.PositiveSmallIntegerField(default=0)
    explanation = models.TextField(blank=True)

    class Meta:
        ordering = ["order", "id"]

    def __str__(self):
        return self.text[:80]

    @property
    def options(self):
        return list(self.options_json or [])

    def is_correct(self, answer):
        try:
            return int(answer) == int(self.correct_index)
        except (TypeError, ValueError):
            return False

    def clean(self):
        options = self.options
        if len(options) < 2:
            raise ValidationError("A question needs at least two options.")
        if not 0 <= self.correct_index < len(options):
            raise ValidationError("correct_index must point at one of the options.")
        if self.type == "truefalse" and len(options) != 2:
            raise ValidationError("A true/false question must have exactly two options.")


class Enrollment(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="sdg_enrollments"
    )
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="enrollments")
    started_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    final_attempted_at = models.DateTimeField(null=True, blank=True)
    final_score = models.PositiveSmallIntegerField(null=True, blank=True)
    final_passed = models.BooleanField(default=False)

    class Meta:
        ordering = ["-started_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "course"], name="unique_enrollment_per_user_course"
            ),
        ]

    def __str__(self):
        return f"{self.user} — {self.course.title}"

    @property
    def completed_lessons(self):
        return self.progress_rows.filter(completed_at__isnull=False).count()

    @property
    def completion_percent(self):
        total = self.course.total_lessons
        if not total:
            return 0
        return round(self.completed_lessons / total * 100)


class Progress(models.Model):
    enrollment = models.ForeignKey(
        Enrollment, on_delete=models.CASCADE, related_name="progress_rows"
    )
    lesson = models.ForeignKey(Lesson, on_delete=models.CASCADE, related_name="progress_rows")
    completed_at = models.DateTimeField(null=True, blank=True)
    score = models.PositiveSmallIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["lesson__order"]
        constraints = [
            models.UniqueConstraint(
                fields=["enrollment", "lesson"], name="unique_progress_per_lesson"
            ),
        ]

    def __str__(self):
        return f"{self.enrollment} — {self.lesson.title}"


class Certificate(models.Model):
    enrollment = models.OneToOneField(
        Enrollment, on_delete=models.CASCADE, related_name="certificate"
    )
    uuid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    learner_name = models.CharField(max_length=250)
    course_title = models.CharField(max_length=250)
    issued_at = models.DateTimeField(auto_now_add=True)
    pdf_path = models.CharField(max_length=500, blank=True)
    pdf_generated_at = models.DateTimeField(null=True, blank=True)
    generation_error = models.TextField(blank=True)

    class Meta:
        ordering = ["-issued_at"]

    def __str__(self):
        return f"{self.learner_name} — {self.course_title}"

    @property
    def is_valid(self):
        return self.enrollment.completed_at is not None

    @property
    def display_name(self):
        return self.learner_name or self.enrollment.user.get_username()