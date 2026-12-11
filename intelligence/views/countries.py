from __future__ import annotations

from django.http import Http404
from django.shortcuts import redirect
from django.urls import reverse

from information import analytics

from ..models import Country, ResearchDocument
from ..services import catalog, countries, observations, progress, trends
from .common import integer, page_meta, render as page

SECTIONS = {
    "economy": "economy",
    "demographics": "demographics",
    "social": "social",
    "environment": "environment",
    "governance": "governance",
    "indicators": "indicators",
    "history": "history",
    "research": "research",
    "progress": "progress",
    "report": "report",
}


def _structure(theme, codes):
    if not codes:
        return None
    by_code = {entry["indicator"].code: entry for entry in theme["indicators"]}
    rows = []
    for code in codes:
        entry = by_code.get(code)
        if not entry or not entry["latest"]:
            continue
        rows.append({
            "label": entry["indicator"].name.split("(")[0].strip(),
            "value": entry["latest"]["value"],
            "year": entry["latest"]["year"],
            "unit": entry["latest"]["unit"],
            "status": entry["latest"]["status"],
        })
    if not rows:
        return None
    total = sum(row["value"] for row in rows)
    for row in rows:
        row["pct"] = round(row["value"] / total * 100, 1) if total else None
    return {"rows": rows, "total": total}


def countries_index(request):
    query = (request.GET.get("q") or "").strip()
    region = (request.GET.get("region") or "").strip()
    income = (request.GET.get("income") or "").strip()
    sort = request.GET.get("sort") or "score"
    page_number = integer(request, "page", 1, 1)
    page_size = 30

    summary = analytics.home_summary()
    score_map = {row["country"]: row for row in summary["leaderboard"]}
    rows = []
    for country in catalog.all_countries():
        if region and country.region != region:
            continue
        if income and country.income_group != income:
            continue
        if query:
            needle = query.casefold()
            haystack = f"{country.name} {country.official_name} {country.iso3} {country.iso2} {country.capital}".casefold()
            if needle not in haystack:
                continue
        leader = score_map.get(country.name, {})
        rows.append({
            "country": country,
            "score": leader.get("score"),
            "rank": leader.get("rank"),
            "region": country.region,
            "income_group": country.income_group,
        })
    if sort == "name":
        rows.sort(key=lambda row: row["country"].name.casefold())
    elif sort == "rank":
        rows.sort(key=lambda row: (row["rank"] is None, row["rank"] or 9999))
    else:
        rows.sort(key=lambda row: (row["score"] is None, -(row["score"] or 0)))
    total = len(rows)
    start = (page_number - 1) * page_size
    return page(request, "intelligence/countries.html", {
        "active": "countries",
        "rows": rows[start:start + page_size],
        "meta": page_meta(request, total, page_number, page_size),
        "filters": {"q": query, "region": region, "income": income, "sort": sort},
        "regions": catalog.regions(),
        "income_groups": catalog.income_groups(),
        "total": total,
    })


def country_section(request, country_name, section):
    country = catalog.get_country(country_name)
    if country is None:
        raise Http404(f"No country data for {country_name!r}")
    if country.name != country_name and section:
        return redirect("country_section", country_name=country.name, section=section, permanent=True)
    if section not in SECTIONS:
        raise Http404("Unknown country page")
    if section == "report":
        return redirect(f"{reverse('report_builder')}?type=country&country={country.name}")

    profile = countries.build_profile(country)
    base = {
        "active": "countries",
        "country": country,
        "profile": profile,
        "sections": [
            ("overview", "Overview", reverse("country", args=[country.name])),
            ("sdg", "SDG performance", reverse("country", args=[country.name])),
            ("economy", "Economy", reverse("country_section", args=[country.name, "economy"])),
            ("demographics", "Demographics", reverse("country_section", args=[country.name, "demographics"])),
            ("social", "Social development", reverse("country_section", args=[country.name, "social"])),
            ("environment", "Environment", reverse("country_section", args=[country.name, "environment"])),
            ("governance", "Governance", reverse("country_section", args=[country.name, "governance"])),
            ("indicators", "Indicators", reverse("country_section", args=[country.name, "indicators"])),
            ("history", "Historical trends", reverse("country_section", args=[country.name, "history"])),
            ("progress", "2030 progress", reverse("country_section", args=[country.name, "progress"])),
            ("research", "Research & news", reverse("country_section", args=[country.name, "research"])),
            ("report", "Report", f"{reverse('report_builder')}?type=country&country={country.name}"),
        ],
        "current_section": section,
    }

    if section in countries.THEME_LABELS:
        theme = profile["themes"][section]
        sparklines = {
            entry["indicator"].code: entry["points"]
            for entry in theme["indicators"] if entry["points"]
        }
        structure = _structure(theme, {
            "economy": ["NV.AGR.TOTL.ZS", "NV.IND.TOTL.ZS", "NV.SRV.TOTL.ZS"],
            "demographics": ["SP.POP.0014.TO.ZS", "SP.POP.1564.TO.ZS", "SP.POP.65UP.TO.ZS"],
        }.get(section, []))
        population_projection = None
        if section == "demographics":
            population_indicator = catalog.get_indicator("SP.POP.TOTL")
            if population_indicator:
                points = observations.series(population_indicator, country=country)
                projection = trends.select_forecast(points, target_year=2050)
                if projection.get("status") == "ok":
                    population_projection = {
                        "value": projection["primary"]["predicted_value"],
                        "year": 2050,
                        "latest": points[-1] if points else None,
                        "note": projection["primary"].get("method_notes", ""),
                    }
        return page(request, "intelligence/country_theme.html", {
            **base,
            "theme": theme,
            "theme_key": section,
            "structure": structure,
            "population_projection": population_projection,
            "chart_data": {"sparklines": sparklines},
            "page_title": f"{country.name}: {theme['label']}",
        })

    if section == "indicators":
        theme = request.GET.get("theme") or ""
        search = request.GET.get("q") or ""
        sort = request.GET.get("sort") or "name"
        page_number = integer(request, "page", 1, 1)
        table = countries.indicator_table(
            country, theme=theme or None, search=search, sort=sort,
            page=page_number, page_size=50,
        )
        return page(request, "intelligence/country_indicators.html", {
            **base,
            "table": table,
            "themes": countries.THEMES,
            "page_title": f"{country.name}: indicators",
        })

    if section == "history":
        sdg = profile["sdg"]
        goal_history = [
            {
                "goal": goal,
                "points": goal["series"],
                "change": goal["change"],
                "change_since_baseline": goal["change_since_baseline"],
            }
            for goal in sdg["goals"] if sdg
        ] if sdg else []
        indicator_history = []
        for theme in profile["themes"].values():
            for entry in theme["indicators"]:
                if entry["stats"].get("n", 0) >= 5:
                    indicator_history.append(entry)
        indicator_history.sort(key=lambda entry: entry["stats"]["n"], reverse=True)
        history_chart = None
        if sdg:
            series = [{"label": country.name, "color": "#0A97D9", "points": sdg["index_series"]}]
            if sdg["region_series"]:
                series.append({"label": f"{sdg['region_name']} average", "color": "#DDA63A",
                               "points": sdg["region_series"], "dashed": True})
            series.append({"label": "World", "color": "#8C97A8", "points": sdg["world_series"], "dashed": True})
            history_chart = {"series": series, "yLabel": "SDG Index score"}
        sparklines = {
            entry["indicator"].code: entry["points"]
            for entry in indicator_history[:18] if entry["points"]
        }
        return page(request, "intelligence/country_history.html", {
            **base,
            "sdg": sdg,
            "goal_history": goal_history,
            "indicator_history": indicator_history[:18],
            "chart_data": {"trend": history_chart, "sparklines": sparklines},
            "page_title": f"{country.name}: historical trends",
        })

    if section == "progress":
        data = progress.country_progress(country)
        return page(request, "intelligence/progress_country.html", {
            **base,
            **data,
            "indicators": progress.tracker_indicators(),
            "page_title": f"{country.name}: 2030 progress",
        })

    if section == "research":
        from django.core.cache import cache
        import re

        documents = ResearchDocument.objects.filter(country=country).order_by("organization", "title")
        global_documents = ResearchDocument.objects.filter(country__isnull=True)[:12]
        safe_name = re.sub(r"[^a-zA-Z0-9_-]", "_", country.name)
        news = cache.get(f"sdg_news_{safe_name}_6")
        return page(request, "intelligence/country_research.html", {
            **base,
            "documents": documents,
            "global_documents": global_documents,
            "news": news,
            "page_title": f"{country.name}: research and official sources",
        })

    raise Http404("Unknown country page")