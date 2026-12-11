from __future__ import annotations

from django.db.models import Q
from django.views.decorators.http import require_http_methods

from ..models import ResearchDocument, SavedReport
from ..services import ai, catalog, relationships
from .common import integer, page_meta, rate_limit, render as page, session_key


def research_index(request):
    documents = ResearchDocument.objects.filter(country__isnull=True)[:8]
    country_documents = ResearchDocument.objects.exclude(country__isnull=True)[:8]
    reports = SavedReport.objects.filter(session_key=session_key(request))[:6]
    return page(request, "intelligence/research.html", {
        "active": "research",
        "documents": documents,
        "country_documents": country_documents,
        "reports": reports,
        "presets": relationships.PRESETS,
    })


@require_http_methods(["GET", "POST"])
def assistant(request):
    question = (request.POST.get("question") or request.GET.get("q") or "").strip()
    country = catalog.get_country(request.POST.get("country") or request.GET.get("country"))
    goal = catalog.get_goal(request.POST.get("goal") or request.GET.get("goal"))
    result = None
    error = None
    if request.method == "POST":
        if not question:
            error = "Enter a question."
        elif not rate_limit(request, "assistant", 20, 60):
            error = "Too many questions in a short period. Please wait a minute and try again."
        else:
            result = ai.ask(question, country=country, goal=goal, request=request)
    return page(request, "intelligence/assistant.html", {
        "active": "research",
        "question": question,
        "selected_country": country,
        "selected_goal": goal,
        "result": result,
        "error": error,
        "countries": catalog.all_countries(),
        "goals": catalog.all_goals(),
        "presets": relationships.PRESETS,
    })


def relationships_view(request):
    x_goal = integer(request, "x_goal", 4, 1, 17)
    y_goal = integer(request, "y_goal", 8, 1, 17)
    if x_goal == y_goal:
        y_goal = 8 if x_goal != 8 else 4
    scatter = relationships.goal_scatter(x_goal, y_goal)
    indicator_x = request.GET.get("indicator_x") or ""
    indicator_y = request.GET.get("indicator_y") or ""
    indicator_scatter = None
    if indicator_x and indicator_y and indicator_x != indicator_y:
        indicator_scatter = relationships.indicator_scatter(indicator_x, indicator_y)
    return page(request, "intelligence/relationships.html", {
        "active": "research",
        "x_goal": catalog.get_goal(x_goal),
        "y_goal": catalog.get_goal(y_goal),
        "scatter": scatter,
        "matrix": relationships.correlation_matrix(),
        "presets": relationships.PRESETS,
        "indicator_candidates": relationships.indicator_candidates(),
        "indicator_x": indicator_x,
        "indicator_y": indicator_y,
        "indicator_scatter": indicator_scatter,
        "goal_numbers": range(1, 18),
    })


def documents(request):
    queryset = ResearchDocument.objects.select_related("country", "goal")
    query = (request.GET.get("q") or "").strip()
    organization = (request.GET.get("organization") or "").strip()
    document_type = (request.GET.get("type") or "").strip()
    country = request.GET.get("country") or ""
    if query:
        queryset = queryset.filter(
            Q(title__icontains=query) | Q(summary__icontains=query)
            | Q(organization__icontains=query)
        )
    if organization:
        queryset = queryset.filter(organization__icontains=organization)
    if document_type:
        queryset = queryset.filter(document_type=document_type)
    if country:
        country_obj = catalog.get_country(country)
        if country_obj:
            queryset = queryset.filter(country=country_obj)
    page_number = integer(request, "page", 1, 1)
    page_size = 30
    total = queryset.count()
    start = (page_number - 1) * page_size
    organizations = sorted(set(ResearchDocument.objects.values_list("organization", flat=True)))
    document_types = sorted(set(ResearchDocument.objects.exclude(document_type="")
                                 .values_list("document_type", flat=True)))
    return page(request, "intelligence/documents.html", {
        "active": "research",
        "rows": queryset[start:start + page_size],
        "meta": page_meta(request, total, page_number, page_size),
        "filters": {"q": query, "organization": organization, "type": document_type, "country": country},
        "organizations": organizations,
        "document_types": document_types,
        "total": total,
    })