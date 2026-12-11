"""Server-side quiz grading.

The correct index never leaves the server before submission.  The client posts
``answer_<question-id>`` fields; ``grade_quiz`` returns per-question feedback
and an explanation, plus the pass/fail decision.  This module is used by both
the HTML views and the authenticated progress API, so the two cannot drift.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class QuestionResult:
    question: object
    submitted: int | None
    correct: bool
    correct_index: int
    correct_text: str
    submitted_text: str
    explanation: str


def _option(options, index):
    try:
        return options[int(index)]
    except (IndexError, TypeError, ValueError):
        return ""


def _submitted_index(question, raw):
    if raw is None or raw == "":
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def grade_quiz(quiz, answers):
    """Grade a quiz against ``answers`` (a mapping of question id -> index)."""
    results = []
    correct_count = 0
    for question in quiz.questions.all():
        raw = answers.get(str(question.id), answers.get(question.id))
        submitted = _submitted_index(question, raw)
        is_correct = submitted is not None and submitted == question.correct_index
        if is_correct:
            correct_count += 1
        options = question.options
        results.append(
            QuestionResult(
                question=question,
                submitted=submitted,
                correct=is_correct,
                correct_index=question.correct_index,
                correct_text=_option(options, question.correct_index),
                submitted_text=_option(options, submitted) if submitted is not None else "",
                explanation=question.explanation,
            )
        )
    total = len(results)
    score = round(correct_count / total * 100) if total else 0
    passing_score = quiz.passing_score
    return {
        "quiz": quiz,
        "results": results,
        "correct": correct_count,
        "total": total,
        "score": score,
        "passing_score": passing_score,
        "passed": bool(total) and score >= passing_score,
        "unanswered": sum(1 for result in results if result.submitted is None),
    }


def answers_from_post(post):
    """Extract ``answer_<id>`` fields from a POST QueryDict."""
    answers = {}
    for key, value in post.items():
        if key.startswith("answer_"):
            answers[key.removeprefix("answer_")] = value
    return answers