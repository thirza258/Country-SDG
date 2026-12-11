from django import template

register = template.Library()


@register.simple_tag(takes_context=True)
def query_replace(context, **kwargs):
    request = context.get("request")
    if request is None:
        return ""
    values = request.GET.copy()
    for key, value in kwargs.items():
        if value is None:
            values.pop(key, None)
        else:
            values[key] = value
    encoded = values.urlencode()
    return f"?{encoded}" if encoded else "?"


@register.filter
def get_item(mapping, key):
    if mapping is None:
        return None
    try:
        return mapping.get(key)
    except AttributeError:
        return None


@register.filter
def signed(value):
    if value is None:
        return "—"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return value
    return f"{number:+.1f}" if number else "0.0"


@register.filter
def display_number(value, digits=1):
    if value is None:
        return "—"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return value
    if number == int(number):
        return f"{int(number):,}"
    return f"{number:,.{digits}f}"


@register.filter
def heat_color(value):
    """A sequential UN-blue fill for a 0–100 score, or neutral grey."""
    if value is None:
        return "var(--surface-2)"
    try:
        number = max(0.0, min(100.0, float(value)))
    except (TypeError, ValueError):
        return "var(--surface-2)"
    palette = ["#dcecf4", "#afd4e6", "#78b4d1", "#398db5", "#00689d"]
    index = min(4, max(0, int(number // 20)))
    return palette[index]


@register.filter
def goal_title(goals, number):
    for goal in goals or []:
        if getattr(goal, "number", None) == number:
            return goal.title
    return ""


@register.filter
def corr_color(value):
    """Blue for positive correlation, red for negative, white at zero."""
    if value is None:
        return "var(--surface-2)"
    try:
        r = max(-1.0, min(1.0, float(value)))
    except (TypeError, ValueError):
        return "var(--surface-2)"
    if r >= 0:
        return f"rgba(10, 151, 217, {abs(r) * 0.85:.2f})"
    return f"rgba(179, 38, 30, {abs(r) * 0.85:.2f})"


@register.filter
def percent_of(value, maximum):
    try:
        maximum = float(maximum)
        return round(float(value) / maximum * 100, 1) if maximum else 0
    except (TypeError, ValueError):
        return 0