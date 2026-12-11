from __future__ import annotations

import time

from django.core.cache import cache
from django.http import JsonResponse
from django.shortcuts import render as django_render
from django.utils.cache import patch_vary_headers
from django.utils.http import urlencode


def integer(request, name, default=None, minimum=None, maximum=None):
    try:
        value = int(request.GET.get(name, default))
    except (TypeError, ValueError):
        value = default
    if value is None:
        return None
    if minimum is not None and value < minimum:
        value = minimum
    if maximum is not None and value > maximum:
        value = maximum
    return value


def render(request, template, context=None, status=200):
    return django_render(request, template, context or {}, status=status)


def session_key(request):
    if not request.session.session_key:
        request.session.save()
    return request.session.session_key


def query_without(request, *remove):
    values = request.GET.copy()
    for key in remove:
        values.pop(key, None)
    return urlencode(values, doseq=True)


def rate_limit(request, scope, limit, window_seconds=60):
    """A small per-IP cache counter.  It is a courtesy limit, not a security boundary."""
    forwarded = (request.META.get("HTTP_X_FORWARDED_FOR") or "").split(",")[0].strip()
    ip = forwarded or request.META.get("REMOTE_ADDR") or "unknown"
    key = f"intel:rate:{scope}:{ip}:{int(time.time() // window_seconds)}"
    count = cache.get(key, 0)
    if count >= limit:
        return False
    cache.set(key, count + 1, window_seconds + 5)
    return True


def json_response(payload, status=200, *, public=True):
    response = JsonResponse(payload, status=status, json_dumps_params={"ensure_ascii": False})
    if public:
        response["Access-Control-Allow-Origin"] = "*"
        response["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        response["Access-Control-Allow-Headers"] = "Content-Type"
        patch_vary_headers(response, ("Origin",))
    return response


def api_error(message, status=400):
    return json_response({"error": message, "status": status}, status=status)


def page_meta(request, total, page, page_size):
    pages = max(1, (total + page_size - 1) // page_size)
    return {
        "page": page,
        "page_size": page_size,
        "pages": pages,
        "total": total,
        "next": max(1, min(pages, page + 1)) if page < pages else None,
        "previous": max(1, page - 1) if page > 1 else None,
    }