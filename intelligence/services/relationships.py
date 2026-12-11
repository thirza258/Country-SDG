"""Cross-SDG relationships, correlations and simple regressions.

Correlation is not causation.  Every page that uses these figures says so and
links back to the methodology page.
"""

from __future__ import annotations

import math

from django.core.cache import cache

from information import analytics

from ..models import Indicator, Observation
from . import catalog, trends

GOAL_COLUMNS = {number: f"goal_{number}_score" for number in range(1, 18)}

PRESETS = [
    {
        "key": "education-growth",
        "title": "Education and economic growth",
        "x_goal": 4,
        "y_goal": 8,
        "question": "Do countries with stronger education scores also score higher on decent work and growth?",
    },
    {
        "key": "poverty-health",
        "title": "Poverty and health",
        "x_goal": 1,
        "y_goal": 3,
        "question": "How closely are poverty reduction and health outcomes associated across countries?",
    },
    {
        "key": "energy-emissions",
        "title": "Renewable energy and emissions",
        "x_goal": 7,
        "y_goal": 13,
        "question": "Is progress on affordable and clean energy associated with climate-action scores?",
    },
    {
        "key": "gender-work",
        "title": "Gender equality and decent work",
        "x_goal": 5,
        "y_goal": 8,
        "question": "How do gender equality and decent-work scores co-vary?",
    },
    {
        "key": "cities-environment",
        "title": "Cities and environmental pressure",
        "x_goal": 11,
        "y_goal": 13,
        "question": "Are urban-development scores associated with climate-action scores?",
    },
    {
        "key": "water-health",
        "title": "Water and public health",
        "x_goal": 6,
        "y_goal": 3,
        "question": "How strongly are water access and health outcomes associated?",
    },
]


def _report_frame():
    dataset = analytics.get_dataset()
    return dataset.ranked.copy()


def goal_matrix():
    frame = _report_frame()
    countries = frame[["country", "region"] + list(GOAL_COLUMNS.values())].copy()
    countries["region_name"] = countries["region"].map(
        lambda code: analytics.REGIONS.get(code, {}).get("name", code)
    )
    return countries


def correlation_matrix(goal_numbers=None):
    numbers = list(goal_numbers or range(1, 18))
    cache_key = f"intel:corr-matrix:{','.join(str(number) for number in numbers)}"
    cached = cache.get(cache_key)
    if cached is not None:
        return cached
    frame = _report_frame()
    matrix = []
    for x_number in numbers:
        row = {"goal": x_number, "values": []}
        for y_number in numbers:
            x_column, y_column = GOAL_COLUMNS[x_number], GOAL_COLUMNS[y_number]
            pairs = frame[[x_column, y_column]].dropna()
            result = trends.pearson(pairs.iloc[:, 0].tolist(), pairs.iloc[:, 1].tolist())
            row["values"].append({
                "goal": y_number,
                "r": round(result["r"], 2) if result else None,
                "n": result["n"] if result else 0,
            })
        matrix.append(row)
    cache.set(cache_key, matrix, 300)
    return matrix


def goal_scatter(x_goal, y_goal):
    frame = _report_frame()
    x_column, y_column = GOAL_COLUMNS[x_goal], GOAL_COLUMNS[y_goal]
    pairs = frame[[x_column, y_column, "country"]].dropna()
    result = trends.ols(pairs.iloc[:, 0].tolist(), pairs.iloc[:, 1].tolist())
    points = [
        {
            "country": row["country"],
            "x": float(row[x_column]),
            "y": float(row[y_column]),
            "url": f"/country/{row['country']}/",
        }
        for _, row in pairs.iterrows()
    ]
    return {
        "x_goal": x_goal,
        "y_goal": y_goal,
        "x_column": x_column,
        "y_column": y_column,
        "points": points,
        "regression": result,
    }


def related_goals(number, top=4):
    frame = _report_frame()
    column = GOAL_COLUMNS[number]
    rows = []
    for other in range(1, 18):
        if other == number:
            continue
        other_column = GOAL_COLUMNS[other]
        pairs = frame[[column, other_column]].dropna()
        result = trends.pearson(pairs[column].tolist(), pairs[other_column].tolist())
        if result:
            rows.append({"goal": catalog.get_goal(other), "r": result["r"], "n": result["n"]})
    rows.sort(key=lambda row: abs(row["r"]), reverse=True)
    return rows[:top]


def indicator_scatter(x_code, y_code, *, year=None):
    x_indicator = catalog.get_indicator(x_code)
    y_indicator = catalog.get_indicator(y_code)
    if not x_indicator or not y_indicator:
        return None
    x_rows = _latest_values(x_indicator, year)
    y_rows = _latest_values(y_indicator, year)
    common = set(x_rows) & set(y_rows)
    points = []
    for iso3 in sorted(common):
        x_obs, y_obs = x_rows[iso3], y_rows[iso3]
        points.append({
            "country_iso3": iso3,
            "country": x_obs.country.name,
            "x": x_obs.value,
            "y": y_obs.value,
            "x_year": x_obs.year,
            "y_year": y_obs.year,
            "url": f"/country/{x_obs.country.name}/",
        })
    result = trends.ols([point["x"] for point in points], [point["y"] for point in points])
    return {
        "x_indicator": x_indicator,
        "y_indicator": y_indicator,
        "points": points,
        "regression": result,
    }


def _latest_values(indicator, year=None):
    queryset = Observation.objects.filter(indicator=indicator).select_related("country", "source")
    if indicator.source_id:
        queryset = queryset.filter(source_id=indicator.source_id)
    if year is not None:
        queryset = queryset.filter(year__lte=year)
    best = {}
    for row in queryset.order_by("country_id", "-year"):
        best.setdefault(row.country_id, row)
    return {row.country.iso3: row for row in best.values()}


def indicator_candidates():
    """Indicators with enough country coverage for a scatter plot.

    The country count is aggregated in a separate values query.  Combining
    ``COUNT(DISTINCT ...)`` with ``select_related`` makes SQLite group by every
    joined column and is dramatically slower, so the indicator rows are
    fetched afterwards without an annotation.
    """
    from django.db.models import Count

    cached = cache.get("intel:indicator-candidates")
    if cached is not None:
        return cached
    coverage = (
        Observation.objects.values("indicator_id")
        .annotate(country_count=Count("country_id", distinct=True))
        .filter(country_count__gte=20)
    )
    counts = {row["indicator_id"]: row["country_count"] for row in coverage}
    if not counts:
        result = []
    else:
        indicators = (
            Indicator.objects.filter(pk__in=counts)
            .select_related("goal", "source")
            .order_by("sort_order", "code")
        )
        result = [
            {"indicator": indicator, "countries": counts[indicator.pk]}
            for indicator in indicators
        ]
    cache.set("intel:indicator-candidates", result, 300)
    return result


def country_goal_heatmap(limit=166):
    frame = _report_frame().sort_values("overall_score", ascending=False).head(limit)
    return [
        {
            "country": row["country"],
            "region": analytics.REGIONS.get(row["region"], {}).get("name", row["region"]),
            "values": [
                {"goal": number, "value": None if _is_nan(row[column]) else round(float(row[column]), 1)}
                for number, column in GOAL_COLUMNS.items()
            ],
        }
        for _, row in frame.iterrows()
    ]


def region_goal_heatmap():
    frame = _report_frame()
    rows = []
    for code, meta in analytics.REGIONS.items():
        subset = frame[frame["region"] == code]
        if subset.empty:
            continue
        rows.append({
            "region": meta["name"],
            "values": [
                {"goal": number, "value": _safe_mean(subset[column])}
                for number, column in GOAL_COLUMNS.items()
            ],
        })
    return rows


def _safe_mean(series):
    value = series.dropna().mean()
    return None if _is_nan(value) else round(float(value), 1)


def _is_nan(value):
    try:
        return math.isnan(float(value))
    except (TypeError, ValueError):
        return value is None