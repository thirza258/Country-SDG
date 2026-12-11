"""Goal, target and indicator detail pages."""

from __future__ import annotations

from collections import defaultdict
from statistics import median

from django.core.cache import cache
from django.db.models import Count, Max, Min, Q

from information import analytics

from ..models import DataCorrection, Indicator, Observation, SDGGoal, SDGTarget
from . import catalog, observations, progress, relationships, trends


def _coverage(indicator):
    rows = Observation.objects.filter(indicator=indicator)
    latest = rows.aggregate(last=Max("year"), first=Min("year"), count=Count("id"))
    countries = rows.values("country_id").distinct().count()
    return {
        "observations": latest["count"],
        "first_year": latest["first"],
        "latest_year": latest["last"],
        "countries": countries,
        "coverage_pct": round(countries / catalog.counts()["countries"] * 100, 1) if catalog.counts()["countries"] else 0,
    }


def goal_detail(number):
    legacy = analytics.goal_detail(number)
    if legacy is None:
        return None
    goal = catalog.get_goal(number)
    targets = []
    for target in SDGTarget.objects.filter(goal=goal).prefetch_related("indicators"):
        indicators = list(target.indicators.all())
        targets.append({
            "target": target,
            "indicator_count": len(indicators),
            "indicators_with_data": sum(
                1 for indicator in indicators
                if Observation.objects.filter(indicator=indicator).exists()
            ),
        })
    indicators = []
    for indicator in catalog.indicators_for_goal(number):
        coverage = _coverage(indicator)
        indicators.append({
            "indicator": indicator,
            "coverage": coverage,
            "url": f"/indicator/{indicator.code}/",
        })
    related = relationships.related_goals(number)
    return {
        **legacy,
        "db_goal": goal,
        "targets": targets,
        "indicators": indicators,
        "indicators_with_data": sum(1 for row in indicators if row["coverage"]["observations"]),
        "related_goals": related,
        "official_url": goal.official_url if goal else "",
    }


def target_detail(code):
    target = catalog.get_target(code)
    if target is None:
        return None
    indicators = []
    for indicator in catalog.indicators_for_target(code):
        coverage = _coverage(indicator)
        indicators.append({"indicator": indicator, "coverage": coverage, "url": f"/indicator/{indicator.code}/"})
    return {
        "target": target,
        "goal": target.goal,
        "indicators": indicators,
        "with_data": sum(1 for row in indicators if row["coverage"]["observations"]),
    }


def _unit_warning(indicator):
    units = set(
        Observation.objects.filter(indicator=indicator)
        .exclude(unit="")
        .values_list("unit", flat=True)
    )
    return sorted(units)


def _global_median_series(indicator):
    rows = Observation.objects.filter(indicator=indicator)
    if indicator.source_id:
        rows = rows.filter(source_id=indicator.source_id)
    grouped = defaultdict(list)
    for row in rows.values("year", "value"):
        grouped[row["year"]].append(row["value"])
    series = []
    for year in sorted(grouped):
        series.append({"year": year, "value": median(grouped[year]), "n": len(grouped[year])})
    return series


def indicator_detail(code, *, country=None, start=None, end=None):
    indicator = catalog.get_indicator(code)
    if indicator is None:
        return None
    units = _unit_warning(indicator)
    comparable = len(units) <= 1
    latest_rows = observations.latest_per_country(indicator)
    countries = sorted(latest_rows.values(), key=lambda row: row.country.name)
    rows = [
        {
            "country": row.country,
            "value": row.value,
            "year": row.year,
            "unit": row.unit or indicator.unit,
            "status": row.status,
            "is_estimated": row.is_estimated,
            "source": row.source,
            "source_record_id": row.source_record_id,
            "quality_notes": row.quality_notes,
            "url": f"/country/{row.country.name}/",
        }
        for row in countries
    ]
    summary = observations.indicator_summary(indicator)
    regional = observations.regional_comparison(indicator) if comparable else []
    distribution = observations.distribution(indicator) if comparable else {"bins": [], "max_count": 0}
    missing = observations.missing_countries(indicator)
    global_series = _global_median_series(indicator) if comparable else []
    selected = country or (rows[0]["country"] if rows else None)
    selected_series = observations.series(indicator, country=selected, start=start, end=end) if selected else []
    selected_stats = trends.series_statistics(selected_series)
    forecast = trends.select_forecast(
        selected_series,
        target_year=indicator.target_year or 2030,
        target_value=indicator.target_value,
    ) if selected_series else None
    scenario_rows = progress.scenarios(indicator, selected) if selected and indicator.target_value is not None else []
    source_rows = (
        Observation.objects.filter(indicator=indicator)
        .values("source__key", "source__organization", "source__dataset_name")
        .annotate(count=Count("id"), countries=Count("country", distinct=True))
        .order_by("-count")
    )
    corrections = DataCorrection.objects.filter(
        indicator=indicator, status="approved"
    ).select_related("country")[:50]
    related = list(
        Indicator.objects.filter(goal=indicator.goal)
        .exclude(pk=indicator.pk)
        .select_related("goal")[:8]
    ) if indicator.goal else []
    return {
        "indicator": indicator,
        "summary": summary,
        "rows": rows,
        "units": units,
        "comparable": comparable,
        "regional": regional,
        "distribution": distribution,
        "missing": missing,
        "global_series": global_series,
        "selected_country": selected,
        "selected_series": selected_series,
        "selected_stats": selected_stats,
        "forecast": forecast,
        "scenarios": scenario_rows,
        "source_rows": list(source_rows),
        "corrections": corrections,
        "related": related,
        "coverage": _coverage(indicator),
        "metadata_url": indicator.metadata_url,
        "conflicts": observations.conflicts(indicator),
        "trend": trends.series_statistics(global_series) if global_series else None,
    }


def indicator_directory(*, search="", theme="", goal="", framework="", source="", has_data="",
                       sort="name", page=1, page_size=40):
    queryset = Indicator.objects.select_related("goal", "target", "source").annotate(
        obs_count=Count("observations"),
        latest_year=Max("observations__year"),
        country_count=Count("observations__country", distinct=True),
    )
    if search:
        queryset = queryset.filter(
            Q(name__icontains=search) | Q(code__icontains=search)
            | Q(definition__icontains=search)
        )
    if theme:
        queryset = queryset.filter(theme=theme)
    if goal:
        queryset = queryset.filter(goal__number=goal)
    if framework:
        queryset = queryset.filter(framework=framework)
    if source:
        queryset = queryset.filter(source__key=source)
    if has_data == "yes":
        queryset = queryset.filter(obs_count__gt=0)
    elif has_data == "no":
        queryset = queryset.filter(obs_count=0)
    sort_map = {
        "name": ("name",), "code": ("code",), "latest": ("-latest_year", "name"),
        "coverage": ("-country_count", "name"), "goal": ("goal__number", "sort_order"),
    }
    queryset = queryset.order_by(*sort_map.get(sort, ("name",)))
    total = queryset.count()
    start_index = max(0, (page - 1) * page_size)
    rows = []
    for indicator in queryset[start_index:start_index + page_size]:
        rows.append({
            "indicator": indicator,
            "observations": indicator.obs_count,
            "latest_year": indicator.latest_year,
            "countries": indicator.country_count,
            "url": f"/indicator/{indicator.code}/",
        })
    return {
        "rows": rows,
        "total": total,
        "page": page,
        "pages": max(1, (total + page_size - 1) // page_size),
        "filters": {
            "search": search, "theme": theme, "goal": goal, "framework": framework,
            "source": source, "has_data": has_data, "sort": sort,
        },
    }


def target_index():
    groups = []
    for goal in catalog.all_goals():
        targets = list(goal.targets.prefetch_related("indicators").all())
        groups.append({
            "goal": goal,
            "targets": [{
                "target": target,
                "indicator_count": len(target.indicators.all()),
            } for target in targets],
        })
    return groups


def goal_coverage_matrix():
    """How many indicators under each goal have any observation."""
    with_data_ids = set(
        Observation.objects.values_list("indicator_id", flat=True).distinct()
    )
    by_goal = {}
    for indicator in Indicator.objects.values("id", "goal_id"):
        if indicator["goal_id"] is None:
            continue
        entry = by_goal.setdefault(indicator["goal_id"], {"total": 0, "with_data": 0})
        entry["total"] += 1
        if indicator["id"] in with_data_ids:
            entry["with_data"] += 1
    rows = []
    for goal in catalog.all_goals():
        entry = by_goal.get(goal.pk, {"total": 0, "with_data": 0})
        rows.append({
            "goal": goal,
            "indicators": entry["total"],
            "with_data": entry["with_data"],
            "pct": round(entry["with_data"] / entry["total"] * 100, 1) if entry["total"] else 0,
        })
    return rows