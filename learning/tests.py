"""Tests for the native learning layer.

Run with::

    python manage.py test information intelligence learning

The tests cover the Release 1 checklist: content rendering, server-side quiz
scoring, registered and merged progress, certificates, permissions, API
contracts, SEO output and the localisation fallback.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from . import markdown, yamlmini
from .models import Certificate, Course, Enrollment, Lesson, Module, Progress, Question, Quiz
from .services import grading, progress
from .services.content import ContentError, parse_front_matter, seed_courses

TEST_MEDIA_ROOT = tempfile.mkdtemp(prefix="sdg-learning-tests-")


def tearDownModule():
    shutil.rmtree(TEST_MEDIA_ROOT, ignore_errors=True)


def answers_for(quiz):
    return {f"answer_{question.id}": str(question.correct_index) for question in quiz.questions.all()}


def wrong_answers_for(quiz):
    answers = {}
    for question in quiz.questions.all():
        answers[f"answer_{question.id}"] = str((question.correct_index + 1) % len(question.options))
    return answers


class LearningTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        seed_courses(verbosity=0)
        cls.course = Course.objects.get(slug="sdg-data-literacy")
        cls.lesson = Lesson.objects.get(slug="01-what-the-index-measures")
        cls.lesson_quiz = cls.lesson.quiz
        cls.final_quiz = cls.course.final_quiz
        cls.user = User.objects.create_user(
            username="learner", password="correct horse battery", first_name="Ayu"
        )

    def setUp(self):
        cache.clear()
        self.client.force_login(self.user) if getattr(self, "login_user", False) else None


class CatalogRenderingTests(LearningTestCase):
    def test_catalog_lists_published_courses(self):
        response = self.client.get(reverse("learning:catalog"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "SDG Data Literacy in 45 Minutes")
        self.assertContains(response, "Goal 2: Reading Zero Hunger Data")
        self.assertNotContains(response, "Draft")

    def test_course_page_has_outline_and_jsonld(self):
        response = self.client.get(reverse("learning:course", args=[self.course.slug]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "What the SDG Index measures")
        self.assertContains(response, '"@type": "Course"')
        self.assertContains(response, "Course outline")

    def test_lesson_page_renders_markdown_and_quiz_form(self):
        response = self.client.get(
            reverse(
                "learning:lesson",
                args=[self.course.slug, self.lesson.module.slug, self.lesson.slug],
            )
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "<h2 id=\"a-score-is-a-summary-not-a-verdict\">")
        self.assertContains(response, "Submit answers")
        self.assertContains(response, '"@type": "LearningResource"')
        # No answer key before submission.
        self.assertNotContains(response, "The index normalises and combines")

    def test_goal_page_shows_related_lesson(self):
        response = self.client.get(reverse("goal", args=[2]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Related lesson")
        self.assertContains(response, "What zero hunger means")

    def test_sitemap_and_robots_include_learning(self):
        sitemap = self.client.get(reverse("sitemap"))
        self.assertEqual(sitemap.status_code, 200)
        self.assertContains(sitemap, "/learn/")
        self.assertContains(sitemap, self.lesson.slug)
        robots = self.client.get(reverse("robots"))
        self.assertContains(robots, "Disallow: /learn/verify/")
        self.assertContains(robots, "Disallow: /accounts/")


class QuizGradingTests(LearningTestCase):
    def lesson_url(self):
        return reverse(
            "learning:lesson",
            args=[self.course.slug, self.lesson.module.slug, self.lesson.slug],
        )

    def test_correct_answers_pass_and_show_explanations(self):
        response = self.client.post(
            self.lesson_url(),
            {"action": "quiz", **answers_for(self.lesson_quiz)},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "100%")
        self.assertContains(response, "Passed")
        self.assertContains(response, "The index normalises and combines")

    def test_wrong_answers_fail(self):
        response = self.client.post(
            self.lesson_url(),
            {"action": "quiz", **wrong_answers_for(self.lesson_quiz)},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Not passed")
        self.assertContains(response, "Correct answer")

    def test_grader_does_not_leak_correct_index(self):
        result = grading.grade_quiz(self.lesson_quiz, {})
        self.assertEqual(result["score"], 0)
        self.assertFalse(result["passed"])
        self.assertEqual(result["unanswered"], result["total"])
        self.assertNotIn("correct_index", result)

    def test_grading_is_fast(self):
        import time

        started = time.perf_counter()
        grading.grade_quiz(self.final_quiz, answers_for(self.final_quiz))
        self.assertLess(time.perf_counter() - started, 0.1)


class ProgressTests(LearningTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.user)

    def test_mark_complete_creates_enrollment_and_progress(self):
        response = self.client.post(
            reverse(
                "learning:lesson",
                args=[self.course.slug, self.lesson.module.slug, self.lesson.slug],
            ),
            {"action": "complete"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            HTTP_ACCEPT="application/json",
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["saved"])
        self.assertEqual(payload["completed"], 1)
        self.assertTrue(Enrollment.objects.filter(user=self.user, course=self.course).exists())
        self.assertTrue(
            Progress.objects.filter(
                enrollment__user=self.user, lesson=self.lesson, completed_at__isnull=False
            ).exists()
        )

    def test_final_assessment_locked_before_completion(self):
        response = self.client.get(reverse("learning:assessment", args=[self.course.slug]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "complete all lessons")
        response = self.client.post(
            reverse("learning:assessment", args=[self.course.slug]),
            answers_for(self.final_quiz),
        )
        self.assertEqual(response.status_code, 403)

    def test_course_completion_and_certificate_after_final(self):
        for lesson in Course.objects.get(pk=self.course.pk).modules.values_list("lessons", flat=True):
            pass
        for lesson in self.course.modules.all().values_list("lessons", flat=True):
            lesson_obj = Lesson.objects.get(pk=lesson)
            progress.mark_lesson_complete(self.user, lesson_obj)
        response = self.client.post(
            reverse("learning:assessment", args=[self.course.slug]),
            answers_for(self.final_quiz),
        )
        self.assertEqual(response.status_code, 200)
        enrollment = Enrollment.objects.get(user=self.user, course=self.course)
        self.assertIsNotNone(enrollment.completed_at)
        self.assertTrue(enrollment.final_passed)
        self.assertTrue(Certificate.objects.filter(enrollment=enrollment).exists())

    def test_me_progress_api_reads_and_writes(self):
        lesson = Lesson.objects.get(slug="02-reading-a-country-profile")
        response = self.client.post(
            reverse("api_me_progress"),
            data=json.dumps({
                "course": self.course.slug,
                "module": lesson.module.slug,
                "lesson": lesson.slug,
                "completed": True,
            }),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["progress"]["completed_lessons"], 1)
        read = self.client.get(reverse("api_me_progress"))
        self.assertEqual(read.status_code, 200)
        self.assertEqual(len(read.json()["results"]), 1)

    def test_merge_anonymous_progress(self):
        payload = {
            "items": [
                {
                    "course": self.course.slug,
                    "module": self.lesson.module.slug,
                    "lesson": self.lesson.slug,
                }
            ]
        }
        response = self.client.post(
            reverse("learning:merge_progress"),
            data=json.dumps(payload),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["merged"], 1)
        self.assertTrue(
            Progress.objects.filter(enrollment__user=self.user, lesson=self.lesson).exists()
        )

    def test_merge_rejects_unpublished_lesson(self):
        self.lesson.published = False
        self.lesson.save(update_fields=["published"])
        response = self.client.post(
            reverse("learning:merge_progress"),
            data=json.dumps({
                "items": [{
                    "course": self.course.slug,
                    "module": self.lesson.module.slug,
                    "lesson": self.lesson.slug,
                }]
            }),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["merged"], 0)


@override_settings(MEDIA_ROOT=TEST_MEDIA_ROOT)
class CertificateTests(LearningTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.user)
        for lesson in self.course.modules.all().values_list("lessons", flat=True):
            progress.mark_lesson_complete(self.user, Lesson.objects.get(pk=lesson))
        self.client.post(
            reverse("learning:assessment", args=[self.course.slug]),
            answers_for(self.final_quiz),
        )
        self.certificate = Certificate.objects.get(enrollment__user=self.user)
        cache.clear()

    def test_pdf_download_and_verification(self):
        response = self.client.get(
            reverse("learning:certificate_download", args=[self.certificate.uuid])
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertTrue(response.content.startswith(b"%PDF"))
        verify = self.client.get(
            reverse("learning:certificate_verify", args=[self.certificate.uuid])
        )
        self.assertEqual(verify.status_code, 200)
        self.assertContains(verify, "Valid certificate")
        self.assertContains(verify, "Ayu")

    def test_other_user_cannot_download(self):
        stranger = User.objects.create_user("stranger", password="another password")
        self.client.force_login(stranger)
        response = self.client.get(
            reverse("learning:certificate_download", args=[self.certificate.uuid])
        )
        self.assertEqual(response.status_code, 404)

    def test_unknown_certificate_is_not_valid(self):
        response = self.client.get(
            reverse(
                "learning:certificate_verify",
                args=["00000000-0000-0000-0000-000000000000"],
            )
        )
        self.assertEqual(response.status_code, 404)
        self.assertContains(response, "could not be verified", status_code=404)


class PermissionTests(LearningTestCase):
    def setUp(self):
        module = Module.objects.create(course=self.course, slug="draft-module", title="Draft module")
        self.draft_lesson = Lesson.objects.create(
            module=module, slug="draft-lesson", title="Draft lesson", published=False
        )
        self.draft_course = Course.objects.create(
            slug="draft-course", title="Draft course", published=False
        )

    def test_draft_lesson_404_for_anonymous(self):
        response = self.client.get(
            reverse(
                "learning:lesson",
                args=[self.course.slug, self.draft_lesson.module.slug, self.draft_lesson.slug],
            )
        )
        self.assertEqual(response.status_code, 404)

    def test_draft_course_404_for_anonymous(self):
        response = self.client.get(reverse("learning:course", args=[self.draft_course.slug]))
        self.assertEqual(response.status_code, 404)

    def test_staff_can_preview_draft(self):
        staff = User.objects.create_user("staff", password="staff password", is_staff=True)
        self.client.force_login(staff)
        response = self.client.get(
            reverse(
                "learning:lesson",
                args=[self.course.slug, self.draft_lesson.module.slug, self.draft_lesson.slug],
            )
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Draft preview")


class ApiTests(LearningTestCase):
    def test_public_course_endpoints(self):
        listing = self.client.get(reverse("api_courses"))
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(listing.json()["count"], 4)
        detail = self.client.get(reverse("api_course", args=[self.course.slug]))
        self.assertEqual(detail.status_code, 200)
        self.assertIn("module_list", detail.json())

    def test_lesson_endpoint_has_no_answers(self):
        response = self.client.get(
            reverse(
                "api_lesson",
                args=[self.course.slug, self.lesson.module.slug, self.lesson.slug],
            )
        )
        self.assertEqual(response.status_code, 200)
        payload = json.dumps(response.json())
        self.assertNotIn("correct_index", payload)
        self.assertNotIn("explanation", payload)
        self.assertIn("body_html", response.json())

    def test_unpublished_lesson_is_404(self):
        self.lesson.published = False
        self.lesson.save(update_fields=["published"])
        response = self.client.get(
            reverse(
                "api_lesson",
                args=[self.course.slug, self.lesson.module.slug, self.lesson.slug],
            )
        )
        self.assertEqual(response.status_code, 404)

    def test_me_progress_requires_login(self):
        response = self.client.get(reverse("api_me_progress"))
        self.assertEqual(response.status_code, 302)

    def test_certificate_verify_api(self):
        self.client.force_login(self.user)
        for lesson in self.course.modules.all().values_list("lessons", flat=True):
            progress.mark_lesson_complete(self.user, Lesson.objects.get(pk=lesson))
        progress.record_final_assessment(
            self.user,
            self.course,
            {"score": 80, "passed": True},
        )
        certificate = Certificate.objects.get(enrollment__user=self.user)
        response = self.client.get(
            reverse("api_certificate_verify", args=[certificate.uuid])
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["valid"])


class ContentPipelineTests(TestCase):
    def test_front_matter_and_seed_respects_draft(self):
        root = Path(tempfile.mkdtemp(prefix="sdg-content-"))
        self.addCleanup(shutil.rmtree, root, True)
        course_dir = root / "demo-course"
        module_dir = course_dir / "01-module"
        module_dir.mkdir(parents=True)
        (course_dir / "_course.md").write_text(
            "---\nslug: demo-course\ntitle: Demo course\npublished: true\n---\nIntro.\n",
            encoding="utf-8",
        )
        (module_dir / "_module.md").write_text(
            "---\nslug: 01-module\ntitle: Module one\n---\n", encoding="utf-8"
        )
        (module_dir / "01-draft.md").write_text(
            "---\nslug: 01-draft\ntitle: A draft lesson\ndraft: true\n---\nBody.\n",
            encoding="utf-8",
        )
        seed_courses(root, verbosity=0)
        course = Course.objects.get(slug="demo-course")
        self.assertTrue(course.published)
        lesson = Lesson.objects.get(module__course=course, slug="01-draft")
        self.assertFalse(lesson.published)

    def test_seed_is_idempotent(self):
        seed_courses(verbosity=0)
        counts = (Course.objects.count(), Module.objects.count(), Lesson.objects.count(), Quiz.objects.count(), Question.objects.count())
        seed_courses(verbosity=0)
        self.assertEqual(
            counts,
            (Course.objects.count(), Module.objects.count(), Lesson.objects.count(), Quiz.objects.count(), Question.objects.count()),
        )

    def test_management_command_runs(self):
        call_command("seed_courses", quiet=True)
        self.assertTrue(Course.objects.filter(slug="sdg-data-literacy").exists())

    def test_invalid_front_matter_raises(self):
        with self.assertRaises(ContentError):
            parse_front_matter("---\n: bad\n---\n", "memory")

    def test_yamlmini_nested_quiz_shape(self):
        data = yamlmini.loads(
            "title: Check\npassing_score: 70\nquestions:\n"
            "  - text: One?\n    type: mcq\n    options:\n      - A\n      - B\n"
            "    answer: 1\n    explanation: Because.\n"
        )
        self.assertEqual(data["passing_score"], 70)
        self.assertEqual(data["questions"][0]["options"], ["A", "B"])
        self.assertEqual(data["questions"][0]["answer"], 1)

    def test_markdown_is_safe_and_accessible(self):
        html = markdown.render_markdown(
            "# Title\n\n<script>alert(1)</script>\n\n[bad](javascript:alert(1))\n\n`code`"
        )
        self.assertIn('id="title"', html)
        self.assertIn("&lt;script&gt;", html)
        self.assertNotIn("javascript:", html)
        self.assertIn("<code>code</code>", html)


class LocalisationTests(LearningTestCase):
    def test_indonesian_catalogue_and_lesson(self):
        self.client.post(reverse("set_language"), {"language": "id", "next": "/learn/"})
        response = self.client.get(reverse("learning:course", args=[self.course.slug]))
        self.assertContains(response, "Literasi Data SDG")
        self.assertContains(response, "Dasar-dasar")
        lesson = self.client.get(
            reverse(
                "learning:lesson",
                args=[self.course.slug, self.lesson.module.slug, self.lesson.slug],
            )
        )
        self.assertContains(lesson, "Skor adalah ringkasan")

    def test_fallback_notice_for_untranslated_body(self):
        self.client.post(reverse("set_language"), {"language": "es", "next": "/learn/"})
        lesson = Lesson.objects.get(slug="02-reading-a-country-profile")
        response = self.client.get(
            reverse(
                "learning:lesson",
                args=[self.course.slug, lesson.module.slug, lesson.slug],
            )
        )
        self.assertContains(response, "Esta lección está disponible en inglés por ahora.")

    def test_all_four_additional_locales_are_configured(self):
        codes = {code for code, _ in self.client.get(reverse("learning:catalog")).context["learning_languages"]}
        self.assertTrue({"en", "id", "es", "pt", "fr"}.issubset(codes))

    def test_course_title_is_translated_in_each_locale(self):
        expected = {
            "id": "Literasi Data SDG",
            "es": "Alfabetización de datos de los ODS",
            "pt": "Literacia de dados dos ODS",
            "fr": "Maîtrise des données ODD",
        }
        for code, title in expected.items():
            self.client.post(reverse("set_language"), {"language": code, "next": "/learn/"})
            response = self.client.get(reverse("learning:course", args=[self.course.slug]))
            self.assertContains(response, title)