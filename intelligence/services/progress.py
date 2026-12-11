"""2030 progress and transparent forecasting.

The tracker only projects series with enough observations and a sensible time
span.  A projection is never written into the observation table; it lives in
``Forecast`` and is labelled as a projection everywhere it appears.
"""

from __future__ import annotations

from collections import defaultdict
from statistics import mean, median

from django.core.cache import cache
from django.db.models import Count, Max

from ..models import Country, Forecast, Indicator, Observation
from . import catalog, observations, trends

TRACKER_FRAMEWORKS = {"UN SDG", "SDSN SDG Index"}


def tracker_indicators():
    """Supported frameworks with at least one stored observation.

    Indicators without an official numeric target are included: the tracker
    still shows their latest value, trend and projection, but marks the target
    as undefined rather than inventing a threshold.
    """
    indicator_ids = list(
        Observation.objects.values("indicator_id")
        .annotate(observation_count=Count("id"))
        .filter(observation_count__gt=0)
        .values_list("indicator_id", flat=True)
    )
    return list(
        Indicator.objects.filter(
            pk__in=indicator_ids,
            framework__in=TRACKER_FRAMEWORKS,
        )
        .exclude(edition__icontains="2023")
        .select_related("goal", "source")
        .order_by("sort_order", "code")
    )


def _series_by_country(indicator):
    queryset = Observation.objects.filter(indicator=indicator)
    if indicator.source_id:
        queryset = queryset.filter(source_id=indicator.source_id)
    grouped = defaultdict(list)
    for row in queryset.order_by("country_id", "year").values("country_id", "year", "value"):
        grouped[row["country_id"]].append({"year": row["year"], "value": row["value"]})
    return grouped


def indicator_summary(indicator):
    key = f"intel:progress:{indicator.pk}"
    cached = cache.get(key)
    if cached:
        return cached
    grouped = _series_by_country(indicator)
    rows = []
    statuses = {"achieved": 0, "on_track": 0, "off_track": 0,
                "insufficient_data": 0, "no_target": 0}
    historical_rates = []
    required_rates = []
    projected = []
    latest_values = []
    for country_id, points in grouped.items():
        assessment = trends.target_assessment(
            points,
            target_value=indicator.target_value,
            target_year=indicator.target_year or 2030,
            direction=indicator.direction,
        )
        if not assessment:
            continue
        statuses[assessment["status"]] = statuses.get(assessment["status"], 0) + 1
        if assessment.get("oriented_historical_rate") is not None:
            historical_rates.append(assessment["oriented_historical_rate"])
        if assessment.get("oriented_required_rate") is not None and assessment["status"] != "achieved":
            required_rates.append(assessment["oriented_required_rate"])
        if assessment.get("projected_value") is not None:
            projected.append(assessment["projected_value"])
        latest_values.append(assessment["latest"]["value"])
        rows.append({"country_id": country_id, **assessment})
    result = {
        "indicator": indicator,
        "countries": len(rows),
        "statuses": statuses,
        "latest_median": median(latest_values) if latest_values else None,
        "historical_rate_median": median(historical_rates) if historical_rates else None,
        "required_rate_median": median(required_rates) if required_rates else None,
        "projected_median": median(projected) if projected else None,
        "target_year": indicator.target_year or 2030,
        "rows": rows,
    }
    cache.set(key, result, 300)
    return result


def global_progress():
    key = "intel:progress:global"
    cached = cache.get(key)
    if cached:
        return cached
    indicators = tracker_indicators()
    summaries = [indicator_summary(indicator) for indicator in indicators]
    total = {
        "indicators": len(summaries),
        "achieved": sum(summary["statuses"].get("achieved", 0) for summary in summaries),
        "on_track": sum(summary["statuses"].get("on_track", 0) for summary in summaries),
        "off_track": sum(summary["statuses"].get("off_track", 0) for summary in summaries),
        "insufficient_data": sum(summary["statuses"].get("insufficient_data", 0) for summary in summaries),
        "no_target": sum(summary["statuses"].get("no_target", 0) for summary in summaries),
    }
    result = {"summaries": summaries, "totals": total}
    cache.set(key, result, 300)
    return result


def country_progress(country):
    rows = []
    for indicator in tracker_indicators():
        points = observations.series(indicator, country=country)
        assessment = trends.target_assessment(
            points,
            target_value=indicator.target_value,
            target_year=indicator.target_year or 2030,
            direction=indicator.direction,
        )
        if not assessment:
            continue
        assessment["indicator"] = indicator
        assessment["url"] = f"/indicator/{indicator.code}/"
        rows.append(assessment)
    return {
        "country": country,
        "rows": rows,
        "summary": {
            "total": len(rows),
            "achieved": sum(1 for row in rows if row["status"] == "achieved"),
            "on_track": sum(1 for row in rows if row["status"] == "on_track"),
            "off_track": sum(1 for row in rows if row["status"] == "off_track"),
            "insufficient": sum(1 for row in rows if row["status"] == "insufficient_data"),
            "no_target": sum(1 for row in rows if row["status"] == "no_target"),
        },
    }


def scenarios(indicator, country):
    points = observations.series(indicator, country=country)
    result = []
    for scenario in ("current", "faster", "slower", "policy", "shock"):
        forecast = trends.forecast_linear(
            points,
            target_year=indicator.target_year or 2030,
            scenario=scenario,
            target_value=indicator.target_value,
        )
        if forecast:
            forecast["label"] = dict(Forecast.SCENARIOS).get(scenario, scenario)
            result.append(forecast)
    return result


def persistence_rows(indicators=None, countries=None, target_year=2030):
    indicators = indicators or tracker_indicators()
    countries = countries or list(Country.objects.all())
    created = 0
    for indicator in indicators:
        for country in countries:
            points = observations.series(indicator, country=country)
            if len(points) < 5:
                continue
            for scenario in ("current", "faster", "slower", "policy"):
                forecast = trends.forecast_linear(
                    points,
                    target_year=target_year,
                    scenario=scenario,
                    target_value=indicator.target_value,
                )
                if not forecast:
                    continue
                Forecast.objects.update_or_create(
                    country=country,
                    indicator=indicator,
                    target_year=target_year,
                    model_name="linear",
                    scenario=scenario,
                    defaults={
                        "predicted_value": forecast["predicted_value"],
                        "lower_bound": forecast.get("lower_bound"),
                        "upper_bound": forecast.get("upper_bound"),
                        "based_on_start_year": points[0]["year"],
                        "based_on_end_year": points[-1]["year"],
                        "n_observations": forecast.get("n", len(points)),
                        "r_squared": forecast.get("r_squared"),
                        "method_notes": forecast.get("method_notes", ""),
                    },
                )
                created += 1
    return created


def indicator_forecast_table(indicator):
    summaries = indicator_summary(indicator)
    rows = []
    for row in summaries["rows"]:
        country = Country.objects.get(pk=row["country_id"])
        rows.append({
            "country": country,
            "latest": row["latest"],
            "baseline": row.get("baseline"),
            "status": row["status"],
            "probability": row.get("probability"),
            "projected_value": row.get("projected_value"),
            "required_rate": row.get("oriented_required_rate"),
            "historical_rate": row.get("oriented_historical_rate"),
            "url": f"/country/{country.name}/progress/",
        })
    rows.sort(key=lambda row: (row["status"] != "off_track", row["country"].name))
    return rows