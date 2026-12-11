from __future__ import annotations

from django.shortcuts import redirect

from ..services import catalog, search as search_service
from .common import render as page


def search(request):
    query = (request.GET.get("q") or "").strip()
    if not query:
        return redirect("home")
    country = catalog.get_country(query)
    if country:
        return redirect("country", country_name=country.name)
    # Legacy country/aggregate resolution (for example "World") is retained.
    from information import analytics

    profile = analytics.country_profile(query)
    if profile:
        return redirect("country", country_name=profile["name"])
    results = search_service.search(query)
    return page(request, "intelligence/search.html", {
        "active": "search",
        "query": query,
        "results": results,
        "suggestions": search_service.suggestions(query) if results["total"] == 0 else [],
        "popular": [
            ("Indonesia poverty", "/search/?q=Indonesia+poverty"),
            ("SDG 6 target 6.1", "/target/6.1/"),
            ("Maternal mortality", "/indicator/3.1.1/"),
            ("Renewable energy by country", "/indicator/EG.FEC.RNEW.ZS/"),
            ("Highest CO2 emissions per capita", "/explorer/?indicator=EN.GHG.CO2.PC.CE.AR5&sort=value"),
            ("Education spending in Southeast Asia", "/explorer/?indicator=SE.XPD.TOTL.GD.ZS&region=East+Asia+%26+Pacific"),
        ],
    }, status=404 if results["total"] == 0 else 200)