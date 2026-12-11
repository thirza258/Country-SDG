"""Search across countries, goals, targets, indicators, sources and research."""

from __future__ import annotations

import difflib
import re

from django.db.models import Q

from ..models import Country, DataSource, Indicator, ResearchDocument, SavedReport, SDGGoal, SDGTarget
from . import catalog

ENTITY_LIMIT = 8


def _tokens(query):
    return [token for token in re.split(r"\s+", query.strip()) if len(token) >= 2]


def _filter_tokens(queryset, tokens, fields):
    condition = Q()
    for token in tokens:
        token_condition = Q()
        for field in fields:
            token_condition |= Q(**{f"{field}__icontains": token})
        condition |= token_condition
    return queryset.filter(condition) if tokens else queryset.none()


def _country_results(tokens, query):
    queryset = _filter_tokens(
        Country.objects.all(), tokens,
        ["name", "official_name", "iso3", "iso2", "capital"],
    )
    rows = []
    for country in queryset[:ENTITY_LIMIT]:
        rows.append({
            "type": "Country",
            "title": f"{country.flag_emoji} {country.name}".strip(),
            "subtitle": " · ".join(part for part in [
                country.region, country.income_group, country.iso3
            ] if part),
            "url": f"/country/{country.name}/",
            "meta": f"SDG profile, economy, demographics and {country.region or 'country'} data",
        })
    return rows


def _goal_results(tokens):
    queryset = _filter_tokens(SDGGoal.objects.all(), tokens, ["title", "description"])
    # A numeric token such as "6" or "SDG 6" should find the goal number too.
    for token in tokens:
        if token.isdigit():
            queryset = queryset | SDGGoal.objects.filter(number=int(token))
    rows = []
    for goal in queryset.distinct()[:ENTITY_LIMIT]:
        rows.append({
            "type": "SDG goal",
            "title": f"Goal {goal.number}: {goal.title}",
            "subtitle": f"{goal.targets.count()} targets",
            "url": f"/goal/{goal.number}/",
            "meta": goal.description[:160],
        })
    return rows


def _target_results(tokens):
    queryset = _filter_tokens(SDGTarget.objects.select_related("goal"), tokens,
                              ["code", "title", "description"])
    rows = []
    for target in queryset[:ENTITY_LIMIT]:
        rows.append({
            "type": "SDG target",
            "title": f"Target {target.code}: {target.title[:150]}",
            "subtitle": f"Goal {target.goal.number} — {target.goal.title}",
            "url": f"/target/{target.code}/",
            "meta": target.description[:160],
        })
    return rows


def _indicator_results(tokens):
    queryset = _filter_tokens(
        Indicator.objects.select_related("goal", "target", "source"),
        tokens, ["code", "name", "definition", "subtheme"],
    )
    rows = []
    for indicator in queryset[:ENTITY_LIMIT]:
        rows.append({
            "type": "Indicator",
            "title": f"{indicator.code} — {indicator.name}",
            "subtitle": " · ".join(part for part in [
                indicator.framework, indicator.unit,
                f"Goal {indicator.goal.number}" if indicator.goal else "",
            ] if part),
            "url": f"/indicator/{indicator.code}/",
            "meta": indicator.definition[:160],
        })
    return rows


def _source_results(tokens):
    queryset = _filter_tokens(DataSource.objects.all(), tokens,
                              ["organization", "dataset_name", "description"])
    return [{
        "type": "Data source",
        "title": source.organization,
        "subtitle": source.dataset_name,
        "url": f"/sources/#{source.key}",
        "meta": source.description[:160],
    } for source in queryset[:ENTITY_LIMIT]]


def _document_results(tokens):
    queryset = _filter_tokens(ResearchDocument.objects.all(), tokens,
                              ["title", "organization", "summary", "document_type"])
    return [{
        "type": "Research document",
        "title": document.title,
        "subtitle": document.organization,
        "url": f"/research/documents/#doc-{document.pk}",
        "meta": (document.summary or "")[:160],
    } for document in queryset[:ENTITY_LIMIT]]


def _report_results(tokens):
    queryset = _filter_tokens(SavedReport.objects.all(), tokens, ["title", "report_type"])
    return [{
        "type": "Saved report",
        "title": report.title,
        "subtitle": report.get_report_type_display(),
        "url": f"/reports/{report.token}/",
        "meta": f"Saved {report.updated_at:%Y-%m-%d}",
    } for report in queryset[:ENTITY_LIMIT]]


def _group_results(tokens):
    rows = []
    for region in catalog.regions():
        if all(token.casefold() in region["name"].casefold() for token in tokens):
            rows.append({
                "type": "Region",
                "title": region["name"],
                "subtitle": f"{region['count']} countries",
                "url": f"/region/{catalog_region_slug(region['name'])}/",
                "meta": "Regional SDG performance and indicator comparison",
            })
    for group in catalog.income_groups():
        if all(token.casefold() in group["name"].casefold() for token in tokens):
            rows.append({
                "type": "Income group",
                "title": group["name"],
                "subtitle": f"{group['count']} countries",
                "url": f"/income-group/{catalog_income_slug(group['name'])}/",
                "meta": "Income-group SDG performance and indicator comparison",
            })
    return rows


def catalog_region_slug(name):
    from ..reference import REGION_SLUGS

    return REGION_SLUGS.get(name, "")


def catalog_income_slug(name):
    from ..reference import INCOME_SLUGS

    return INCOME_SLUGS.get(name, "")


def search(query):
    tokens = _tokens(query)
    if not tokens:
        return {"query": query, "groups": [], "total": 0}
    groups = [
        ("Countries", _country_results(tokens, query)),
        ("SDG goals", _goal_results(tokens)),
        ("Targets", _target_results(tokens)),
        ("Indicators", _indicator_results(tokens)),
        ("Regions and income groups", _group_results(tokens)),
        ("Data sources", _source_results(tokens)),
        ("Research", _document_results(tokens)),
        ("Saved reports", _report_results(tokens)),
    ]
    groups = [(title, rows) for title, rows in groups if rows]
    total = sum(len(rows) for _, rows in groups)
    return {"query": query, "groups": groups, "total": total}


def suggestions(query):
    names = [country.name for country in Country.objects.all()]
    names += [f"Goal {goal.number}: {goal.title}" for goal in SDGGoal.objects.all()]
    names += [f"{indicator.code} — {indicator.name}" for indicator in Indicator.objects.all()[:600]]
    return difflib.get_close_matches(query, names, n=8, cutoff=0.45)


def single_country_match(query):
    """Return the country only when the whole query is a country name/code."""
    tokens = _tokens(query)
    if len(tokens) != 1:
        return None
    return catalog.get_country(tokens[0])