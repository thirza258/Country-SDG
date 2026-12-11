import difflib

from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET
from django.views.decorators.cache import never_cache
from django.contrib.sitemaps.views import sitemap as django_sitemap
from django.urls import reverse

from . import analytics
from .constant import GOALS, SOURCES
from .services import ai_commentary, related_news
from .live_data import landing_sources
from .maps import world_map
from .sitemaps import ProfileSitemap


def _shell(active=""):
    """Context every page needs: the search control and the source credit."""
    options = analytics.entity_options()
    return {
        "active": active,
        "countries": options["countries"],
        "aggregates": options["aggregates"],
        "sources": SOURCES,
        "goals": GOALS,
    }


def home(request):
    summary = analytics.home_summary()
    map_features, map_countries = world_map(summary)
    chart_data = {
        "world": {
            "series": [
                {"label": "World", "color": "#0A97D9", "points": summary["world_series"]}
            ],
            "ariaLabel": "World SDG Index score, 2000 to 2022",
        }
    }
    return render(
        request,
        "home.html",
        {
            **_shell("home"), "summary": summary, "chart_data": chart_data,
            "map_features": map_features, "map_countries": map_countries,
            "live": landing_sources(),
        },
    )


@require_GET
def sources_api(request):
    response = JsonResponse(landing_sources(refresh=True))
    response["Cache-Control"] = "no-store"
    return response


@require_GET
@never_cache
def sitemap(request):
    from learning.sitemaps import LearningSitemap

    return django_sitemap(
        request,
        sitemaps={"profiles": ProfileSitemap, "learning": LearningSitemap},
    )


@require_GET
def robots(request):
    sitemap_url = request.build_absolute_uri(reverse("sitemap"))
    ai_agents = "\n".join(
        f"User-agent: {name}\nAllow: /\n"
        for name in (
            "GPTBot",
            "OAI-SearchBot",
            "ChatGPT-User",
            "ClaudeBot",
            "Claude-Web",
            "PerplexityBot",
            "Google-Extended",
            "Applebot-Extended",
            "CCBot",
            "Amazonbot",
            "Meta-ExternalAgent",
            "cohere-ai",
        )
    )
    response = HttpResponse(
        "User-agent: *\n"
        "Content-Signal: ai-train=yes, search=yes, ai-input=yes\n"
        "Allow: /\nDisallow: /admin/\nDisallow: /api/\n"
        "Disallow: /search/\nDisallow: /healthz\n"
        "Disallow: /learn/verify/\nDisallow: /learn/certificate/\n"
        "Disallow: /accounts/\n\n"
        f"{ai_agents}\n"
        f"Host: https://sdg.nevatal.id\n"
        f"Sitemap: {sitemap_url}\n"
        f"Sitemap: {request.build_absolute_uri(reverse('intelligence_sitemap'))}\n"
        "Agentmap: https://sdg.nevatal.id/.well-known/ai-catalog.json\n",
        content_type="text/plain; charset=utf-8",
    )
    response["Cache-Control"] = "no-cache, must-revalidate"
    return response


robots_txt = robots


@require_GET
def ads_txt(request):
    return HttpResponse(
        "google.com, pub-3592604467898331, DIRECT, f08c47fec0942fa0\n",
        content_type="text/plain; charset=utf-8",
    )



def country(request, country_name):
    profile = analytics.country_profile(country_name)
    if profile is None:
        raise Http404(f"No SDG data for {country_name!r}")

    # The canonical spelling lives in the data; redirect if the URL differs.
    if profile["name"] != country_name:
        return redirect("country", country_name=profile["name"], permanent=True)

    series = [
        {"label": profile["name"], "color": "#0A97D9", "points": profile["index_series"]},
    ]
    if profile["region_series"]:
        series.append(
            {
                "label": f"{profile['region_name']} average",
                "color": "#DDA63A",
                "points": profile["region_series"],
                "dashed": True,
            }
        )
    if not profile["is_aggregate"] or profile["name"] != "World":
        series.append(
            {
                "label": "World",
                "color": "#8C97A8",
                "points": profile["world_series"],
                "dashed": True,
            }
        )

    chart_data = {
        "trend": {"series": series, "yLabel": "SDG Index score"},
        "sparklines": {str(goal["number"]): goal["series"] for goal in profile["goals"]},
    }

    # Only include commentary/news if already cached so the initial page responds instantly without blocking
    import re
    from django.core.cache import cache

    safe_name = re.sub(r"[^a-zA-Z0-9_-]", "_", profile.get("name", ""))
    cached_commentary = cache.get(f"sdg_ai_{safe_name}")
    cached_news = cache.get(f"sdg_news_{safe_name}_6")

    country_db = None
    country_latest_update = None
    try:
        from django.db.models import Max

        from intelligence.models import Observation
        from intelligence.services import catalog as intelligence_catalog

        country_db = intelligence_catalog.get_country(profile["name"])
        if country_db is not None:
            country_latest_update = (
                Observation.objects.filter(country=country_db)
                .aggregate(latest=Max("retrieved_at"))["latest"]
            )
    except Exception:
        country_db = None

    return render(
        request,
        "country.html",
        {
            **_shell("country"),
            "profile": profile,
            "country_db": country_db,
            "country_latest_update": country_latest_update,
            "chart_data": chart_data,
            "commentary": cached_commentary,
            "news": cached_news,
        },
    )


def search(request):
    """Resolve whatever was typed into the search box to a country page."""
    query = (request.GET.get("q") or "").strip()
    if not query:
        return redirect("home")

    profile = analytics.country_profile(query)
    if profile is not None:
        return redirect("country", country_name=profile["name"])

    options = analytics.entity_options()
    names = options["countries"] + options["aggregates"]
    lowered = {name.casefold(): name for name in names}

    partial = [name for key, name in lowered.items() if query.casefold() in key]
    close = difflib.get_close_matches(query, names, n=6, cutoff=0.5)

    suggestions = list(dict.fromkeys(partial + close))[:8]
    if len(suggestions) == 1:
        return redirect("country", country_name=suggestions[0])

    return render(
        request,
        "no_match.html",
        {**_shell(), "query": query, "suggestions": suggestions},
        status=404,
    )


def info_score(request, country_name):
    """The original URL, kept working."""
    return redirect("country", country_name=country_name, permanent=True)


def goal(request, number):
    detail = analytics.goal_detail(number)
    if detail is None:
        raise Http404(f"There is no SDG {number}")

    chart_data = {
        "trend": {
            "series": [
                {
                    "label": f"World, Goal {number}",
                    "color": detail["goal"]["color"],
                    "points": detail["world_series"],
                }
            ]
        },
        "regions": [
            {"label": row["name"], "value": row["mean"], "color": detail["goal"]["color"]}
            for row in detail["region_means"]
        ],
    }

    extended = None
    try:
        from intelligence.services.goals import goal_detail as extended_goal_detail

        extended = extended_goal_detail(number)
    except Exception:
        # The expanded registry requires its migration/seed.  The published
        # goal page must keep working even if that app has not been migrated.
        extended = None

    related_lessons = []
    try:
        from learning.services.presentation import related_lessons_for_goal

        related_lessons = related_lessons_for_goal(number)
    except Exception:
        # The learning app may not be migrated yet; the goal page still renders.
        related_lessons = []

    return render(
        request,
        "goal.html",
        {
            **_shell("goals"),
            "detail": detail,
            "extended": extended,
            "chart_data": chart_data,
            "related_lessons": related_lessons,
        },
    )


def about(request):
    data = analytics.get_dataset()
    return render(
        request,
        "about.html",
        {
            **_shell("about"),
            "country_count": len(data.countries),
            "aggregate_count": len(data.aggregates),
            "first_year": data.first_year,
            "latest_year": data.latest_year,
            "report_year": analytics.REPORT_YEAR,
        },
    )


def not_found(request, exception=None):
    """404 handler.

    Django's default passes no context, so a template extending base.html
    would render with an empty search list and an empty footer.
    """
    return render(request, "404.html", _shell(), status=404)


def healthz(request):
    """Liveness probe: confirms the CSVs parsed and the site can answer."""
    data = analytics.get_dataset()
    payload = {
        "status": "ok",
        "countries": len(data.countries),
        "aggregates": len(data.aggregates),
        "years": [data.first_year, data.latest_year],
    }
    try:
        from intelligence.models import DataSource, Indicator, Observation

        payload["catalog"] = {
            "indicators": Indicator.objects.count(),
            "observations": Observation.objects.count(),
            "sources": DataSource.objects.count(),
        }
    except Exception:
        # The legacy site is still alive if the expanded catalogue has not
        # been migrated; the expanded pages will be unavailable until it is.
        payload["catalog"] = {"status": "unavailable"}
    return JsonResponse(payload)


def country_api(request, country_name):
    """The same profile as JSON, for anyone who wants the numbers directly."""
    profile = analytics.country_profile(country_name)
    if profile is None:
        return JsonResponse({"error": f"No SDG data for {country_name}"}, status=404)
    return JsonResponse(profile)


@require_GET
def country_commentary_api(request, country_name):
    """Async endpoint for AI commentary so the country page loads without blocking."""
    profile = analytics.country_profile(country_name)
    if profile is None:
        return JsonResponse({"error": f"No SDG data for {country_name}"}, status=404)
    commentary = ai_commentary(profile)
    return JsonResponse({"status": "ok", "commentary": commentary, "country": profile["name"]})


@require_GET
def country_news_api(request, country_name):
    """Async endpoint for related news headlines."""
    profile = analytics.country_profile(country_name)
    if profile is None:
        return JsonResponse({"error": f"No SDG data for {country_name}"}, status=404)
    news = related_news(profile["name"])
    return JsonResponse({"status": "ok", "news": news, "country": profile["name"]})




def privacy_policy(request):
    return render(request, "privacy.html", _shell("privacy"))


def terms_of_service(request):
    return render(request, "terms.html", _shell("terms"))
