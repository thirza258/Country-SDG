from django import template

from ..i18n import LANGUAGE_NAMES, current_language, translate

register = template.Library()


@register.simple_tag(takes_context=False)
def t(text):
    """Translate an English UI string for the active language."""
    return translate(text)


@register.simple_tag
def active_language():
    return current_language()


@register.simple_tag
def language_name(code):
    return LANGUAGE_NAMES.get(code, code)


@register.filter
def human_minutes(value):
    try:
        return f"{int(value)} min"
    except (TypeError, ValueError):
        return ""