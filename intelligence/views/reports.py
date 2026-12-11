from __future__ import annotations

import datetime as dt

from django.http import Http404, HttpResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_POST

from ..models import Indicator, SavedReport
from ..services import catalog, exports, reports
from .common import json_response, render as page, session_key

MAX_COLUMNS = 8


def report_builder(request):
    saved = SavedReport.objects.filter(session_key=session_key(request))[:12]
    countries = catalog.all_countries()
    goals = catalog.all_goals()
    indicators = catalog.all_indicators()
    return page(request, "intelligence/reports.html", {
        "active": "reports",
        "saved": saved,
        "report_types": SavedReport.REPORT_TYPES,
        "countries": countries,
        "goals": goals,
        "indicators": indicators,
        "regions": catalog.regions(),
        "preselected_type": request.GET.get("type") or "country",
        "preselected_country": request.GET.get("country") or "",
        "preselected_goal": request.GET.get("goal") or "",
        "preselected_indicator": request.GET.get("indicator") or "",
    })


@require_POST
def report_create(request):
    report_type = request.POST.get("report_type") or "country"
    config = {}
    if report_type == "country":
        config["country"] = request.POST.get("country", "")
    elif report_type == "goal":
        config["goal"] = request.POST.get("goal", "")
    elif report_type == "comparison":
        values = request.POST.getlist("countries") or [request.POST.get("countries", "")]
        config["countries"] = [value for value in values if value]
        config["dimension"] = request.POST.get("dimension", "sdg")
        config["year"] = request.POST.get("year", "2023")
        config["normalise"] = request.POST.get("normalise", "raw")
    elif report_type == "region":
        config["region"] = request.POST.get("region", "")
    elif report_type == "indicator":
        config["indicator"] = request.POST.get("indicator", "")
    elif report_type == "progress":
        config["country"] = request.POST.get("country", "")
    try:
        saved = reports.create_report(report_type, config, session_key(request))
    except ValueError as error:
        return page(request, "intelligence/report_error.html", {
            "active": "reports",
            "error": str(error),
        }, status=400)
    return redirect("report_detail", token=saved.token)


def report_detail(request, token):
    try:
        saved = SavedReport.objects.get(token=token)
    except SavedReport.DoesNotExist:
        raise Http404("Report not found")
    report = reports.build_report(saved)
    if report is None:
        raise Http404("Report could not be built")
    return page(request, "intelligence/report_detail.html", {
        "active": "reports",
        "saved": saved,
        "report": report,
    })


@require_POST
def report_delete(request, token):
    try:
        saved = SavedReport.objects.get(token=token, session_key=session_key(request))
    except SavedReport.DoesNotExist:
        raise Http404("Report not found")
    saved.delete()
    return redirect("report_builder")


def _export_rows(report):
    rows = []
    for section in report.get("sections", []):
        for stat in section.get("stats", []):
            rows.append([section.get("heading", ""), "statistic", stat.get("label", ""),
                         stat.get("value", ""), stat.get("note", "")])
        for paragraph in section.get("paragraphs", []):
            rows.append([section.get("heading", ""), "paragraph", paragraph, "", ""])
        table = section.get("table")
        if table:
            for row in table.get("rows", []):
                rows.append([section.get("heading", ""), "table", *row])
    width = min(MAX_COLUMNS, max((len(row) for row in rows), default=3))
    headers = ["Section", "Kind", *[f"Field {index}" for index in range(1, width - 1)]]
    padded = [row[:width] + [""] * max(0, width - len(row)) for row in rows]
    return headers, padded


@require_http_methods(["GET"])
def report_export(request, token, fmt):
    try:
        saved = SavedReport.objects.get(token=token)
    except SavedReport.DoesNotExist:
        raise Http404("Report not found")
    report = reports.build_report(saved)
    if report is None:
        raise Http404("Report could not be built")
    fmt = fmt.lower()
    stamp = dt.date.today().isoformat()
    stem = f"country-sdg-report-{stamp}"
    if fmt == "pdf":
        content = reports.report_pdf(saved)
        if not content:
            raise Http404("Report could not be built")
        response = HttpResponse(content, content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="{stem}.pdf"'
        return response
    headers, rows = _export_rows(report)
    if fmt == "csv":
        content = exports.csv_bytes(headers, rows)
        response = HttpResponse(content, content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="{stem}.csv"'
        return response
    if fmt in {"xlsx", "excel"}:
        content = exports.xlsx_bytes(headers, rows, saved.title[:31])
        response = HttpResponse(
            content,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = f'attachment; filename="{stem}.xlsx"'
        return response
    if fmt == "json":
        return json_response({
            "title": report.get("title"),
            "subtitle": report.get("subtitle"),
            "report_type": saved.report_type,
            "config": saved.config,
            "created_at": saved.created_at.isoformat(),
            "sections": report.get("sections", []),
        })
    return HttpResponse("Unsupported format", status=400)