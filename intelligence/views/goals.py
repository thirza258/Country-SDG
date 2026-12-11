from __future__ import annotations

from django.db.models import Count
from django.http import Http404

from information import analytics

from ..models import Observation
from ..services import catalog, goals
from .common import integer, render as page


def goals_index(request):
    summary = analytics.home_summary()
    score_map = {row["number"]: row for row in summary["world_goals"]}
    rows = []
    for goal in catalog.all_goals():
        indicators = goal.indicators.annotate(observation_count=Count("observations"))
        indicator_count = len(indicators)
        with_data = sum(1 for indicator in indicators if indicator.observation_count)
        world = score_map.get(goal.number, {})
        rows.append({
            "goal": goal,
            "targets": goal.targets.count(),
            "indicators": indicator_count,
            "with_data": with_data,
            "world_score": world.get("score"),
            "world_change": world.get("change_since_baseline"),
        })
    return page(request, "intelligence/goals.html", {
        "active": "goals",
        "rows": rows,
        "summary": summary,
    })


def targets_index(request):
    groups = goals.target_index()
    return page(request, "intelligence/targets.html", {
        "active": "targets",
        "groups": groups,
    })


def target_detail(request, target_code):
    detail = goals.target_detail(target_code)
    if detail is None:
        raise Http404(f"No SDG target {target_code!r}")
    return page(request, "intelligence/target_detail.html", {
        "active": "targets",
        "detail": detail,
    })


def indicators_index(request):
    table = goals.indicator_directory(
        search=(request.GET.get("q") or "").strip(),
        theme=request.GET.get("theme") or "",
        goal=request.GET.get("goal") or "",
        framework=request.GET.get("framework") or "",
        source=request.GET.get("source") or "",
        has_data=request.GET.get("has_data") or "",
        sort=request.GET.get("sort") or "name",
        page=integer(request, "page", 1, 1),
        page_size=40,
    )
    return page(request, "intelligence/indicators.html", {
        "active": "indicators",
        "table": table,
        "goals": catalog.all_goals(),
        "sources": catalog.all_sources(),
        "themes": [("sdg", "SDG performance"), ("economy", "Economy"), ("demographics", "Demographics"),
                   ("social", "Social development"), ("environment", "Environment"),
                   ("governance", "Governance"), ("digital", "Digital development")],
        "frameworks": ["UN SDG", "World Bank WDI", "SDSN SDG Index", "UNDP HDI"],
    })


def indicator_detail(request, indicator_code):
    detail = goals.indicator_detail(
        indicator_code,
        country=catalog.get_country(request.GET.get("country")) if request.GET.get("country") else None,
        start=integer(request, "start", None),
        end=integer(request, "end", None),
    )
    if detail is None:
        raise Http404(f"No indicator {indicator_code!r}")
    return page(request, "intelligence/indicator_detail.html", {
        "active": "indicators",
        "detail": detail,
        "countries": catalog.all_countries(),
    })