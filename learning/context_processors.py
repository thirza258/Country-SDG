"""Template context shared by the site shell and learning pages."""

from __future__ import annotations

from .i18n import LANGUAGES, current_language


def learning(request):
    return {
        "learning_languages": LANGUAGES,
        "learning_language": current_language(),
    }