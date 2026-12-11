"""Observation selection, provenance and coverage summaries.

The selected value for an indicator comes from that indicator's declared
primary source.  Secondary sources are retained and can be compared, but they
are never averaged into the selected series.  If an indicator has no declared
source, the lowest ``DataSource.priority`` number wins deterministically.
"""

from __future__ import annotations

from collections import defaultdict
from statistics import mean, median

from django.db.models import Count, Max, Min, Q

from ..models import Country, Indicator, Observation
from . import trends


def _source_map():
    from .catalog import all_sources

    return {source.pk: source for source in all_sources()}


def selected_queryset(indicator, *, include_all_sources=False):
    queryset = Observation.objects.filter(indicator=indicator)
    if not include_all_sources and indicator.source_id:
        queryset = queryset.filter(source_id=indicator.source_id)
    return queryset.select_related("country", "source")


def observation_dict(observation):
    return {
        "id": observation.pk,
        "year": observation.year,
        "value": observation.value,
        "unit": observation.unit,
        "status": observation.status,
        "is_estimated": observation.is_estimated,
        "disaggregation": observation.disaggregation,
        "source": observation.source.key,
        "source_name": observation.source.dataset_name,
        "organization": observation.source.organization,
        "source_record_id": observation.source_record_id,
        "quality_notes": observation.quality_notes,
        "retrieved_at": observation.retrieved_at,
        "metadata": observation.metadata,
    }


def series(indicator, country=None, *, start=None, end=None, source_key=None,
           include_all_sources=False):
    queryset = selected_queryset(indicator, include_all_sources=include_all_sources)
    if country is not None:
        queryset = queryset.filter(country=country)
    if source_key:
        queryset = queryset.filter(source__key=source_key)
    if start is not None:
        queryset = queryset.filter(year__gte=start)
    if end is not None:
        queryset = queryset.filter(year__lte=end)
    rows = queryset.order_by("year").values(
        "year", "value", "unit", "status", "is_estimated", "disaggregation",
        "source__key", "source__organization", "source_record_id", "quality_notes",
    )
    result = []
    for row in rows:
        result.append({
            "year": row["year"],
            "value": row["value"],
            "unit": row["unit"],
            "status": row["status"],
            "is_estimated": row["is_estimated"],
            "disaggregation": row["disaggregation"],
            "source": row["source__key"],
            "organization": row["source__organization"],
            "source_record_id": row["source_record_id"],
            "quality_notes": row["quality_notes"],
        })
    return result


def series_for_countries(indicator, countries, **kwargs):
    result = {}
    for country in countries:
        result[country.iso3] = series(indicator, country=country, **kwargs)
    return result


def latest(indicator, country, *, before_year=None, source_key=None, include_all_sources=False):
    queryset = selected_queryset(indicator, include_all_sources=include_all_sources).filter(country=country)
    if source_key:
        queryset = queryset.filter(source__key=source_key)
    if before_year is not None:
        queryset = queryset.filter(year__lte=before_year)
    row = queryset.order_by("-year", "source__priority").first()
    return observation_dict(row) if row else None


def latest_by_indicator(country, indicators=None):
    """Latest selected observation for every indicator for one country.

    The query is intentionally bounded to one country.  A declared primary
    source always beats a secondary source at the same year; otherwise the
    most recent year wins.
    """
    queryset = Observation.objects.filter(country=country).select_related("indicator", "source")
    if indicators is not None:
        queryset = queryset.filter(indicator__in=indicators)
    best = {}
    for observation in queryset.order_by("indicator_id", "-year", "source__priority"):
        current = best.get(observation.indicator_id)
        if current is None:
            best[observation.indicator_id] = observation
            continue
        if observation.year > current.year:
            best[observation.indicator_id] = observation
            continue
        if observation.year == current.year:
            primary_id = observation.indicator.source_id
            if observation.source_id == primary_id and current.source_id != primary_id:
                best[observation.indicator_id] = observation
            elif (observation.source_id != primary_id and current.source_id != primary_id
                  and observation.source.priority < current.source.priority):
                best[observation.indicator_id] = observation
    return {indicator_id: observation_dict(observation) for indicator_id, observation in best.items()}


def latest_per_country(indicator, *, before_year=None, source_key=None):
    queryset = Observation.objects.filter(indicator=indicator).select_related("country", "source")
    if indicator.source_id and not source_key:
        queryset = queryset.filter(source_id=indicator.source_id)
    if source_key:
        queryset = queryset.filter(source__key=source_key)
    if before_year is not None:
        queryset = queryset.filter(year__lte=before_year)
    best = {}
    for observation in queryset.order_by("country_id", "-year", "source__priority"):
        if observation.country_id not in best:
            best[observation.country_id] = observation
    return best


def indicator_summary(indicator):
    rows = latest_per_country(indicator)
    values = [observation.value for observation in rows.values()]
    years = [observation.year for observation in rows.values()]
    coverage = {
        "countries": len(rows),
        "total_countries": Country.objects.count(),
        "coverage_pct": round(len(rows) / Country.objects.count() * 100, 1) if Country.objects.count() else 0,
        "latest_year": max(years) if years else None,
        "earliest_year": min(years) if years else None,
        "mean": mean(values) if values else None,
        "median": median(values) if values else None,
        "min": min(values) if values else None,
        "max": max(values) if values else None,
    }
    total_obs = Observation.objects.filter(indicator=indicator).aggregate(
        count=Count("id"), first=Min("year"), last=Max("year")
    )
    coverage.update({
        "observations": total_obs["count"],
        "series_first_year": total_obs["first"],
        "series_last_year": total_obs["last"],
        "countries_missing": max(0, coverage["total_countries"] - coverage["countries"]),
    })
    if coverage["latest_year"]:
        recent = Observation.objects.filter(
            indicator=indicator, year__gte=coverage["latest_year"] - 5
        ).values("country_id").distinct().count()
        coverage["recent_countries"] = recent
        coverage["recent_pct"] = round(recent / coverage["total_countries"] * 100, 1) if coverage["total_countries"] else 0
    else:
        coverage["recent_countries"] = 0
        coverage["recent_pct"] = 0
    return coverage


def regional_comparison(indicator, *, before_year=None):
    latest_rows = latest_per_country(indicator, before_year=before_year)
    grouped = defaultdict(list)
    for observation in latest_rows.values():
        grouped[observation.country.region or "Unclassified"].append(observation.value)
    rows = []
    for region, values in grouped.items():
        rows.append({
            "region": region,
            "countries": len(values),
            "mean": mean(values),
            "median": median(values),
            "min": min(values),
            "max": max(values),
        })
    rows.sort(key=lambda row: row["mean"], reverse=indicator.direction != "lower")
    return rows


def distribution(indicator, *, bins=10, before_year=None):
    latest_rows = latest_per_country(indicator, before_year=before_year)
    values = [observation.value for observation in latest_rows.values()]
    if not values:
        return {"bins": [], "max_count": 0}
    low, high = min(values), max(values)
    if high == low:
        return {"bins": [{"label": f"{low:.2f}", "low": low, "high": high, "count": len(values)}],
                "max_count": len(values)}
    width = (high - low) / bins
    buckets = []
    for index in range(bins):
        start = low + index * width
        end = start + width
        count = sum(1 for value in values if start <= value < end or (index == bins - 1 and value == end))
        buckets.append({"label": f"{start:.2f}–{end:.2f}", "low": start, "high": end, "count": count})
    return {"bins": buckets, "max_count": max(bucket["count"] for bucket in buckets), "low": low, "high": high}


def coverage_summary():
    total = Indicator.objects.count()
    with_data = Indicator.objects.filter(observations__isnull=False).distinct().count()
    latest_year = Observation.objects.aggregate(latest=Max("year"))["latest"] or 0
    recent = (Observation.objects.filter(year__gte=latest_year - 5)
              .values("indicator_id").distinct().count())
    return {
        "total_indicators": total,
        "indicators_with_data": with_data,
        "indicators_without_data": max(0, total - with_data),
        "indicators_recent": recent,
        "latest_year": latest_year,
        "recent_pct": round(recent / total * 100, 1) if total else 0,
    }


def status_counts():
    rows = Observation.objects.values("status").annotate(count=Count("id")).order_by("-count")
    return list(rows)


def source_counts():
    rows = (Observation.objects.values("source__key", "source__organization", "source__dataset_name")
            .annotate(count=Count("id"), countries=Count("country", distinct=True),
                      indicators=Count("indicator", distinct=True))
            .order_by("-count"))
    return list(rows)


def conflicts(indicator):
    """Country-years reported by more than one source, with both values."""
    rows = (Observation.objects.filter(indicator=indicator)
            .values("country__iso3", "country__name", "year")
            .annotate(sources=Count("source", distinct=True), rows=Count("id"))
            .filter(sources__gt=1)
            .order_by("-year", "country__name")[:200])
    result = []
    for row in rows:
        details = list(Observation.objects.filter(
            indicator=indicator, country__iso3=row["country__iso3"], year=row["year"]
        ).select_related("source").values(
            "source__key", "source__organization", "value", "unit", "status"
        ))
        result.append({**row, "details": details})
    return result


def missing_countries(indicator, *, before_year=None):
    present = set(latest_per_country(indicator, before_year=before_year).keys())
    return list(Country.objects.exclude(pk__in=present).order_by("name"))


def series_points(indicator, country, **kwargs):
    return trends.points_from_rows(series(indicator, country=country, **kwargs))