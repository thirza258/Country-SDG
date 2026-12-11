"""Versioned public API (v1).

Read-only, no authentication, CORS-enabled and rate-limited per IP.  Every
observation keeps its source, unit, year and status.  Missing values are
omitted, never replaced with zero.
"""

from __future__ import annotations

import datetime as dt
from functools import wraps

from django.db.models import Count
from django.http import Http404, HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from information import analytics

from ..models import Country, DataSource, Forecast, Indicator, Observation, SavedReport
from ..services import (
    ai,
    catalog,
    compare,
    countries,
    goals,
    groups,
    observations,
    progress,
    relationships,
    search as search_service,
    trends,
)
from ..views.common import api_error, integer, json_response, page_meta, rate_limit

API_LIMIT = 120
API_WINDOW = 60


def api_endpoint(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if request.method == "OPTIONS":
            response = HttpResponse(status=204)
            response["Access-Control-Allow-Origin"] = "*"
            response["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
            response["Access-Control-Allow-Headers"] = "Content-Type"
            return response
        if not rate_limit(request, "api", API_LIMIT, API_WINDOW):
            return api_error("Rate limit exceeded. Try again shortly.", status=429)
        return view(request, *args, **kwargs)
    return wrapper


def _country_payload(country, *, score=None, rank=None):
    return {
        "iso3": country.iso3,
        "iso2": country.iso2,
        "name": country.name,
        "official_name": country.official_name,
        "region": country.region,
        "subregion": country.subregion,
        "income_group": country.income_group,
        "income_group_year": country.income_group_year,
        "capital": country.capital,
        "coordinates": {"latitude": country.latitude, "longitude": country.longitude},
        "area_km2": country.area_km2,
        "population": country.population,
        "population_year": country.population_year,
        "population_density": country.population_density,
        "urban_population_pct": country.urban_population_pct,
        "rural_population_pct": country.rural_population_pct,
        "population_growth": country.population_growth,
        "languages": country.languages,
        "currency": country.currency,
        "government_type": country.government_type,
        "flag": country.flag_emoji,
        "sdg_index_score": score,
        "sdg_index_rank": rank,
        "url": f"/country/{country.name}/",
        "api_url": f"/api/v1/countries/{country.iso3}",
    }


def _indicator_payload(indicator):
    return {
        "code": indicator.code,
        "name": indicator.name,
        "definition": indicator.definition,
        "framework": indicator.framework,
        "theme": indicator.theme,
        "subtheme": indicator.subtheme,
        "unit": indicator.unit,
        "direction": indicator.direction,
        "frequency": indicator.frequency,
        "custodian_agency": indicator.custodian_agency,
        "tier": indicator.tier,
        "goal": indicator.goal.number if indicator.goal else None,
        "target": indicator.target.code if indicator.target else None,
        "source": indicator.source.key if indicator.source else None,
        "is_official_sdg": indicator.is_official_sdg,
        "target_value": indicator.target_value,
        "target_year": indicator.target_year,
        "target_note": indicator.target_note,
        "series_code": indicator.series_code,
        "edition": indicator.edition,
        "metadata_url": indicator.metadata_url,
        "url": f"/indicator/{indicator.code}/",
        "api_url": f"/api/v1/indicators/{indicator.code}",
    }


def _observation_payload(observation):
    return {
        "country": observation.country.iso3,
        "country_name": observation.country.name,
        "indicator": observation.indicator.code,
        "source": observation.source.key,
        "organization": observation.source.organization,
        "dataset": observation.source.dataset_name,
        "year": observation.year,
        "value": observation.value,
        "unit": observation.unit or observation.indicator.unit,
        "status": observation.status,
        "is_estimated": observation.is_estimated,
        "disaggregation": observation.disaggregation,
        "retrieved_at": observation.retrieved_at.isoformat() if observation.retrieved_at else None,
        "source_record_id": observation.source_record_id,
        "quality_notes": observation.quality_notes,
        "url": f"/indicator/{observation.indicator.code}/?country={observation.country.iso3}",
    }


def _paginate(request, queryset, serializer, default_size=50, max_size=500):
    page = integer(request, "page", 1, 1)
    page_size = integer(request, "page_size", default_size, 1, max_size)
    total = queryset.count()
    start = (page - 1) * page_size
    rows = [serializer(row) for row in queryset[start:start + page_size]]
    return rows, page_meta(request, total, page, page_size)


@api_endpoint
@require_http_methods(["GET"])
def docs(request):
    return json_response({
        "name": "Country-SDG Development Intelligence API",
        "version": "v1",
        "description": "Read-only access to countries, SDG goals, targets, indicators, observations, comparisons, forecasts, sources and data-quality summaries.",
        "authentication": "None for read-only endpoints. POST /api/v1/assistant is rate-limited.",
        "rate_limit": f"{API_LIMIT} requests per {API_WINDOW} seconds per IP",
        "pagination": {"parameters": ["page", "page_size"], "max_page_size": 500},
        "principles": [
            "Every observation retains source, unit, observation year and status.",
            "Missing observations are omitted, never converted to zero.",
            "Estimates and modelled values are flagged; they are not averaged with raw observations.",
            "Forecasts are projections, not observations and not official UN targets.",
        ],
        "endpoints": {
            "countries": "/api/v1/countries",
            "country": "/api/v1/countries/{iso3}",
            "country_sections": "/api/v1/countries/{iso3}/{overview|economy|demographics|environment|governance|sdg|indicators}",
            "goals": "/api/v1/goals",
            "goal": "/api/v1/goals/{goalNumber}",
            "goal_targets": "/api/v1/goals/{goalNumber}/targets",
            "target": "/api/v1/targets/{targetCode}",
            "indicators": "/api/v1/indicators",
            "indicator": "/api/v1/indicators/{indicatorCode}",
            "observations": "/api/v1/indicators/{indicatorCode}/observations",
            "comparisons": "/api/v1/comparisons?countries=IDN,MYS&dimension=sdg&year=2023",
            "regions": "/api/v1/regions",
            "income_groups": "/api/v1/income-groups",
            "data_sources": "/api/v1/data-sources",
            "data_quality": "/api/v1/data-quality",
            "forecasts": "/api/v1/forecasts?indicator=3.1.1&country=IDN",
            "reports": "/api/v1/reports",
            "search": "/api/v1/search?q=Indonesia+poverty",
            "assistant": "POST /api/v1/assistant",
            "courses": "/api/v1/courses",
            "course": "/api/v1/courses/{slug}",
            "lesson": "/api/v1/lessons/{course}/{module}/{lesson}",
            "certificate_verification": "/api/v1/certificates/{uuid}/verify",
            "my_progress": "/api/v1/me/progress (authenticated)",
        },
    })


@api_endpoint
@require_http_methods(["GET"])
def countries_list(request):
    queryset = Country.objects.all()
    if request.GET.get("region"):
        queryset = queryset.filter(region=request.GET["region"])
    if request.GET.get("income"):
        queryset = queryset.filter(income_group=request.GET["income"])
    if request.GET.get("q"):
        query = request.GET["q"]
        queryset = queryset.filter(name__icontains=query)
    queryset = queryset.order_by("name")
    summary = analytics.home_summary()
    score_map = {row["country"]: row for row in summary["leaderboard"]}
    rows, meta = _paginate(
        request, queryset,
        lambda country: _country_payload(
            country,
            score=score_map.get(country.name, {}).get("score"),
            rank=score_map.get(country.name, {}).get("rank"),
        ),
        default_size=100,
    )
    return json_response({"meta": meta, "results": rows})


@api_endpoint
@require_http_methods(["GET"])
def country_detail(request, identifier):
    country = catalog.get_country(identifier)
    if not country:
        return api_error("Country not found", 404)
    profile = analytics.country_profile(country.name)
    payload = _country_payload(
        country,
        score=profile["snapshot"]["score"] if profile else None,
        rank=profile["snapshot"]["rank"] if profile else None,
    )
    if profile:
        payload["sdg_summary"] = {
            "label": profile["snapshot"]["label"],
            "year": profile["snapshot"]["year"],
            "goals_assessed": profile["goals_assessed"],
            "index_change_since_2015": profile["index_change_since_baseline"],
            "regional_mean": profile["region_mean"],
        }
    return json_response(payload)


@api_endpoint
@require_http_methods(["GET"])
def country_section(request, identifier, section):
    country = catalog.get_country(identifier)
    if not country:
        return api_error("Country not found", 404)
    if section == "overview":
        profile = countries.build_profile(country)
        return json_response({
            "country": _country_payload(country),
            "overview": {
                "coordinates": profile["overview"]["coordinates"],
                "links": profile["overview"]["links"],
                "latest_update": profile["overview"]["latest_update"],
            },
            "brief": profile["brief"],
        })
    if section == "sdg":
        profile = analytics.country_profile(country.name)
        if not profile:
            return api_error("No SDG profile for this country", 404)
        return json_response(profile)
    if section in countries.THEME_LABELS:
        profile = countries.build_profile(country)
        theme = profile["themes"][section]
        return json_response({
            "country": _country_payload(country),
            "theme": section,
            "label": theme["label"],
            "coverage": {"with_data": theme["with_data"], "total": theme["total"], "recent": theme["recent"]},
            "indicators": [
                {
                    "code": entry["indicator"].code,
                    "name": entry["indicator"].name,
                    "unit": entry["unit"],
                    "latest": entry["latest"],
                    "change": entry["change"],
                    "trend": entry["trend_label"],
                    "url": entry["url"],
                }
                for entry in theme["indicators"]
            ],
        })
    if section == "indicators":
        table = countries.indicator_table(
            country,
            theme=request.GET.get("theme") or None,
            search=request.GET.get("q") or "",
            sort=request.GET.get("sort") or "name",
            page=integer(request, "page", 1, 1),
            page_size=integer(request, "page_size", 100, 1, 500),
        )
        return json_response({
            "country": _country_payload(country),
            "theme": table["theme"],
            "meta": {"page": table["page"], "pages": table["pages"], "total": table["total"]},
            "results": [
                {
                    "code": row["indicator"].code,
                    "name": row["indicator"].name,
                    "value": row["value"],
                    "year": row["year"],
                    "unit": row["unit"],
                    "status": row["status"],
                    "source": row["source"],
                    "url": f"/indicator/{row['indicator'].code}/",
                }
                for row in table["rows"]
            ],
        })
    return api_error("Unknown country section", 404)


@api_endpoint
@require_http_methods(["GET"])
def goals_list(request):
    summary = analytics.home_summary()
    world_map = {row["number"]: row for row in summary["world_goals"]}
    rows = []
    for goal in catalog.all_goals():
        world = world_map.get(goal.number, {})
        rows.append({
            "number": goal.number,
            "title": goal.title,
            "description": goal.description,
            "color": goal.color,
            "targets": goal.targets.count(),
            "indicators": goal.indicators.count(),
            "world_score": world.get("score"),
            "world_change_since_2015": world.get("change_since_baseline"),
            "url": f"/goal/{goal.number}/",
            "api_url": f"/api/v1/goals/{goal.number}",
        })
    return json_response({"results": rows})


@api_endpoint
@require_http_methods(["GET"])
def goal_detail(request, number):
    goal = catalog.get_goal(number)
    if not goal:
        return api_error("Goal not found", 404)
    detail = goals.goal_detail(goal.number)
    return json_response({
        "goal": {
            "number": goal.number, "title": goal.title, "description": goal.description,
            "color": goal.color, "official_url": goal.official_url,
        },
        "world": {
            "score": detail["world_score"], "year": detail["latest_year"],
            "median_country_score": detail["median"], "countries_assessed": detail["assessed"],
            "regional_means": detail["region_means"],
        },
        "targets": [
            {"code": row["target"].code, "title": row["target"].title,
             "indicators": row["indicator_count"], "indicators_with_data": row["indicators_with_data"]}
            for row in detail["targets"]
        ],
        "indicators": [
            {"code": row["indicator"].code, "name": row["indicator"].name,
             "unit": row["indicator"].unit, **row["coverage"]}
            for row in detail["indicators"]
        ],
        "top_countries": detail["leaderboard"][:20],
        "related_goals": [
            {"goal": row["goal"].number, "title": row["goal"].title, "r": row["r"], "n": row["n"]}
            for row in detail["related_goals"]
        ],
    })


@api_endpoint
@require_http_methods(["GET"])
def goal_targets(request, number):
    goal = catalog.get_goal(number)
    if not goal:
        return api_error("Goal not found", 404)
    rows = []
    for target in goal.targets.prefetch_related("indicators"):
        rows.append({
            "code": target.code,
            "title": target.title,
            "description": target.description,
            "type": target.target_type,
            "indicators": [
                {"code": indicator.code, "name": indicator.name, "unit": indicator.unit}
                for indicator in target.indicators.all()
            ],
        })
    return json_response({"goal": goal.number, "results": rows})


@api_endpoint
@require_http_methods(["GET"])
def target_detail(request, target_code):
    detail = goals.target_detail(target_code)
    if not detail:
        return api_error("Target not found", 404)
    return json_response({
        "target": {
            "code": detail["target"].code,
            "title": detail["target"].title,
            "description": detail["target"].description,
            "goal": detail["goal"].number,
        },
        "indicators": [
            {"code": row["indicator"].code, "name": row["indicator"].name,
             "unit": row["indicator"].unit, "definition": row["indicator"].definition,
             **row["coverage"], "url": row["url"]}
            for row in detail["indicators"]
        ],
    })


@api_endpoint
@require_http_methods(["GET"])
def indicators_list(request):
    queryset = Indicator.objects.select_related("goal", "target", "source")
    if request.GET.get("theme"):
        queryset = queryset.filter(theme=request.GET["theme"])
    if request.GET.get("goal"):
        queryset = queryset.filter(goal__number=request.GET["goal"])
    if request.GET.get("framework"):
        queryset = queryset.filter(framework=request.GET["framework"])
    if request.GET.get("source"):
        queryset = queryset.filter(source__key=request.GET["source"])
    if request.GET.get("q"):
        query = request.GET["q"]
        queryset = queryset.filter(name__icontains=query)
    queryset = queryset.order_by("sort_order", "code")
    rows, meta = _paginate(request, queryset, _indicator_payload, default_size=100)
    return json_response({"meta": meta, "results": rows})


@api_endpoint
@require_http_methods(["GET"])
def indicator_detail(request, code):
    indicator = catalog.get_indicator(code)
    if not indicator:
        return api_error("Indicator not found", 404)
    summary = observations.indicator_summary(indicator)
    return json_response({
        **_indicator_payload(indicator),
        "coverage": summary,
        "regional": observations.regional_comparison(indicator),
        "sources": [
            {"key": row["source__key"], "organization": row["source__organization"],
             "observations": row["count"], "countries": row["countries"]}
            for row in observations.selected_queryset(indicator, include_all_sources=True)
            .values("source__key", "source__organization")
            .annotate(count=Count("id"), countries=Count("country", distinct=True))
        ],
        "corrections": [
            {"year": correction.year, "original": correction.original_value,
             "corrected": correction.corrected_value, "status": correction.status,
             "reason": correction.reason}
            for correction in indicator.corrections.filter(status="approved")[:20]
        ],
        "metadata_url": indicator.metadata_url,
    })


@api_endpoint
@require_http_methods(["GET"])
def indicator_observations(request, code):
    indicator = catalog.get_indicator(code)
    if not indicator:
        return api_error("Indicator not found", 404)
    queryset = Observation.objects.filter(indicator=indicator).select_related("country", "source")
    if request.GET.get("country"):
        country = catalog.get_country(request.GET["country"])
        queryset = queryset.filter(country=country) if country else queryset.none()
    if request.GET.get("source"):
        queryset = queryset.filter(source__key=request.GET["source"])
    if request.GET.get("status"):
        queryset = queryset.filter(status=request.GET["status"])
    if request.GET.get("year_from"):
        queryset = queryset.filter(year__gte=integer(request, "year_from", 1900))
    if request.GET.get("year_to"):
        queryset = queryset.filter(year__lte=integer(request, "year_to", 2100))
    queryset = queryset.order_by("country__name", "year")
    rows, meta = _paginate(request, queryset, _observation_payload, default_size=200)
    return json_response({
        "indicator": _indicator_payload(indicator),
        "meta": meta,
        "results": rows,
    })


@api_endpoint
@require_http_methods(["GET"])
def comparisons(request):
    raw = request.GET.get("countries") or ""
    values = [value.strip() for value in raw.split(",") if value.strip()]
    data = compare.build_comparison(
        values,
        dimension=request.GET.get("dimension") or "sdg",
        year=integer(request, "year", 2023, 2000, 2023),
        normalise=request.GET.get("normalise") or "raw",
    )
    return json_response({
        "dimension": data["dimension"],
        "dimension_label": data["dimension_label"],
        "year": data["year"],
        "normalise": data["normalise"],
        "normalisation_note": data["normalisation_note"],
        "countries": [{"iso3": country.iso3, "name": country.name} for country in data["countries"]],
        "rows": [
            {
                "key": row["key"], "label": row["label"], "unit": row["unit"],
                "direction": row["direction"],
                "values": [
                    {"iso3": value["country"].iso3, "name": value["country"].name,
                     "raw": value.get("raw"), "display": value.get("display"),
                     "year": value.get("year")}
                    for value in row["values"]
                ],
            }
            for row in data["rows"]
        ],
        "radar": data["radar"],
    })


@api_endpoint
@require_http_methods(["GET"])
def regions_list(request):
    data = groups.group_index()
    return json_response({
        "regions": [
            {
                "name": row["name"], "slug": row["slug"], "countries": row["count"],
                "mean_sdg_index": row["mean"],
                "best": ({
                    "country": row["best"]["country"].name,
                    "iso3": row["best"]["country"].iso3,
                    "score": row["best"]["score"],
                } if row.get("best") else None),
            }
            for row in data["regions"]
        ],
        "income_groups": [
            {"name": row["name"], "slug": row["slug"], "countries": row["count"],
             "mean_sdg_index": row["mean"]}
            for row in data["income_groups"]
        ],
    })


@api_endpoint
@require_http_methods(["GET"])
def data_sources(request):
    rows = []
    for source in catalog.all_sources():
        rows.append({
            "key": source.key,
            "organization": source.organization,
            "dataset": source.dataset_name,
            "description": source.description,
            "url": source.url,
            "api_url": source.api_url,
            "license": source.license,
            "attribution": source.attribution,
            "update_frequency": source.update_frequency,
            "retrieval_method": source.retrieval_method,
            "status": source.status,
            "enabled": source.enabled,
            "last_success_at": source.last_success_at.isoformat() if source.last_success_at else None,
            "last_attempt_at": source.last_attempt_at.isoformat() if source.last_attempt_at else None,
            "countries": len(source.supported_countries or []),
            "indicators": len(source.supported_indicators or []),
            "limitations": source.limitations,
        })
    return json_response({"results": rows})


@api_endpoint
@require_http_methods(["GET"])
def data_quality(request):
    return json_response({
        "coverage": observations.coverage_summary(),
        "statuses": observations.status_counts(),
        "sources": observations.source_counts(),
        "conflicts_note": "Multiple sources are retained for the same indicator when available and are never averaged.",
    })


@api_endpoint
@require_http_methods(["GET"])
def forecasts(request):
    indicator = catalog.get_indicator(request.GET["indicator"]) if request.GET.get("indicator") else None
    country = catalog.get_country(request.GET["country"]) if request.GET.get("country") else None
    if indicator and country:
        scenarios = progress.scenarios(indicator, country)
        assessment = None
        if indicator.target_value is not None:
            assessment = trends.target_assessment(
                observations.series(indicator, country=country),
                target_value=indicator.target_value,
                target_year=indicator.target_year or 2030,
                direction=indicator.direction,
            )
        return json_response({
            "indicator": _indicator_payload(indicator),
            "country": _country_payload(country),
            "scenarios": scenarios,
            "target_assessment": assessment,
            "note": "All values are projections, not observations and not official UN targets.",
        })
    queryset = Forecast.objects.select_related("country", "indicator")
    if indicator:
        queryset = queryset.filter(indicator=indicator)
    if country:
        queryset = queryset.filter(country=country)
    if request.GET.get("target_year"):
        queryset = queryset.filter(target_year=integer(request, "target_year", 2030))
    rows, meta = _paginate(request, queryset.order_by("indicator__code", "country__name", "scenario"), lambda forecast: {
        "country": forecast.country.iso3,
        "indicator": forecast.indicator.code,
        "target_year": forecast.target_year,
        "scenario": forecast.scenario,
        "model": forecast.model_name,
        "predicted_value": forecast.predicted_value,
        "lower_bound": forecast.lower_bound,
        "upper_bound": forecast.upper_bound,
        "r_squared": forecast.r_squared,
        "n_observations": forecast.n_observations,
        "method_notes": forecast.method_notes,
    }, default_size=200)
    return json_response({"meta": meta, "results": rows})


@api_endpoint
@require_http_methods(["GET"])
def reports_list(request):
    return json_response({
        "report_types": SavedReport.REPORT_TYPES,
        "saved_reports": [
            {
                "token": str(report.token),
                "title": report.title,
                "report_type": report.report_type,
                "created_at": report.created_at.isoformat(),
                "url": f"/reports/{report.token}/",
            }
            for report in SavedReport.objects.all()[:50]
        ],
        "note": "Reports are generated from verified platform data. Treat the original source publications as authoritative.",
    })


@api_endpoint
@require_http_methods(["GET"])
def search(request):
    query = (request.GET.get("q") or "").strip()
    if not query:
        return api_error("Pass ?q=", 400)
    return json_response(search_service.search(query))


@csrf_exempt
@api_endpoint
@require_http_methods(["POST"])
def assistant(request):
    import json

    try:
        payload = json.loads(request.body or "{}")
    except ValueError:
        return api_error("Body must be JSON", 400)
    question = (payload.get("question") or "").strip()
    if not question:
        return api_error("Pass a question", 400)
    if not rate_limit(request, "assistant_public", 10, 60):
        return api_error("Rate limit exceeded", 429)
    result = ai.ask(
        question,
        country=catalog.get_country(payload.get("country")) if payload.get("country") else None,
        goal=catalog.get_goal(payload.get("goal")) if payload.get("goal") else None,
        request=request,
    )
    return json_response({
        "question": question,
        "answer": result["answer"],
        "status": result["status"],
        "model": result["model"],
        "evidence": result["evidence"],
        "sources": result["sources"],
        "unverified_numbers": result["unverified_numbers"],
        "limitations": [
            "Answers are grounded only in retrieved platform evidence.",
            "Correlation does not establish causation.",
            "Projections are platform calculations, not observations or official UN targets.",
        ],
    })