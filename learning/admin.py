"""Admin for the learning layer.

Content is authored in git, but the admin is the editorial control room:
modules and lessons can be reordered and published here, drafts can be
previewed through their public URL (staff bypass the published filter), and
enrolments, progress and certificates are visible for support.
"""

from __future__ import annotations

from django.contrib import admin, messages
from django.urls import reverse
from django.utils.html import format_html

from .models import (
    Certificate,
    Course,
    Enrollment,
    Lesson,
    Module,
    Progress,
    Question,
    Quiz,
)
from .services import certificates


class ModuleInline(admin.TabularInline):
    model = Module
    extra = 0
    fields = ("order", "slug", "title", "source_path")
    readonly_fields = ("source_path",)
    ordering = ("order", "title")
    show_change_link = True


class LessonInline(admin.TabularInline):
    model = Lesson
    extra = 0
    fields = ("order", "slug", "title", "minutes", "published", "goal", "indicator")
    readonly_fields = ("source_path",)
    ordering = ("order", "title")
    autocomplete_fields = ("goal", "indicator")
    show_change_link = True


@admin.register(Course)
class CourseAdmin(admin.ModelAdmin):
    list_display = (
        "order",
        "title",
        "slug",
        "level",
        "goal",
        "est_minutes",
        "published",
        "module_count",
        "lesson_count",
        "preview",
    )
    list_editable = ("order", "published")
    list_display_links = ("title",)
    list_filter = ("published", "level", "goal")
    search_fields = ("title", "slug", "description")
    prepopulated_fields = {"slug": ("title",)}
    inlines = [ModuleInline]
    fieldsets = (
        ("Identity", {"fields": ("slug", "title", "description", "source_path")}),
        ("Catalogue", {"fields": ("goal", "level", "est_minutes", "order", "published")}),
        ("Translations", {"fields": ("title_translations", "description_translations")}),
    )
    readonly_fields = ("source_path",)
    actions = ("publish", "unpublish")

    @admin.display(description="Modules")
    def module_count(self, obj):
        return obj.modules.count()

    @admin.display(description="Lessons")
    def lesson_count(self, obj):
        return obj.total_lessons

    @admin.display(description="Preview")
    def preview(self, obj):
        if not obj.slug:
            return "—"
        return format_html('<a href="{}">Open course</a>', reverse("learning:course", args=[obj.slug]))

    @admin.action(description="Publish selected courses")
    def publish(self, request, queryset):
        updated = queryset.update(published=True)
        self.message_user(request, f"{updated} course(s) published.", messages.SUCCESS)

    @admin.action(description="Unpublish selected courses")
    def unpublish(self, request, queryset):
        updated = queryset.update(published=False)
        self.message_user(request, f"{updated} course(s) unpublished.", messages.WARNING)


@admin.register(Module)
class ModuleAdmin(admin.ModelAdmin):
    list_display = ("course", "order", "title", "slug", "lesson_count")
    list_filter = ("course",)
    search_fields = ("title", "slug", "course__title")
    list_select_related = ("course",)
    inlines = [LessonInline]
    ordering = ("course", "order", "title")

    @admin.display(description="Lessons")
    def lesson_count(self, obj):
        return obj.lessons.count()


class QuestionInline(admin.TabularInline):
    model = Question
    extra = 0
    fields = ("order", "text", "type", "options_json", "correct_index", "explanation")
    ordering = ("order",)


@admin.register(Lesson)
class LessonAdmin(admin.ModelAdmin):
    list_display = (
        "order",
        "title",
        "course_title",
        "module",
        "minutes",
        "published",
        "goal",
        "indicator",
        "preview",
    )
    list_editable = ("order", "published")
    list_display_links = ("title",)
    list_filter = ("published", "module__course", "goal")
    search_fields = ("title", "slug", "body_md", "module__title", "module__course__title")
    list_select_related = ("module__course", "goal", "indicator")
    autocomplete_fields = ("goal", "indicator")
    fieldsets = (
        ("Identity", {"fields": ("module", "slug", "title", "order", "minutes")}),
        ("Content", {"fields": ("body_md", "source_path", "front_matter")}),
        ("Data links", {"fields": ("goal", "indicator")}),
        ("Publication", {"fields": ("published",)}),
        ("Translations", {"fields": ("title_translations", "body_translations")}),
    )
    readonly_fields = ("source_path", "front_matter")

    @admin.display(description="Course", ordering="module__course__title")
    def course_title(self, obj):
        return obj.module.course.title

    @admin.display(description="Preview")
    def preview(self, obj):
        if not obj.published:
            label = "Preview draft"
        else:
            label = "Open lesson"
        return format_html(
            '<a href="{}">{}</a>',
            reverse(
                "learning:lesson",
                args=[obj.module.course.slug, obj.module.slug, obj.slug],
            ),
            label,
        )


@admin.register(Quiz)
class QuizAdmin(admin.ModelAdmin):
    list_display = ("title", "course", "lesson", "is_final", "passing_score", "question_count")
    list_filter = ("is_final",)
    search_fields = ("title", "course__title", "lesson__title")
    list_select_related = ("course", "lesson")
    inlines = [QuestionInline]
    fieldsets = (
        ("Owner", {"fields": ("course", "lesson", "is_final")}),
        ("Assessment", {"fields": ("slug", "title", "description", "passing_score", "source_path")}),
    )
    readonly_fields = ("source_path",)

    @admin.display(description="Questions")
    def question_count(self, obj):
        return obj.questions.count()


@admin.register(Enrollment)
class EnrollmentAdmin(admin.ModelAdmin):
    list_display = ("user", "course", "started_at", "completed_at", "final_score", "final_passed")
    list_filter = ("final_passed", "course")
    search_fields = ("user__username", "user__first_name", "user__email", "course__title")
    list_select_related = ("user", "course")
    readonly_fields = ("started_at",)


@admin.register(Progress)
class ProgressAdmin(admin.ModelAdmin):
    list_display = ("enrollment", "lesson", "completed_at", "score")
    list_filter = ("lesson__module__course",)
    search_fields = ("enrollment__user__username", "lesson__title")
    list_select_related = ("enrollment__user", "enrollment__course", "lesson")


@admin.register(Certificate)
class CertificateAdmin(admin.ModelAdmin):
    list_display = ("uuid", "learner_name", "course_title", "issued_at", "pdf_ready", "verify_link")
    search_fields = ("uuid", "learner_name", "course_title", "enrollment__user__username")
    readonly_fields = (
        "uuid",
        "enrollment",
        "learner_name",
        "course_title",
        "issued_at",
        "pdf_path",
        "pdf_generated_at",
        "generation_error",
    )
    list_select_related = ("enrollment__user", "enrollment__course")
    actions = ("regenerate_pdf",)

    @admin.display(description="PDF", boolean=True)
    def pdf_ready(self, obj):
        return bool(obj.pdf_path and not obj.generation_error)

    @admin.display(description="Verification")
    def verify_link(self, obj):
        return format_html(
            '<a href="{}">Verify</a>', reverse("learning:certificate_verify", args=[obj.uuid])
        )

    @admin.action(description="Regenerate certificate PDF(s)")
    def regenerate_pdf(self, request, queryset):
        failed = 0
        for certificate in queryset:
            try:
                certificates.generate_certificate(certificate)
            except Exception:
                failed += 1
        if failed:
            self.message_user(request, f"{failed} PDF(s) could not be generated.", messages.ERROR)
        else:
            self.message_user(request, "Certificate PDFs regenerated.", messages.SUCCESS)