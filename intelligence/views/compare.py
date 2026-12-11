from __future__ import annotations

from django.http import Http404

from ..services import catalog, compare
from .common import integer, render as page


def _selected(request):
    raw = request.GET.get("countries")
    if raw:
        values = [value.strip() for value in raw.split(",") if value.strip()]
    else:
        values = request.GET.getlist("country")
    if not values:
        values = ["Indonesia", "Malaysia", "Thailand"]
    return values


def comparison(request):
    data = compare.build_comparison(
        _selected(request),
        dimension=request.GET.get("dimension") or "sdg",
        year=integer(request, "year", 2023, 2000, 2023),
        normalise=request.GET.get("normalise") or "raw",
        series_indicator=request.GET.get("series_indicator") or None,
    )
    return page(request, "intelligence/compare.html", {
        "active": "compare",
        "data": data,
        "countries": catalog.all_countries(),
        "dimensions": compare.DIMENSIONS,
        "normalisations": compare.NORMALISATIONS,
        "year_range": range(2000, 2024),
        "selected_values": ",".join(country.iso3 for country in data["countries"]),
        "selected_iso3": [country.iso3 for country in data["countries"]],
    })


def regions_index(request):
    from ..services import groups

    data = groups.group_index()
    return page(request, "intelligence/regions.html", {
        "active": "regions",
        **data,
    })


def region_detail(request, region_slug):
    from ..reference import REGION_SLUGS
    from ..services import groups

    name = next((name for name, slug in REGION_SLUGS.items() if slug == region_slug), None)
    if name is None:
        raise Http404("Unknown region")
    profile = groups.build_group_profile(region=name)
    if not profile:
        raise Http404("Unknown region")
    return page(request, "intelligence/group_detail.html", {
        "active": "regions",
        "profile": profile,
        "group_kind": "region",
    })


def income_index(request):
    from ..services import groups

    data = groups.group_index()
    return page(request, "intelligence/income_groups.html", {
        "active": "regions",
        **data,
    })


def income_detail(request, group_slug):
    from ..reference import INCOME_SLUGS
    from ..services import groups

    name = next((name for name, slug in INCOME_SLUGS.items() if slug == group_slug), None)
    if name is None:
        raise Http404("Unknown income group")
    profile = groups.build_group_profile(income_group=name)
    if not profile:
        raise Http404("Unknown income group")
    return page(request, "intelligence/group_detail.html", {
        "active": "regions",
        "profile": profile,
        "group_kind": "income",
    })