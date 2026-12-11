from __future__ import annotations

import datetime as dt
from pathlib import Path

from django.conf import settings
from django.db.models import Count, Max, Min, Q
from django.http import FileResponse, Http404
from django.utils import timezone
from django.contrib.sitemaps.views import sitemap as django_sitemap
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from ..sitemaps import IntelligenceSitemap

from information import analytics

from ..models import DataIngestionRun, DataSource, Indicator, Observation
from ..services import catalog, dashboard, goals, observations, progress
from .common import integer, render as page


@require_GET
@never_cache
def intelligence_sitemap(request):
    return django_sitemap(request, sitemaps={"intelligence": IntelligenceSitemap})


def overview(request):
    from django.core.cache import cache

    layer = request.GET.get("layer") or "index"
    key = f"intel:overview:{layer}:{catalog.counts().get('observations')}"
    context = cache.get(key)
    if context is None:
        context = dashboard.dashboard(layer)
        cache.set(key, context, 300)
    return page(request, "intelligence/overview.html", {
        **context,
        "active": "overview",
        "page_title": "Global development overview",
    })


def methodology(request):
    counts = catalog.counts()
    coverage = observations.coverage_summary()
    return page(request, "intelligence/methodology.html", {
        "active": "methodology",
        "counts": counts,
        "coverage": coverage,
        "data_sources": catalog.all_sources(),
        "report_year": analytics.REPORT_YEAR,
        "first_year": analytics.get_dataset().first_year,
        "latest_year": analytics.get_dataset().latest_year,
    })


def sources_page(request):
    source_rows = {row["source__key"]: row for row in observations.source_counts()}
    rows = []
    for source in catalog.all_sources():
        stats = source_rows.get(source.key, {})
        rows.append({
            "source": source,
            "observations": stats.get("count", 0),
            "countries": stats.get("countries", 0),
            "indicators": stats.get("indicators", 0),
        })
    return page(request, "intelligence/sources.html", {
        "active": "sources",
        "rows": rows,
        "counts": catalog.counts(),
    })


def data_quality(request):
    coverage = observations.coverage_summary()
    statuses = observations.status_counts()
    source_counts = {row["source__key"]: row for row in observations.source_counts()}
    now = timezone.now()
    source_rows = []
    for source in catalog.all_sources():
        stats = source_counts.get(source.key, {})
        age_days = (now - source.last_success_at).days if source.last_success_at else None
        source_rows.append({
            "source": source,
            "age_days": age_days,
            "observation_count": stats.get("count", 0),
            "country_count": stats.get("countries", 0),
            "indicator_count": stats.get("indicators", 0),
        })
    recent_runs = DataIngestionRun.objects.select_related("source")[:12]
    counts = catalog.counts()
    cutoff = (counts["latest_year"] or 0) - 5
    dataset = analytics.get_dataset()
    matrix = []
    for name, row in dataset.ranked.sort_values("overall_score", ascending=False).head(30).iterrows():
        cells = []
        for number in range(1, 18):
            value = row.get(f"goal_{number}_score")
            available = value is not None and not (isinstance(value, float) and value != value)
            cells.append({
                "goal": number,
                "value": round(float(value), 1) if available else None,
                "available": bool(available),
            })
        matrix.append({"country": name, "cells": cells})
    missing_ids = list(
        Indicator.objects.values("id")
        .annotate(latest=Max("observations__year"), observation_total=Count("observations"))
        .filter(Q(observation_total=0) | Q(latest__lt=cutoff))
        .values_list("id", flat=True)
    )
    missing_recent = (
        Indicator.objects.filter(pk__in=missing_ids)
        .select_related("goal", "source")
        .order_by("goal__number", "sort_order")[:80]
    )
    return page(request, "intelligence/data_quality.html", {
        "active": "quality",
        "counts": counts,
        "coverage": coverage,
        "statuses": statuses,
        "source_rows": source_rows,
        "recent_runs": recent_runs,
        "missing_recent": missing_recent,
        "cutoff": cutoff,
        "goal_coverage": goals.goal_coverage_matrix(),
        "availability_matrix": matrix,
    })


def progress_2030(request):
    country = catalog.get_country(request.GET.get("country")) if request.GET.get("country") else None
    indicator = catalog.get_indicator(request.GET.get("indicator")) if request.GET.get("indicator") else None
    if country:
        context = progress.country_progress(country)
        return page(request, "intelligence/progress_country.html", {
            "active": "progress",
            "country": country,
            **context,
            "indicators": progress.tracker_indicators(),
        })
    if indicator:
        summary = progress.indicator_summary(indicator)
        table = progress.indicator_forecast_table(indicator)
        return page(request, "intelligence/progress_indicator.html", {
            "active": "progress",
            "indicator": indicator,
            "summary": summary,
            "table": table,
        })
    data = progress.global_progress()
    return page(request, "intelligence/progress.html", {
        "active": "progress",
        **data,
        "countries": catalog.all_countries(),
    })


DOWNLOAD_FILES = {
    "sdg_framework.json": ("data/reference/sdg_framework.json", "application/json"),
    "countries.json": ("data/reference/countries.json", "application/json"),
    "indicators.json": ("data/reference/indicators.json", "application/json"),
    "sources.json": ("data/reference/sources.json", "application/json"),
    "documents.json": ("data/reference/documents.json", "application/json"),
    "sdsn.csv": ("data/observations/sdsn.csv.gz", "text/csv"),
    "world_bank.csv": ("data/observations/world_bank.csv.gz", "text/csv"),
    "un_sdg.csv": ("data/observations/un_sdg.csv.gz", "text/csv"),
    "sdg_index_2000-2022.csv": ("data/sdg_index_2000-2022.csv", "text/csv"),
    "sustainable_development_report_2023.csv": ("data/sustainable_development_report_2023.csv", "text/csv"),
}


def download_snapshot(request, name):
    if name not in DOWNLOAD_FILES:
        raise Http404("Unknown snapshot")
    relative, content_type = DOWNLOAD_FILES[name]
    path = Path(settings.BASE_DIR) / relative
    if not path.exists():
        raise Http404("Snapshot is not bundled in this deployment")
    import gzip

    handle = gzip.open(path, "rb") if path.suffix == ".gz" else path.open("rb")
    response = FileResponse(handle, content_type=content_type)
    response["Content-Disposition"] = f'attachment; filename="{name}"'
    return response


def downloads(request):
    files = []
    for relative in (
        "data/reference/sdg_framework.json",
        "data/reference/countries.json",
        "data/reference/indicators.json",
        "data/reference/sources.json",
        "data/reference/documents.json",
        "data/observations/sdsn.csv.gz",
        "data/observations/world_bank.csv.gz",
        "data/observations/un_sdg.csv.gz",
        "data/sdg_index_2000-2022.csv",
        "data/sustainable_development_report_2023.csv",
    ):
        path = Path(settings.BASE_DIR) / relative
        if path.exists():
            files.append({
                "path": relative,
                "name": path.name.removesuffix(".gz"),
                "size": path.stat().st_size,
                "modified": dt.datetime.fromtimestamp(path.stat().st_mtime),
            })
    return page(request, "intelligence/downloads.html", {
        "active": "downloads",
        "files": files,
        "counts": catalog.counts(),
        "coverage": observations.coverage_summary(),
    })