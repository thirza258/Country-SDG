"""Cached catalogue lookups shared by pages, APIs and reports."""

from __future__ import annotations

import re
import unicodedata

from django.core.cache import cache
from django.db.models import Count, Max, Min, Q

from ..models import Country, DataSource, Indicator, Observation, SDGGoal, SDGTarget

CACHE_SECONDS = 300


def fold(value: str) -> str:
    stripped = unicodedata.normalize("NFKD", value or "")
    stripped = "".join(char for char in stripped if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", "", stripped.casefold())


def _cache_get(key, producer, timeout=CACHE_SECONDS):
    value = cache.get(key)
    if value is None:
        value = producer()
        cache.set(key, value, timeout)
    return value


def all_countries():
    return list(_cache_get("intel:countries", lambda: list(Country.objects.all())))


def country_map():
    def build():
        mapping = {}
        for country in Country.objects.all():
            for key in (country.iso3, country.iso2, country.name, country.official_name):
                if key:
                    mapping.setdefault(fold(key), country)
                    mapping.setdefault(key.casefold(), country)
        return mapping
    return _cache_get("intel:country_map", build)


def get_country(identifier):
    if not identifier:
        return None
    identifier = str(identifier).strip()
    direct = Country.objects.filter(
        Q(iso3__iexact=identifier) | Q(iso2__iexact=identifier)
        | Q(name__iexact=identifier) | Q(official_name__iexact=identifier)
    ).first()
    if direct:
        return direct
    found = country_map().get(fold(identifier)) or country_map().get(identifier.casefold())
    if found:
        return found
    # Everyday aliases ("south korea", "ivory coast", "USA") are maintained by
    # the legacy analytics layer alongside the published datasets.
    try:
        from information import analytics

        profile = analytics.country_profile(identifier)
        if profile:
            return Country.objects.filter(name=profile["name"]).first()
    except Exception:
        pass
    return None


def all_goals():
    return list(_cache_get("intel:goals", lambda: list(SDGGoal.objects.all())))


def get_goal(number):
    try:
        return SDGGoal.objects.get(number=int(number))
    except (SDGGoal.DoesNotExist, TypeError, ValueError):
        return None


def all_targets():
    return list(_cache_get("intel:targets", lambda: list(SDGTarget.objects.select_related("goal").all())))


def get_target(code):
    try:
        return SDGTarget.objects.select_related("goal").get(code=code)
    except SDGTarget.DoesNotExist:
        return None


def all_indicators():
    return list(_cache_get("intel:indicators", lambda: list(
        Indicator.objects.select_related("goal", "target", "source").all()
    )))


def get_indicator(code):
    try:
        return Indicator.objects.select_related("goal", "target", "source").get(code=code)
    except Indicator.DoesNotExist:
        return None


def indicators_for_goal(number):
    return list(Indicator.objects.filter(goal__number=number).select_related("target", "source").order_by("sort_order", "code"))


def indicators_for_target(code):
    return list(Indicator.objects.filter(target__code=code).select_related("source").order_by("code"))


def indicators_for_theme(theme):
    return list(Indicator.objects.filter(theme=theme).select_related("goal", "source").order_by("sort_order", "code"))


def all_sources():
    return list(_cache_get("intel:sources", lambda: list(DataSource.objects.all())))


def get_source(key):
    try:
        return DataSource.objects.get(key=key)
    except DataSource.DoesNotExist:
        return None


def regions():
    def build():
        rows = (Country.objects.exclude(region="")
                .values("region")
                .annotate(count=Count("id"))
                .order_by("region"))
        return [{"name": row["region"], "count": row["count"]} for row in rows]
    return _cache_get("intel:regions", build)


def income_groups():
    def build():
        rows = (Country.objects.exclude(income_group="")
                .values("income_group")
                .annotate(count=Count("id"))
                .order_by("income_group"))
        return [{"name": row["income_group"], "count": row["count"]} for row in rows]
    return _cache_get("intel:income_groups", build)


def counts():
    def build():
        latest = Observation.objects.aggregate(latest=Max("year"), earliest=Min("year"))
        latest_year = latest["latest"]
        recent_cutoff = (latest_year or 0) - 5
        recent_indicators = (Observation.objects.filter(year__gte=recent_cutoff)
                             .values("indicator_id").distinct().count())
        total_indicators = Indicator.objects.count()
        return {
            "countries": Country.objects.count(),
            "goals": SDGGoal.objects.count(),
            "targets": SDGTarget.objects.count(),
            "indicators": total_indicators,
            "official_sdg_indicators": Indicator.objects.filter(is_official_sdg=True).count(),
            "sources": DataSource.objects.count(),
            "observations": Observation.objects.count(),
            "earliest_year": latest["earliest"],
            "latest_year": latest_year,
            "recent_cutoff": recent_cutoff,
            "recent_indicators": recent_indicators,
            "recent_coverage_pct": round(recent_indicators / total_indicators * 100, 1) if total_indicators else 0,
        }
    return _cache_get("intel:counts", build, timeout=120)


def latest_data_update():
    def build():
        row = Observation.objects.aggregate(updated=Max("updated_at"))
        return row["updated"]
    return _cache_get("intel:latest_update", build, timeout=120)