"""Load Markdown/YAML course content into the database.

The filesystem is the source of truth for course content.  ``seed_courses``
walks ``learning/content``, reads front matter and quiz YAML, and upserts the
Course/Module/Lesson/Quiz/Question rows.  Re-running the command is safe: rows
are keyed by slug, question sets are replaced from their YAML file, and
``--prune`` removes rows whose source files have disappeared.
"""

from __future__ import annotations

import re
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.utils.text import slugify

from .. import yamlmini
from ..models import (
    SUPPORTED_LANGUAGES,
    Course,
    Lesson,
    Module,
    Question,
    Quiz,
)

FRONT_MATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n?", re.DOTALL)
TRANSLATION_SUFFIX_RE = re.compile(
    r"^(?P<stem>.+)\.(?P<lang>" + "|".join(SUPPORTED_LANGUAGES[1:]) + r")$"
)


class ContentError(ValueError):
    """A content file is malformed or inconsistent."""


def content_root():
    return Path(settings.BASE_DIR) / "learning" / "content"


def parse_front_matter(text, source="<string>"):
    """Return (metadata, body) for a Markdown file with YAML front matter."""
    match = FRONT_MATTER_RE.match(text)
    if not match:
        return {}, text
    try:
        metadata = yamlmini.loads(match.group(1)) or {}
    except yamlmini.YAMLError as exc:
        raise ContentError(f"{source}: invalid front matter: {exc}") from exc
    if not isinstance(metadata, dict):
        raise ContentError(f"{source}: front matter must be a mapping")
    return metadata, text[match.end():]


def _source_path(path, root):
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


def _translation_map(metadata, key):
    values = {}
    for language in SUPPORTED_LANGUAGES:
        value = metadata.get(f"{key}_{language}")
        if value:
            values[language] = str(value)
    return values


def _read_translation_file(path, root):
    if not path.exists():
        return {}
    metadata, body = parse_front_matter(path.read_text(encoding="utf-8"), str(path))
    return {"metadata": metadata, "body": body}


def _translation_siblings(path, root):
    """Find ``<stem>.<lang>.md`` files next to a source file."""
    found = {}
    for language in SUPPORTED_LANGUAGES[1:]:
        candidate = path.with_name(f"{path.stem}.{language}.md")
        if candidate.exists():
            found[language] = _read_translation_file(candidate, root)
    return found


def _is_translation_file(path):
    return bool(TRANSLATION_SUFFIX_RE.match(path.stem))


def _bool(value, default=False):
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() not in {"0", "false", "no", "off", "draft"}


def _published(metadata):
    if "published" in metadata:
        return _bool(metadata.get("published"))
    if "draft" in metadata:
        return not _bool(metadata.get("draft"))
    return True


def _lookup_goal(value, goals):
    if value in (None, "", "null"):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ContentError(f"goal must be an SDG number, got {value!r}")
    return goals.get(number)


def _lookup_indicator(value, indicators):
    if not value:
        return None
    return indicators.get(str(value).strip())


def _create_questions(quiz, questions, source):
    if not isinstance(questions, list):
        raise ContentError(f"{source}: questions must be a list")
    rows = []
    for order, item in enumerate(questions, 1):
        if not isinstance(item, dict):
            raise ContentError(f"{source}: question {order} must be a mapping")
        text = str(item.get("text") or item.get("question") or "").strip()
        if not text:
            raise ContentError(f"{source}: question {order} has no text")
        question_type = str(item.get("type") or "mcq").strip().lower()
        if question_type not in {"mcq", "truefalse"}:
            raise ContentError(f"{source}: question {order} has unknown type {question_type!r}")
        options = item.get("options")
        if question_type == "truefalse":
            options = options or [str(item.get("true_label") or "True"), str(item.get("false_label") or "False")]
        if not isinstance(options, list) or len(options) < 2:
            raise ContentError(f"{source}: question {order} needs at least two options")
        options = [str(option) for option in options]

        answer = item.get("answer", item.get("correct", item.get("correct_index")))
        if isinstance(answer, bool):
            correct_index = 0 if answer else 1
        elif isinstance(answer, str) and answer.strip().lower() in {"true", "false"}:
            correct_index = 0 if answer.strip().lower() == "true" else 1
        else:
            try:
                correct_index = int(answer)
            except (TypeError, ValueError):
                raise ContentError(f"{source}: question {order} has no numeric answer")
        if not 0 <= correct_index < len(options):
            raise ContentError(f"{source}: question {order} answer is outside its options")
        rows.append(
            Question(
                quiz=quiz,
                order=order,
                text=text,
                type=question_type,
                options_json=options,
                correct_index=correct_index,
                explanation=str(item.get("explanation") or "").strip(),
            )
        )
    Question.objects.bulk_create(rows)
    return len(rows)


def _load_quiz(path):
    if not path.exists():
        raise ContentError(f"{path}: quiz file not found")
    try:
        data = yamlmini.load_file(path)
    except yamlmini.YAMLError as exc:
        raise ContentError(f"{path}: invalid YAML: {exc}") from exc
    if not isinstance(data, dict):
        raise ContentError(f"{path}: quiz must be a mapping")
    return data


def _upsert_quiz(path, *, course=None, lesson=None, is_final=False):
    data = _load_quiz(path)
    defaults = {
        "title": str(data.get("title") or ("Final assessment" if is_final else "Knowledge check")),
        "description": str(data.get("description") or ""),
        "passing_score": int(data.get("passing_score") or 70),
    }
    if not 1 <= defaults["passing_score"] <= 100:
        raise ContentError(f"{path}: passing_score must be between 1 and 100")
    quiz, _ = Quiz.objects.update_or_create(
        course=course,
        lesson=lesson,
        is_final=is_final,
        defaults={
            **defaults,
            "slug": str(data.get("slug") or ("final" if is_final else "quiz")),
            "source_path": str(path),
        },
    )
    quiz.questions.all().delete()
    count = _create_questions(quiz, data.get("questions") or [], path)
    return quiz, count


def _course_metadata(directory, root):
    for name in ("_course.md", "course.md"):
        candidate = directory / name
        if candidate.exists():
            metadata, body = parse_front_matter(candidate.read_text(encoding="utf-8"), str(candidate))
            return metadata, body, candidate
    return {}, "", None


def _module_metadata(directory, root):
    for name in ("_module.md", "module.md"):
        candidate = directory / name
        if candidate.exists():
            metadata, body = parse_front_matter(candidate.read_text(encoding="utf-8"), str(candidate))
            return metadata, body, candidate
    return {}, "", None


def _lesson_files(directory):
    files = []
    for path in sorted(directory.glob("*.md")):
        if path.name.startswith("_") or path.name.lower() in {"course.md", "module.md"}:
            continue
        if _is_translation_file(path):
            continue
        files.append(path)
    return files


@transaction.atomic
def seed_courses(root=None, *, verbosity=1, prune=False, stdout=None):
    """Upsert all courses found under ``root`` and return a summary dict."""
    from intelligence.models import Indicator, SDGGoal

    root = Path(root) if root else content_root()
    if not root.exists():
        raise ContentError(f"Content directory does not exist: {root}")

    goals = {goal.number: goal for goal in SDGGoal.objects.all()}
    indicators = {indicator.code: indicator for indicator in Indicator.objects.all()}

    stats = {
        "courses": 0,
        "modules": 0,
        "lessons": 0,
        "quizzes": 0,
        "questions": 0,
        "drafts": 0,
        "pruned": 0,
        "warnings": [],
    }
    seen_course_slugs = set()

    course_dirs = sorted(
        path for path in root.iterdir() if path.is_dir() and not path.name.startswith(".")
    )
    for course_dir in course_dirs:
        metadata, intro_body, course_source = _course_metadata(course_dir, root)
        slug = str(metadata.get("slug") or slugify(course_dir.name))
        title = str(metadata.get("title") or slug.replace("-", " ").title())
        goal = _lookup_goal(metadata.get("goal"), goals)
        if metadata.get("goal") and goal is None:
            stats["warnings"].append(f"{slug}: goal {metadata.get('goal')!r} not found")
        title_translations = _translation_map(metadata, "title")
        description_translations = _translation_map(metadata, "description")
        course = Course.objects.update_or_create(
            slug=slug,
            defaults={
                "title": title,
                "description": str(metadata.get("description") or intro_body.strip()),
                "goal": goal,
                "level": str(metadata.get("level") or "beginner"),
                "est_minutes": int(metadata.get("est_minutes") or 0),
                "order": int(metadata.get("order") or 0),
                "published": _published(metadata),
                "source_path": _source_path(course_source, root) if course_source else "",
                "title_translations": title_translations,
                "description_translations": description_translations,
            },
        )[0]
        seen_course_slugs.add(slug)
        stats["courses"] += 1
        if not course.published:
            stats["drafts"] += 1

        # Course-level translation files can carry the full translated intro.
        for language, payload in _translation_siblings(course_source, root).items() if course_source else []:
            translations = dict(course.description_translations or {})
            body = payload.get("body", "").strip()
            if body:
                translations[language] = body
            course.description_translations = translations
            course.save(update_fields=["description_translations"])

        # Final assessment, if the course declares one.
        final_name = metadata.get("final_quiz") or metadata.get("final")
        if final_name:
            final_path = (course_dir / str(final_name)).resolve()
            quiz, count = _upsert_quiz(final_path, course=course, is_final=True)
            stats["quizzes"] += 1
            stats["questions"] += count
        else:
            Quiz.objects.filter(course=course, is_final=True).delete()

        seen_module_slugs = set()
        module_dirs = sorted(
            path for path in course_dir.iterdir() if path.is_dir() and not path.name.startswith(".")
        )
        for module_order, module_dir in enumerate(module_dirs, 1):
            module_meta, module_body, module_source = _module_metadata(module_dir, root)
            module_slug = str(module_meta.get("slug") or slugify(module_dir.name))
            module_title = str(module_meta.get("title") or module_slug.replace("-", " ").title())
            module = Module.objects.update_or_create(
                course=course,
                slug=module_slug,
                defaults={
                    "title": module_title,
                    "order": int(module_meta.get("order") or module_order),
                    "source_path": _source_path(module_source, root) if module_source else "",
                    "title_translations": _translation_map(module_meta, "title"),
                },
            )[0]
            seen_module_slugs.add(module_slug)
            stats["modules"] += 1

            if module_source:
                for language, payload in _translation_siblings(module_source, root).items():
                    translations = dict(module.title_translations or {})
                    translated_title = (payload.get("metadata") or {}).get("title")
                    if translated_title:
                        translations[language] = str(translated_title)
                    module.title_translations = translations
                    module.save(update_fields=["title_translations"])

            seen_lesson_slugs = set()
            for lesson_order, lesson_path in enumerate(_lesson_files(module_dir), 1):
                raw = lesson_path.read_text(encoding="utf-8")
                lesson_meta, body = parse_front_matter(raw, str(lesson_path))
                lesson_slug = str(lesson_meta.get("slug") or lesson_path.stem)
                lesson_title = str(lesson_meta.get("title") or lesson_slug.replace("-", " ").title())
                lesson_goal = _lookup_goal(lesson_meta.get("goal"), goals)
                indicator = _lookup_indicator(lesson_meta.get("indicator"), indicators)
                if lesson_meta.get("indicator") and indicator is None:
                    stats["warnings"].append(
                        f"{lesson_slug}: indicator {lesson_meta.get('indicator')!r} not found"
                    )
                title_translations = _translation_map(lesson_meta, "title")
                body_translations = {}
                for language, payload in _translation_siblings(lesson_path, root).items():
                    translated_meta = payload.get("metadata") or {}
                    translated_title = translated_meta.get("title")
                    if translated_title:
                        title_translations[language] = str(translated_title)
                    translated_body = payload.get("body", "").strip()
                    if translated_body:
                        body_translations[language] = translated_body

                lesson = Lesson.objects.update_or_create(
                    module=module,
                    slug=lesson_slug,
                    defaults={
                        "title": lesson_title,
                        "order": int(lesson_meta.get("order") or lesson_order),
                        "minutes": int(lesson_meta.get("minutes") or 5),
                        "body_md": body.strip(),
                        "goal": lesson_goal,
                        "indicator": indicator,
                        "published": _published(lesson_meta),
                        "source_path": _source_path(lesson_path, root),
                        "front_matter": lesson_meta,
                        "title_translations": title_translations,
                        "body_translations": body_translations,
                    },
                )[0]
                seen_lesson_slugs.add(lesson_slug)
                stats["lessons"] += 1
                if not lesson.published:
                    stats["drafts"] += 1

                quiz_name = lesson_meta.get("quiz")
                if quiz_name:
                    quiz_path = (lesson_path.parent / str(quiz_name)).resolve()
                    quiz, count = _upsert_quiz(quiz_path, lesson=lesson, is_final=False)
                    stats["quizzes"] += 1
                    stats["questions"] += count
                else:
                    Quiz.objects.filter(lesson=lesson).delete()

            if prune:
                pruned = module.lessons.exclude(slug__in=seen_lesson_slugs).delete()[0]
                stats["pruned"] += pruned

        if prune:
            pruned = course.modules.exclude(slug__in=seen_module_slugs).delete()[0]
            stats["pruned"] += pruned

    if prune:
        stale = Course.objects.exclude(slug__in=seen_course_slugs)
        stats["pruned"] += stale.delete()[0]

    if stdout and verbosity:
        stdout.write(
            f"Seeded {stats['courses']} courses, {stats['modules']} modules, "
            f"{stats['lessons']} lessons, {stats['quizzes']} quizzes and "
            f"{stats['questions']} questions."
        )
        if stats["drafts"]:
            stdout.write(f"{stats['drafts']} draft item(s) kept hidden.")
        for warning in stats["warnings"]:
            stdout.write(f"warning: {warning}")
    return stats