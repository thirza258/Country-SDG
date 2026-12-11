"""Country profile assembly across every development theme."""

from __future__ import annotations

from collections import defaultdict

from django.core.cache import cache

from information import analytics

from ..models import Country, Observation
from . import catalog, observations, trends

THEMES = [
    ("economy", "Economy", "Output, labour, poverty, public finance, trade and digital access."),
    ("demographics", "Demographics", "Population, vital statistics, migration, age structure and urbanisation."),
    ("social", "Social development", "Education, health, water, sanitation, food security, gender and safety."),
    ("environment", "Environment", "Emissions, energy, forests, biodiversity, water stress and air quality."),
    ("governance", "Governance and institutions", "Worldwide Governance Indicators and statistical capacity."),
]

THEME_LABELS = {key: label for key, label, _ in THEMES}


def _country_rows(country, indicators):
    """One query for all observations of a theme, preserving source provenance."""
    return list(
        Observation.objects.filter(country=country, indicator__in=indicators)
        .select_related("indicator", "source")
        .order_by("indicator_id", "year", "source__priority")
    )


def _rows_by_indicator(rows, indicators):
    grouped = defaultdict(list)
    for row in rows:
        grouped[row.indicator_id].append(row)
    result = {}
    for indicator in indicators:
        indicator_rows = grouped.get(indicator.pk, [])
        primary = [row for row in indicator_rows
                   if indicator.source_id and row.source_id == indicator.source_id]
        if primary:
            indicator_rows = primary
        elif indicator_rows:
            best_source = min(indicator_rows, key=lambda row: row.source.priority).source_id
            indicator_rows = [row for row in indicator_rows if row.source_id == best_source]
        by_year = {}
        for row in indicator_rows:
            by_year[row.year] = row
        result[indicator.code] = [by_year[year] for year in sorted(by_year)]
    return result


def _trend_label(stats, direction):
    change = stats.get("change_since_2015")
    if change is None:
        change = stats.get("change")
    if change is None:
        return "no trend"
    if direction == "neutral":
        if abs(change) < 1e-12:
            return "unchanged"
        return "increased" if change > 0 else "decreased"
    good = change > 0 if direction == "higher" else change < 0
    if abs(change) < 1e-12:
        return "unchanged"
    return "improving" if good else "deteriorating"


def _indicator_row(indicator, rows, cutoff):
    points = trends.points_from_rows([
        {"year": row.year, "value": row.value} for row in rows
    ])
    latest = rows[-1] if rows else None
    stats = trends.series_statistics(points)
    change = stats.get("change_since_2015")
    if change is None:
        change = stats.get("change")
    return {
        "indicator": indicator,
        "unit": indicator.unit or (latest.unit if latest else ""),
        "latest": {
            "value": latest.value,
            "year": latest.year,
            "unit": latest.unit or indicator.unit,
            "status": latest.status,
            "is_estimated": latest.is_estimated,
            "source": latest.source.key,
            "organization": latest.source.organization,
            "source_record_id": latest.source_record_id,
            "quality_notes": latest.quality_notes,
        } if latest else None,
        "points": points,
        "stats": stats,
        "change": change,
        "change_label": (
            f"since {stats['change_5y_years'][0]}" if stats.get("change_5y_years") else
            (f"since {stats['first']['year']}" if stats.get("first") else "")
        ),
        "trend_label": _trend_label(stats, indicator.direction),
        "has_recent": bool(latest and latest.year >= cutoff),
        "missing_reason": None if latest else "No observation has been loaded for this indicator.",
        "url": f"/indicator/{indicator.code}/",
    }


def theme_profile(country, theme, cutoff):
    indicators = catalog.indicators_for_theme(theme)
    rows = _country_rows(country, indicators)
    by_indicator = _rows_by_indicator(rows, indicators)
    entries = [_indicator_row(indicator, by_indicator.get(indicator.code, []), cutoff)
               for indicator in indicators]
    entries.sort(key=lambda entry: (
        entry["indicator"].sort_order,
        entry["indicator"].code,
    ))
    groups = defaultdict(list)
    for entry in entries:
        groups[entry["indicator"].subtheme or "Other"].append(entry)
    with_data = [entry for entry in entries if entry["latest"]]
    recent = [entry for entry in entries if entry["has_recent"]]
    years = [entry["latest"]["year"] for entry in with_data]
    return {
        "key": theme,
        "label": THEME_LABELS.get(theme, theme.title()),
        "indicators": entries,
        "groups": [{"name": name, "indicators": items} for name, items in groups.items()],
        "with_data": len(with_data),
        "total": len(entries),
        "recent": len(recent),
        "coverage_pct": round(len(with_data) / len(entries) * 100, 1) if entries else 0,
        "recent_pct": round(len(recent) / len(entries) * 100, 1) if entries else 0,
        "latest_year": max(years) if years else None,
        "missing": [entry for entry in entries if not entry["latest"]],
    }


def overview(country):
    latest_update = (Observation.objects.filter(country=country)
                     .order_by("-retrieved_at").values_list("retrieved_at", flat=True).first())
    numeric = country.numeric_code
    links = [
        {"label": "World Bank country data", "url": f"https://data.worldbank.org/country/{country.iso3}"},
        {"label": "UN SDG country profile", "url": f"https://country-profiles.unstats.un.org/#/country?code={numeric}" if numeric else "https://unstats.un.org/sdgs/"},
        {"label": "UNDP Human Development Report", "url": "https://hdr.undp.org/data-center/specific-country-data"},
        {"label": "WHO country profile", "url": f"https://www.who.int/countries/{country.iso2.lower()}/" if country.iso2 else "https://www.who.int/countries/"},
        {"label": "UNdata", "url": "https://data.un.org/"},
    ]
    return {
        "country": country,
        "latest_update": latest_update,
        "links": links,
        "coordinates": (
            f"{abs(country.latitude):.2f}° {'N' if country.latitude >= 0 else 'S'}, "
            f"{abs(country.longitude):.2f}° {'E' if country.longitude >= 0 else 'W'}"
            if country.latitude is not None and country.longitude is not None else "Not catalogued"
        ),
        "government_type": country.government_type or "Not catalogued from a single comparable international source",
    }


def development_brief(country, sdg_profile, themes):
    """Data-driven statements; each carries the page that supports it."""
    statements = []
    if sdg_profile:
        for goal in sdg_profile.get("strongest", [])[:2]:
            statements.append({
                "kind": "strength",
                "text": f"Strongest SDG area: Goal {goal['number']} ({goal['title']}) at {goal['score']} / 100 in the {sdg_profile['snapshot']['year']} report.",
                "url": f"/goal/{goal['number']}/",
                "source": "SDSN Sustainable Development Report 2023",
            })
        for goal in sdg_profile.get("weakest", [])[:2]:
            statements.append({
                "kind": "challenge",
                "text": f"Largest remaining distance: Goal {goal['number']} ({goal['title']}) at {goal['score']} / 100.",
                "url": f"/goal/{goal['number']}/",
                "source": "SDSN Sustainable Development Report 2023",
            })
        for goal in sdg_profile.get("most_improved", [])[:2]:
            statements.append({
                "kind": "improvement",
                "text": f"Goal {goal['number']} improved by {goal['change_since_baseline']:+.1f} points since {sdg_profile['baseline_year']}.",
                "url": f"/goal/{goal['number']}/",
                "source": "SDSN SDG Index 2000–2022",
            })
        for goal in sdg_profile.get("most_declined", [])[:2]:
            statements.append({
                "kind": "decline",
                "text": f"Goal {goal['number']} fell by {goal['change_since_baseline']:.1f} points since {sdg_profile['baseline_year']}.",
                "url": f"/goal/{goal['number']}/",
                "source": "SDSN SDG Index 2000–2022",
            })
        if sdg_profile.get("index_change_since_baseline") is not None:
            statements.append({
                "kind": "progress",
                "text": (
                    f"The overall SDG Index moved {sdg_profile['index_change_since_baseline']:+.1f} points "
                    f"since {sdg_profile['baseline_year']} (from {sdg_profile['index_baseline_score']} to "
                    f"{sdg_profile['index_latest_score']})."
                ),
                "url": "/methodology/",
                "source": "SDSN SDG Index 2000–2022",
            })
    for theme in themes.values():
        missing = theme["missing"][:2]
        for entry in missing:
            statements.append({
                "kind": "gap",
                "text": f"No loaded observation for {entry['indicator'].name}.",
                "url": f"/indicator/{entry['indicator'].code}/",
                "source": "Data coverage check",
            })
    statements.append({
        "kind": "comparison",
        "text": (
            f"Regional peers in {country.region or 'the same region'} can be compared on the "
            f"regional intelligence page, using the same indicator definitions."
        ),
        "url": "/regions/",
        "source": "Platform grouping",
    })
    return statements[:12]


def build_profile(country):
    cache_key = f"intel:country:{country.iso3}:{catalog.counts().get('observations')}"
    cached = cache.get(cache_key)
    if cached:
        return cached
    counts = catalog.counts()
    cutoff = (counts.get("latest_year") or 0) - 5
    sdg_profile = analytics.country_profile(country.name)
    themes = {key: theme_profile(country, key, cutoff) for key, _, _ in THEMES}
    result = {
        "country": country,
        "overview": overview(country),
        "sdg": sdg_profile,
        "themes": themes,
        "brief": development_brief(country, sdg_profile, themes),
        "counts": counts,
        "cutoff": cutoff,
    }
    cache.set(cache_key, result, 300)
    return result


def indicator_table(country, *, theme=None, search="", sort="name", page=1, page_size=50):
    indicators = catalog.all_indicators()
    if theme:
        indicators = [indicator for indicator in indicators if indicator.theme == theme]
    if search:
        needle = search.casefold()
        indicators = [indicator for indicator in indicators
                      if needle in indicator.name.casefold() or needle in indicator.code.casefold()]
    latest = observations.latest_by_indicator(country, indicators)
    rows = []
    for indicator in indicators:
        observation = latest.get(indicator.pk)
        rows.append({
            "indicator": indicator,
            "latest": observation,
            "value": observation["value"] if observation else None,
            "year": observation["year"] if observation else None,
            "unit": observation["unit"] if observation else indicator.unit,
            "status": observation["status"] if observation else "no data",
            "source": observation["source"] if observation else "",
        })
    if sort == "value":
        rows.sort(key=lambda row: (row["value"] is None, -(row["value"] or 0)))
    elif sort == "year":
        rows.sort(key=lambda row: (row["year"] is None, -(row["year"] or 0)))
    elif sort == "code":
        rows.sort(key=lambda row: row["indicator"].code)
    else:
        rows.sort(key=lambda row: row["indicator"].name.casefold())
    total = len(rows)
    start = max(0, (page - 1) * page_size)
    return {
        "rows": rows[start:start + page_size],
        "total": total,
        "page": page,
        "pages": max(1, (total + page_size - 1) // page_size),
        "theme": theme,
        "search": search,
        "sort": sort,
    }


def country_dashboard_row(country):
    profile = build_profile(country)
    sdg = profile["sdg"]
    return {
        "country": country,
        "score": sdg["snapshot"]["score"] if sdg else None,
        "rank": sdg["snapshot"]["rank"] if sdg else None,
        "region": country.region,
        "income_group": country.income_group,
        "coverage": sum(theme["with_data"] for theme in profile["themes"].values()),
        "total": sum(theme["total"] for theme in profile["themes"].values()),
    }