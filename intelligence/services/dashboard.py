"""Global overview dashboard and its selectable world-map layers."""

from __future__ import annotations

import json
from statistics import mean, median

from django.conf import settings
from django.core.cache import cache
from django.db.models import Count, Max

from information import analytics

from ..models import Country, Indicator, Observation
from . import catalog, groups, observations, relationships

GEOMETRY = None

SEQUENTIAL = ["#dcecf4", "#afd4e6", "#78b4d1", "#398db5", "#00689d"]
DIVERGING = ["#b3261e", "#e6807a", "#f1f3f5", "#7fc8a0", "#2f7d4e"]
NEUTRAL_MISSING = "var(--map-empty)"

GOAL_LAYER_COUNT = 17


def geometry():
    global GEOMETRY
    if GEOMETRY is None:
        GEOMETRY = json.loads((settings.BASE_DIR / "data" / "world_map.json").read_text())
    return GEOMETRY


def _country_lookup():
    return {country.iso3: country for country in catalog.all_countries()}


def _iso_by_name():
    return {country.name: country.iso3 for country in catalog.all_countries()}


def _report_scores(column):
    dataset = analytics.get_dataset()
    iso_by_name = _iso_by_name()
    values = {}
    for name, row in dataset.ranked.iterrows():
        iso3 = iso_by_name.get(name)
        value = row[column]
        if iso3 and value is not None:
            try:
                value = float(value)
            except (TypeError, ValueError):
                continue
            if value == value:
                values[iso3] = value
    return values


def _availability_by_country():
    counts = catalog.counts()
    cutoff = (counts["latest_year"] or 0) - 5
    rows = (Observation.objects.filter(year__gte=cutoff)
            .values("country__iso3")
            .annotate(indicators=Count("indicator", distinct=True), latest=Max("year")))
    total = counts["indicators"] or 1
    return {
        row["country__iso3"]: {
            "value": row["indicators"],
            "pct": round(row["indicators"] / total * 100, 1),
            "latest": row["latest"],
        }
        for row in rows
    }


def _freshness_by_country():
    rows = (Observation.objects.values("country__iso3").annotate(latest=Max("year")))
    return {row["country__iso3"]: row["latest"] for row in rows}


def _indicator_values(code):
    indicator = catalog.get_indicator(code)
    if not indicator:
        return None, {}
    latest = observations.latest_per_country(indicator)
    return indicator, {
        observation.country.iso3: {
            "value": observation.value,
            "year": observation.year,
            "unit": observation.unit or indicator.unit,
            "status": observation.status,
        }
        for observation in latest.values()
    }


def _region_values():
    lookup = _country_lookup()
    region_scores = {}
    for region in catalog.regions():
        names = [country.name for country in lookup.values() if country.region == region["name"]]
        scores = [row["score"] for row in groups._country_rows(
            [country for country in lookup.values() if country.region == region["name"]]
        ) if row["score"] is not None]
        if scores:
            region_scores[region["name"]] = sum(scores) / len(scores)
    values = {}
    for country in lookup.values():
        if country.region in region_scores:
            values[country.iso3] = {"value": region_scores[country.region], "group": country.region}
    return values, region_scores


def _income_values():
    lookup = _country_lookup()
    group_scores = {}
    for group in catalog.income_groups():
        country_rows = [country for country in lookup.values() if country.income_group == group["name"]]
        scores = [row["score"] for row in groups._country_rows(country_rows) if row["score"] is not None]
        if scores:
            group_scores[group["name"]] = sum(scores) / len(scores)
    values = {}
    for country in lookup.values():
        if country.income_group in group_scores:
            values[country.iso3] = {"value": group_scores[country.income_group], "group": country.income_group}
    return values, group_scores


def _class_fill(value, low, high, palette=SEQUENTIAL):
    if value is None:
        return NEUTRAL_MISSING
    if high == low:
        return palette[2]
    position = (value - low) / (high - low)
    index = min(len(palette) - 1, max(0, int(position * len(palette))))
    return palette[index]


def _quantile(values, fractions):
    if not values:
        return []
    ordered = sorted(values)
    return [ordered[min(len(ordered) - 1, int(len(ordered) * fraction))] for fraction in fractions]


def _format(value, unit=""):
    if value is None:
        return "No data"
    if isinstance(value, (int,)) or float(value).is_integer():
        text = f"{int(value):,}"
    elif abs(value) >= 10000:
        text = f"{value:,.0f}"
    elif abs(value) >= 100:
        text = f"{value:.1f}"
    else:
        text = f"{value:.2f}"
    return f"{text} {unit}".strip()


def _layer_definition(layer):
    if layer.startswith("goal-"):
        try:
            number = int(layer.split("-", 1)[1])
        except ValueError:
            return None
        if 1 <= number <= 17:
            goal = catalog.get_goal(number)
            return {
                "key": layer,
                "label": f"Goal {number}: {goal.title if goal else ''}",
                "column": f"goal_{number}_score",
            }
    if layer.startswith("indicator-"):
        code = layer.split("-", 1)[1]
        indicator = catalog.get_indicator(code)
        if indicator:
            return {"key": layer, "label": f"{indicator.code} — {indicator.name}", "indicator": indicator}
    if layer in {"index", "trend", "availability", "freshness", "region", "income"}:
        labels = {
            "index": "SDG Index, 2023 report",
            "trend": "SDG Index change since 2015",
            "availability": "Share of indicators with a recent observation",
            "freshness": "Latest observation year",
            "region": "Regional average SDG Index",
            "income": "Income-group average SDG Index",
        }
        return {"key": layer, "label": labels[layer]}
    return None


def _values_for(layer):
    if layer == "index":
        return _report_scores("overall_score"), "score 0–100"
    if layer == "trend":
        dataset = analytics.get_dataset()
        iso_by_name = _iso_by_name()
        return {
            iso_by_name.get(row["country"]): row["change"]
            for row in dataset.movement_since_baseline
            if iso_by_name.get(row["country"])
        }, "points since 2015"
    if layer == "availability":
        return {iso3: row["pct"] for iso3, row in _availability_by_country().items()}, "% of indicators"
    if layer == "freshness":
        return _freshness_by_country(), "latest year"
    if layer == "region":
        return _region_values()[0], "score 0–100"
    if layer == "income":
        return _income_values()[0], "score 0–100"
    if layer.startswith("goal-"):
        number = int(layer.split("-", 1)[1])
        return _report_scores(f"goal_{number}_score"), "score 0–100"
    if layer.startswith("indicator-"):
        code = layer.split("-", 1)[1]
        indicator, rows = _indicator_values(code)
        if not indicator:
            return {}, ""
        return {iso3: row["value"] for iso3, row in rows.items()}, indicator.unit or ""
    return {}, ""


def _legend_for(layer, values):
    clean = [
        value["value"] if isinstance(value, dict) else value
        for value in values.values()
        if value is not None and (not isinstance(value, dict) or value.get("value") is not None)
    ]
    clean = [float(value) for value in clean if isinstance(value, (int, float))]
    if layer == "trend":
        return {
            "palette": DIVERGING,
            "labels": ["≤ −5", "−5 to 0", "0", "0 to +5", "≥ +5"],
            "range": "Change in SDG Index points, 2015–2022",
        }
    if layer == "availability":
        return {
            "palette": SEQUENTIAL,
            "labels": ["0–20%", "20–40%", "40–60%", "60–80%", "80–100%"],
            "range": "Recent observation coverage, last five years",
        }
    if layer == "freshness":
        return {
            "palette": SEQUENTIAL,
            "labels": ["Before 2015", "2015–2019", "2020–2021", "2022–2023", "2024–2025"],
            "range": "Most recent observation year",
        }
    if layer in {"index", "region", "income"} or layer.startswith("goal-"):
        return {
            "palette": SEQUENTIAL,
            "labels": ["<50", "50–60", "60–70", "70–80", "80+"],
            "range": "Score 0–100",
        }
    if clean:
        cuts = _quantile(clean, [0.2, 0.4, 0.6, 0.8])
        unit = _values_for(layer)[1]
        return {
            "palette": SEQUENTIAL,
            "labels": [f"<{cuts[0]:.2g}", f"{cuts[0]:.2g}–{cuts[1]:.2g}",
                       f"{cuts[1]:.2g}–{cuts[2]:.2g}", f"{cuts[2]:.2g}–{cuts[3]:.2g}",
                       f">{cuts[3]:.2g}"] if len(cuts) == 4 else [],
            "range": f"Country values ({unit})" if unit else "Country values",
        }
    return {"palette": SEQUENTIAL, "labels": [], "range": "No observations"}


def _fill_for(layer, value, legend):
    if value is None:
        return NEUTRAL_MISSING
    if isinstance(value, dict):
        value = value.get("value")
    if value is None:
        return NEUTRAL_MISSING
    value = float(value)
    if layer == "trend":
        if value <= -5:
            return DIVERGING[0]
        if value < 0:
            return DIVERGING[1]
        if value == 0:
            return DIVERGING[2]
        if value < 5:
            return DIVERGING[3]
        return DIVERGING[4]
    if layer in {"index", "region", "income"} or layer.startswith("goal-"):
        if value < 50:
            return SEQUENTIAL[0]
        if value < 60:
            return SEQUENTIAL[1]
        if value < 70:
            return SEQUENTIAL[2]
        if value < 80:
            return SEQUENTIAL[3]
        return SEQUENTIAL[4]
    if layer == "availability":
        return SEQUENTIAL[min(4, max(0, int(value / 20)))]
    if layer == "freshness":
        if value < 2015:
            return SEQUENTIAL[0]
        if value < 2020:
            return SEQUENTIAL[1]
        if value < 2022:
            return SEQUENTIAL[2]
        if value < 2024:
            return SEQUENTIAL[3]
        return SEQUENTIAL[4]
    labels = legend.get("labels") or []
    if not labels:
        return SEQUENTIAL[2]
    # Use the quintile cuts stored on the legend.
    cuts = legend.get("_cuts") or []
    if cuts:
        if value < cuts[0]:
            return SEQUENTIAL[0]
        if value < cuts[1]:
            return SEQUENTIAL[1]
        if value < cuts[2]:
            return SEQUENTIAL[2]
        if value < cuts[3]:
            return SEQUENTIAL[3]
        return SEQUENTIAL[4]
    return SEQUENTIAL[2]


def map_payload(layer):
    definition = _layer_definition(layer)
    if not definition:
        layer = "index"
        definition = _layer_definition(layer)
    values, unit = _values_for(layer)
    legend = _legend_for(layer, values)
    clean = [float(value["value"] if isinstance(value, dict) else value)
             for value in values.values()
             if value is not None and (not isinstance(value, dict) or value.get("value") is not None)]
    legend["_cuts"] = _quantile(clean, [0.2, 0.4, 0.6, 0.8]) if clean and layer.startswith("indicator-") else []
    lookup = _country_lookup()
    features = []
    for feature in geometry():
        iso3 = feature["code"]
        country = lookup.get(iso3)
        payload = values.get(iso3)
        value = payload.get("value") if isinstance(payload, dict) else payload
        display = _format(value, unit) if value is not None else "No data"
        features.append({
            **feature,
            "name": country.name if country else feature.get("name", iso3),
            "value": value,
            "display": display,
            "fill": _fill_for(layer, payload, legend),
            "url": f"/country/{country.name}/" if country else "",
            "available": value is not None,
        })
    return {
        "layer": layer,
        "label": definition["label"],
        "unit": unit,
        "features": features,
        "legend": legend,
        "values": values,
    }


def layer_options():
    goal_options = [
        {"value": f"goal-{goal.number}", "label": f"Goal {goal.number}: {goal.title}"}
        for goal in catalog.all_goals()
    ]
    cached = cache.get("intel:dashboard:layers")
    if cached is not None:
        return cached
    indicator_ids = list(
        Observation.objects.values("indicator_id")
        .annotate(obs_count=Count("id"))
        .filter(obs_count__gt=0)
        .values_list("indicator_id", flat=True)
    )
    indicators = (
        Indicator.objects.filter(pk__in=indicator_ids)
        .select_related("goal", "source")
        .order_by("sort_order", "code")
    )
    indicator_options = [
        {"value": f"indicator-{indicator.code}",
         "label": f"{indicator.code} — {indicator.name}"}
        for indicator in indicators
    ]
    result = {
        "base": [
            {"value": "index", "label": "SDG Index, 2023 report"},
            {"value": "trend", "label": "SDG Index change since 2015"},
            {"value": "availability", "label": "Data availability"},
            {"value": "freshness", "label": "Data freshness"},
            {"value": "region", "label": "Regional performance"},
            {"value": "income", "label": "Income-group performance"},
        ],
        "goals": goal_options,
        "indicators": indicator_options,
    }
    cache.set("intel:dashboard:layers", result, 300)
    return result


def dashboard(layer="index"):
    summary = analytics.home_summary()
    counts = catalog.counts()
    coverage = observations.coverage_summary()
    distribution_values = [row["score"] for row in summary["leaderboard"] if row["score"] is not None]
    buckets = []
    for low in range(0, 100, 10):
        high = low + 10
        count = sum(1 for value in distribution_values if low <= value < high)
        if low == 90:
            count = sum(1 for value in distribution_values if value >= 90)
        buckets.append({"label": f"{low}–{high}", "low": low, "count": count})
    max_bucket = max((bucket["count"] for bucket in buckets), default=0)

    group_rows = groups.group_index()
    income_rows = []
    dataset = analytics.get_dataset()
    for name, label in [
        ("High-income Countries", "High income"),
        ("Upper-middle-income Countries", "Upper middle income"),
        ("Lower-middle-income Countries", "Lower middle income"),
        ("Low-income Countries", "Low income"),
    ]:
        frame = dataset.by_entity.get(name)
        rows = [country for country in catalog.all_countries() if country.income_group == label]
        scores = []
        for country in rows:
            if country.name not in dataset.ranked.index:
                continue
            value = dataset.ranked.loc[country.name]["overall_score"]
            if value is not None and not (isinstance(value, float) and value != value):
                scores.append(float(value))
        income_rows.append({
            "name": label,
            "aggregate": name,
            "published": round(float(frame.iloc[-1]["sdg_index_score"]), 1) if frame is not None else None,
            "mean": round(sum(scores) / len(scores), 1) if scores else None,
            "countries": len(rows),
            "slug": catalog_income_slug(label),
        })
    income_rows.sort(key=lambda row: ["High income", "Upper middle income", "Lower middle income", "Low income"].index(row["name"]))

    movement = analytics.get_dataset().movement_since_baseline
    improving = [row for row in movement if row["change"] > 0]
    declining = [row for row in movement if row["change"] < 0]
    statuses = observations.status_counts()
    source_rows = observations.source_counts()
    return {
        "summary": summary,
        "counts": counts,
        "coverage": coverage,
        "statuses": statuses,
        "sources": source_rows,
        "distribution": buckets,
        "max_bucket": max_bucket,
        "regions": group_rows["regions"],
        "income_groups": income_rows,
        "heatmap": relationships.region_goal_heatmap(),
        "map": map_payload(layer),
        "layers": layer_options(),
        "availability": _availability_by_country(),
        "freshness": _freshness_by_country(),
        "world_series": summary["world_series"],
        "improving_count": len(improving),
        "declining_count": len(declining),
        "strongest_movers": improving[:6],
        "weakest_movers": list(reversed(declining))[:6] if declining else [],
        "world_goals_up": [goal for goal in summary["world_goals"]
                           if (goal.get("change_since_baseline") or 0) > 0],
        "world_goals_down": summary["world_goals_backwards"],
        "chart_data": {
            "trend": {
                "series": [{"label": "World", "color": "#0A97D9", "points": summary["world_series"]}],
                "yLabel": "SDG Index score",
            }
        },
        "latest_update": catalog.latest_data_update(),
    }


def catalog_income_slug(name):
    from ..reference import INCOME_SLUGS

    return INCOME_SLUGS.get(name, "")