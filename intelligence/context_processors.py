"""Site-shell context shared by the intelligence pages."""

from __future__ import annotations

from django.core.cache import cache

from information import analytics
from information.constant import GOALS, SOURCES

from .services import catalog


def platform(request):
    fallback_counts = {
        "countries": 166, "goals": 17, "targets": 169, "indicators": 0,
        "official_sdg_indicators": 251, "sources": 0, "observations": 0,
        "earliest_year": 2000, "latest_year": 2022, "recent_cutoff": 2017,
        "recent_indicators": 0, "recent_coverage_pct": 0,
    }
    try:
        counts = catalog.counts()
    except Exception:
        counts = fallback_counts
    try:
        cache_key = "intel:shell:countries"
        names = cache.get(cache_key)
        if names is None:
            names = [country.name for country in catalog.all_countries()]
            cache.set(cache_key, names, 300)
        platform_goals = catalog.all_goals()
        data_sources = catalog.all_sources()
    except Exception:
        # Legacy SimpleTestCase pages and unmigrated deployments still render
        # the original shell; the expanded pages require the catalog.
        names, platform_goals, data_sources = [], [], []
    try:
        aggregates = analytics.entity_options()["aggregates"]
    except Exception:
        aggregates = []
    return {
        "countries": names,
        "aggregates": aggregates,
        "goals": GOALS,
        "sources": SOURCES,
        "platform_goals": platform_goals,
        "portal_counts": counts,
        "data_sources": data_sources,
    }