from __future__ import annotations

import datetime as dt

from django.db.models import Max, Min, Q
from django.http import HttpResponse

from ..models import Country, DataSource, Indicator, Observation
from ..services import catalog, exports, observations
from .common import integer, page_meta, render as page

COLUMN_DEFINITIONS = [
    ("country", "Country", lambda row: row.country.name),
    ("iso3", "ISO3", lambda row: row.country.iso3),
    ("region", "Region", lambda row: row.country.region),
    ("income_group", "Income group", lambda row: row.country.income_group),
    ("indicator_code", "Indicator code", lambda row: row.indicator.code),
    ("indicator", "Indicator", lambda row: row.indicator.name),
    ("goal", "SDG goal", lambda row: row.indicator.goal.number if row.indicator.goal else None),
    ("target", "SDG target", lambda row: row.indicator.target.code if row.indicator.target else None),
    ("year", "Year", lambda row: row.year),
    ("value", "Value", lambda row: row.value),
    ("unit", "Unit", lambda row: row.unit or row.indicator.unit),
    ("status", "Observation status", lambda row: row.status),
    ("is_estimated", "Estimated / modelled", lambda row: row.is_estimated),
    ("source", "Source", lambda row: row.source.organization),
    ("source_key", "Source key", lambda row: row.source.key),
    ("disaggregation", "Disaggregation", lambda row: row.disaggregation),
    ("source_record_id", "Source record", lambda row: row.source_record_id),
    ("retrieved", "Retrieved", lambda row: row.retrieved_at),
]
COLUMN_MAP = {key: (label, getter) for key, label, getter in COLUMN_DEFINITIONS}
DEFAULT_COLUMNS = ["country", "indicator_code", "indicator", "year", "value", "unit", "status", "source"]


def _filters(request):
    column_values = request.GET.getlist("columns")
    if len(column_values) > 1:
        columns = ",".join(column_values)
    elif column_values:
        columns = column_values[0]
    else:
        columns = ",".join(DEFAULT_COLUMNS)
    return {
        "q": (request.GET.get("q") or "").strip(),
        "country": (request.GET.get("country") or "").strip(),
        "region": (request.GET.get("region") or "").strip(),
        "income": (request.GET.get("income") or "").strip(),
        "goal": (request.GET.get("goal") or "").strip(),
        "target": (request.GET.get("target") or "").strip(),
        "indicator": (request.GET.get("indicator") or "").strip(),
        "source": (request.GET.get("source") or "").strip(),
        "status": (request.GET.get("status") or "").strip(),
        "year_from": integer(request, "year_from", None),
        "year_to": integer(request, "year_to", None),
        "sort": request.GET.get("sort") or "year",
        "columns": columns,
    }


def _queryset(request):
    filters = _filters(request)
    queryset = Observation.objects.select_related("country", "indicator", "source")
    if filters["q"]:
        queryset = queryset.filter(
            Q(indicator__name__icontains=filters["q"])
            | Q(indicator__code__icontains=filters["q"])
            | Q(indicator__definition__icontains=filters["q"])
            | Q(country__name__icontains=filters["q"])
        )
    if filters["country"]:
        country = catalog.get_country(filters["country"])
        queryset = queryset.filter(country=country) if country else queryset.none()
    if filters["region"]:
        queryset = queryset.filter(country__region=filters["region"])
    if filters["income"]:
        queryset = queryset.filter(country__income_group=filters["income"])
    if filters["goal"]:
        queryset = queryset.filter(indicator__goal__number=filters["goal"])
    if filters["target"]:
        queryset = queryset.filter(indicator__target__code=filters["target"])
    if filters["indicator"]:
        queryset = queryset.filter(indicator__code=filters["indicator"])
    if filters["source"]:
        queryset = queryset.filter(source__key=filters["source"])
    if filters["status"]:
        queryset = queryset.filter(status=filters["status"])
    if filters["year_from"] is not None:
        queryset = queryset.filter(year__gte=filters["year_from"])
    if filters["year_to"] is not None:
        queryset = queryset.filter(year__lte=filters["year_to"])
    sort = filters["sort"]
    ordering = {
        "year": ("-year", "country__name", "indicator__code"),
        "value": ("-value",),
        "country": ("country__name", "-year", "indicator__code"),
        "indicator": ("indicator__name", "-year", "country__name"),
        "status": ("-year", "status", "country__name"),
    }.get(sort, ("-year", "country__name", "indicator__code"))
    return queryset.order_by(*ordering), filters


def _active_columns(filters):
    requested = [column.strip() for column in filters["columns"].split(",") if column.strip()]
    active = [column for column in requested if column in COLUMN_MAP]
    return active or DEFAULT_COLUMNS


def _table(queryset, active_columns, limit=None):
    headers = [COLUMN_MAP[column][0] for column in active_columns]
    rows = []
    iterable = queryset if limit is None else queryset[:limit]
    for observation in iterable:
        rows.append([COLUMN_MAP[column][1](observation) for column in active_columns])
    return headers, rows


def explorer(request):
    queryset, filters = _queryset(request)
    active_columns = _active_columns(filters)
    total = queryset.count()
    page_number = integer(request, "page", 1, 1)
    page_size = 100
    start = (page_number - 1) * page_size
    rows = queryset[start:start + page_size]
    headers, table_rows = _table(rows, active_columns)
    latest = Observation.objects.aggregate(latest=Max("year"), earliest=Min("year"))
    chart = None
    if filters["indicator"] and filters["country"]:
        indicator = catalog.get_indicator(filters["indicator"])
        country = catalog.get_country(filters["country"])
        if indicator and country:
            chart = {
                "series": [{
                    "label": country.name,
                    "color": "#0A97D9",
                    "points": observations.series(indicator, country=country),
                }],
                "yLabel": f"{indicator.name} ({indicator.unit})",
                "ariaLabel": f"{indicator.name} time series for {country.name}",
            }
    return page(request, "intelligence/explorer.html", {
        "active": "explorer",
        "filters": filters,
        "rows": table_rows,
        "headers": headers,
        "active_columns": active_columns,
        "column_definitions": COLUMN_DEFINITIONS,
        "total": total,
        "meta": page_meta(request, total, page_number, page_size),
        "goals": catalog.all_goals(),
        "countries": catalog.all_countries(),
        "sources": catalog.all_sources(),
        "statuses": Observation.STATUS,
        "regions": catalog.regions(),
        "income_groups": catalog.income_groups(),
        "indicators": catalog.all_indicators(),
        "year_bounds": latest,
        "chart_data": chart,
        "export_query": request.GET.urlencode(),
    })


def export(request):
    queryset, filters = _queryset(request)
    active_columns = _active_columns(filters)
    headers, rows = _table(queryset, active_columns, limit=200_000)
    fmt = (request.GET.get("format") or "csv").lower()
    stamp = dt.date.today().isoformat()
    filename = f"country-sdg-explorer-{stamp}"
    if fmt == "csv":
        content = exports.csv_bytes(headers, rows)
        response = HttpResponse(content, content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="{filename}.csv"'
        return response
    if fmt in {"xlsx", "excel"}:
        content = exports.xlsx_bytes(headers, rows, "Data explorer")
        response = HttpResponse(
            content,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = f'attachment; filename="{filename}.xlsx"'
        return response
    if fmt == "json":
        from .common import json_response

        return json_response({
            "meta": {
                "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
                "filters": filters,
                "columns": active_columns,
                "row_count": len(rows),
                "truncated": len(rows) >= 200_000,
                "notes": [
                    "Observation status is preserved; missing is not zero.",
                    "Values retain their published units.",
                ],
            },
            "rows": exports.json_rows(headers, rows),
        })
    if fmt == "pdf":
        sections = [{
            "heading": "Filtered observations",
            "paragraphs": [
                f"Filters: {filters}",
                "Export includes source and status columns. Missing values are absent, not zero.",
            ],
            "table": {"headers": headers, "rows": rows[:150]},
        }]
        content = exports.pdf_bytes("Country-SDG data explorer", f"Exported {stamp}", sections)
        response = HttpResponse(content, content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="{filename}.pdf"'
        return response
    return HttpResponse("Unsupported format", status=400)