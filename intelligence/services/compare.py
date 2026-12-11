"""Country comparison engine with documented normalisation."""

from __future__ import annotations

from collections import defaultdict
from statistics import mean

from information import analytics

from ..models import Country, Observation
from . import catalog, observations, trends

DIMENSIONS = [
    ("sdg", "SDG Index and all 17 goals"),
    ("economy", "Economy"),
    ("demographics", "Demographics"),
    ("social", "Social development"),
    ("environment", "Environment"),
    ("governance", "Governance"),
    ("digital", "Digital development"),
]

NORMALISATIONS = [
    ("raw", "Raw values (units preserved)"),
    ("percentile", "Percentile position among all countries, 0–100"),
    ("minmax", "Min–max across the selected countries, 0–100"),
    ("zscore", "Z-score across the selected countries"),
    ("rank", "Rank among the selected countries"),
]

NORMALISATION_NOTE = (
    "Raw values preserve the published unit. Percentile, min–max and z-score are "
    "platform calculations, not official scores. They make indicators with different "
    "units comparable on one chart but must not be read as target progress. "
    "Absolute values and per-capita values answer different questions; this engine "
    "never substitutes one for the other."
)


def resolve_countries(values):
    countries = []
    for value in values:
        country = catalog.get_country(value)
        if country and country not in countries:
            countries.append(country)
        if len(countries) == 5:
            break
    return countries


def _report_value(name, column, year):
    dataset = analytics.get_dataset()
    if year == 2023:
        if name not in dataset.report.index:
            return None
        value = dataset.report.loc[name][column]
        if value is None or (isinstance(value, float) and value != value):
            return None
        return float(value)
    row = dataset.year_row(name, year)
    if row is None:
        return None
    value = row[column]
    if value is None or (isinstance(value, float) and value != value):
        return None
    return float(value)


def _sdg_rows(countries, year):
    rows = []
    overall = {
        "key": "overall",
        "label": "SDG Index",
        "unit": "score 0–100",
        "direction": "higher",
        "values": [],
    }
    for country in countries:
        value = _report_value(country.name, "overall_score", year)
        overall["values"].append({"country": country, "raw": value})
    rows.append(overall)
    for number in range(1, 18):
        goal = catalog.get_goal(number)
        row = {
            "key": f"goal_{number}",
            "label": f"Goal {number}: {goal.title if goal else ''}",
            "unit": "score 0–100",
            "direction": "higher",
            "values": [],
            "url": f"/goal/{number}/",
        }
        for country in countries:
            value = _report_value(country.name, f"goal_{number}_score", year)
            row["values"].append({"country": country, "raw": value})
        rows.append(row)
    return rows


def _theme_rows(countries, theme, year):
    indicators = catalog.indicators_for_theme(theme)
    indicator_ids = [indicator.pk for indicator in indicators]
    country_ids = [country.pk for country in countries]
    rows = Observation.objects.filter(
        indicator_id__in=indicator_ids,
        country_id__in=country_ids,
        year__lte=year,
    ).select_related("indicator", "source", "country").order_by(
        "indicator_id", "country_id", "-year", "source__priority"
    )
    best = {}
    for observation in rows:
        key = (observation.indicator_id, observation.country_id)
        if key in best:
            current = best[key]
            if observation.year < current.year:
                continue
            if observation.year == current.year:
                primary = observation.indicator.source_id
                if observation.source_id != primary and current.source_id == primary:
                    continue
                if observation.source_id != primary and current.source_id != primary:
                    if observation.source.priority >= current.source.priority:
                        continue
        best[key] = observation
    result = []
    for indicator in indicators:
        values = []
        for country in countries:
            observation = best.get((indicator.pk, country.pk))
            values.append({
                "country": country,
                "raw": observation.value if observation else None,
                "year": observation.year if observation else None,
                "status": observation.status if observation else None,
                "unit": observation.unit if observation else indicator.unit,
            })
        result.append({
            "key": indicator.code,
            "label": f"{indicator.name}",
            "unit": indicator.unit,
            "direction": indicator.direction,
            "indicator": indicator,
            "values": values,
            "url": f"/indicator/{indicator.code}/",
        })
    return result


def _global_latest_values(indicator):
    rows = Observation.objects.filter(indicator=indicator).select_related("country")
    if indicator.source_id:
        rows = rows.filter(source_id=indicator.source_id)
    best = {}
    for observation in rows.order_by("country_id", "-year"):
        best.setdefault(observation.country_id, observation.value)
    return list(best.values())


def _percentile(value, population):
    if value is None or not population:
        return None
    below = sum(1 for item in population if item <= value)
    return round(below / len(population) * 100, 1)


def _apply_normalisation(rows, mode):
    for row in rows:
        raw_values = [value["raw"] for value in row["values"]]
        present = [value for value in raw_values if value is not None]
        if mode == "percentile" and row.get("indicator"):
            population = _global_latest_values(row["indicator"])
            for value in row["values"]:
                value["display"] = _percentile(value["raw"], population)
            row["unit"] = "percentile 0–100"
            continue
        if mode == "minmax":
            low, high = (min(present), max(present)) if present else (None, None)
            for value in row["values"]:
                if value["raw"] is None or low is None or high == low:
                    value["display"] = 50 if value["raw"] is not None and low == high else None
                else:
                    value["display"] = round((value["raw"] - low) / (high - low) * 100, 1)
            row["unit"] = "min–max 0–100"
            continue
        if mode == "zscore":
            average = mean(present) if present else None
            variance = (sum((value - average) ** 2 for value in present) / len(present)) if len(present) > 1 else 0
            sd = variance ** 0.5
            for value in row["values"]:
                value["display"] = None if value["raw"] is None or not sd else round((value["raw"] - average) / sd, 2)
            row["unit"] = "z-score"
            continue
        if mode == "rank":
            ordered = sorted(
                [value for value in row["values"] if value["raw"] is not None],
                key=lambda value: value["raw"],
                reverse=row["direction"] != "lower",
            )
            for value in row["values"]:
                value["display"] = None
                for index, candidate in enumerate(ordered, start=1):
                    if candidate["country"] == value["country"]:
                        value["display"] = index
                        break
            row["unit"] = "rank among selected"
            continue
        for value in row["values"]:
            value["display"] = value["raw"]
        row["unit"] = row.get("unit") or ""


def _series(countries, dimension, year, series_indicator=None):
    if dimension == "sdg":
        series = []
        for country in countries:
            profile = analytics.country_profile(country.name)
            series.append({
                "label": country.name,
                "color": None,
                "points": [point for point in profile["index_series"] if point["year"] <= year],
            })
        return {"label": "SDG Index", "unit": "score 0–100", "series": series}
    indicators = catalog.indicators_for_theme(dimension)
    if series_indicator:
        indicators = [indicator for indicator in indicators if indicator.code == series_indicator]
    if not indicators:
        return None
    indicator = indicators[0]
    series = []
    for country in countries:
        series.append({
            "label": country.name,
            "color": None,
            "points": [point for point in observations.series(indicator, country=country)
                       if point["year"] <= year],
        })
    return {
        "label": indicator.name,
        "unit": indicator.unit,
        "indicator": {"code": indicator.code, "name": indicator.name, "unit": indicator.unit},
        "series": series,
    }


def build_comparison(country_values, *, dimension="sdg", year=2023, normalise="raw",
                     series_indicator=None):
    countries = resolve_countries(country_values)
    try:
        year = int(year)
    except (TypeError, ValueError):
        year = 2023
    year = max(2000, min(2023, year))
    if dimension == "sdg":
        rows = _sdg_rows(countries, year)
    elif dimension in {"economy", "demographics", "social", "environment", "governance", "digital"}:
        rows = _theme_rows(countries, dimension, year)
    else:
        dimension = "sdg"
        rows = _sdg_rows(countries, year)
    _apply_normalisation(rows, normalise)
    # Radar values need a 0–100 scale.  SDG scores already are; theme rows use
    # the percentile position among all countries with data.
    radar_rows = rows[:17] if dimension == "sdg" else rows[:17]
    for row in radar_rows:
        if normalise == "raw" and dimension != "sdg":
            population = _global_latest_values(row["indicator"]) if row.get("indicator") else []
            for value in row["values"]:
                value["radar"] = _percentile(value["raw"], population)
        else:
            for value in row["values"]:
                value["radar"] = value["display"]
    regions = []
    for country in countries:
        profile = analytics.country_profile(country.name)
        regions.append({
            "country": country,
            "region": country.region,
            "region_rank": profile["snapshot"]["rank"] if profile else None,
        })
    return {
        "countries": countries,
        "dimension": dimension,
        "dimension_label": dict(DIMENSIONS).get(dimension, dimension),
        "year": year,
        "normalise": normalise,
        "normalisation_note": NORMALISATION_NOTE,
        "rows": rows,
        "radar": {
            "labels": [row["label"] for row in radar_rows],
            "series": [
                {
                    "label": country.name,
                    "values": [
                        next((value.get("radar") for value in row["values"]
                              if value["country"] == country), None)
                        for row in radar_rows
                    ],
                }
                for country in countries
            ],
        },
        "time_series": _series(countries, dimension, year, series_indicator),
        "regions": regions,
        "series_indicators": catalog.indicators_for_theme(dimension) if dimension != "sdg" else [],
    }