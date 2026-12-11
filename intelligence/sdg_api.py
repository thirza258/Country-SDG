"""Pure helpers for the UN SDG API.

Kept free of Django imports so the build script and the ingestion adapter use
exactly the same validation and canonical-disaggregation logic.
"""

from __future__ import annotations

import json
import math
import re
import time

import requests

API = "https://unstats.un.org/sdgapi/v1"
USER_AGENT = "Country-SDG data builder (https://github.com/thirza258/Country-SDG)"
DEFAULT_YEARS = [
    1990, 1995, 2000, 2005, 2010, 2012, 2013, 2014, 2015, 2016,
    2017, 2018, 2019, 2020, 2021, 2022, 2023, 2024, 2025,
]
RECORD_PRIORITY = {
    "Reporting Type": {"N": 0, "G": 1, "R": 2},
    "Nature": {"C": 0, "CA": 1, "E": 2, "G": 3, "M": 4, "N": 5},
    "Observation Status": {"A": 0, "E": 1, "U": 2},
}


def parse_value(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(float(value)) else None
    text = str(value).strip().replace(",", "")
    match = re.search(r"[-+]?\d+(?:\.\d+)?", text)
    if not match:
        return None
    try:
        number = float(match.group(0))
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def record_priority(record):
    score = 0
    attributes = record.get("attributes") or {}
    for field, values in RECORD_PRIORITY.items():
        if field in attributes:
            score += values.get(attributes[field], 9) * 10
    return score


def observation_status(record):
    attributes = record.get("attributes") or {}
    nature = attributes.get("Nature") or ""
    status = attributes.get("Observation Status") or ""
    if nature == "M":
        return "modelled"
    if nature in {"E", "G"}:
        return "estimated"
    if status == "E":
        return "estimated"
    return "observed"


def get_json(url, *, params=None, timeout=90, attempts=4):
    last_error = None
    for attempt in range(1, attempts + 1):
        try:
            response = requests.get(
                url, params=params, timeout=timeout,
                headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
            )
            response.raise_for_status()
            return json.loads(response.content.decode("utf-8-sig"))
        except Exception as error:  # network / HTTP / JSON
            last_error = error
            if attempt == attempts:
                break
            time.sleep(min(20, 2 ** attempt))
    raise RuntimeError(f"GET {url} failed: {last_error}") from last_error


def fetch_indicator_records(indicator_code, dimensions=None, *, page_size=10000,
                           max_pages=40, years=None):
    """Fetch every page for one official indicator.

    ``timePeriodStart``/``timePeriodEnd`` on the UN endpoint behave as exact
    year filters rather than ranges.  A repeated ``timePeriod`` parameter is
    the supported way to request selected years, and keeps the response sizes
    bounded without inventing a headline disaggregation.
    """
    params = [("indicator", indicator_code), ("pageSize", page_size)]
    for year in (years or DEFAULT_YEARS):
        params.append(("timePeriod", int(year)))
    if dimensions:
        params.append(("dimensions", json.dumps([
            {"name": name, "values": [value]}
            for name, value in dimensions.items()
        ])))
    records = []
    page = 1
    pages = 1
    while page <= pages and page <= max_pages:
        payload = get_json(f"{API}/sdg/Indicator/Data", params=[*params, ("page", page)])
        if not isinstance(payload, dict):
            raise RuntimeError(f"Unexpected UN SDG response for {indicator_code}")
        pages = int(payload.get("totalPages", 1))
        records.extend(payload.get("data") or [])
        page += 1
    return records


def canonical_records(records, series_code, dimensions=None):
    """Choose one headline disaggregation without averaging breakdowns.

    If the configured dimension values exist, they win.  Otherwise the most
    widely reported complete dimension combination is selected, and its
    observations are returned unchanged.
    """
    filtered = [row for row in records if row.get("series") == series_code]
    if not filtered:
        filtered = list(records)
    if not filtered:
        return []
    if dimensions:
        exact = [
            row for row in filtered
            if all((row.get("dimensions") or {}).get(name) == value
                   for name, value in dimensions.items())
        ]
        if exact:
            filtered = exact
    groups = {}
    for row in filtered:
        key = tuple(sorted((row.get("dimensions") or {}).items()))
        group = groups.setdefault(key, {"countries": set(), "years": set(), "rows": []})
        group["countries"].add(str(row.get("geoAreaCode") or ""))
        try:
            group["years"].add(int(float(row.get("timePeriodStart"))))
        except (TypeError, ValueError):
            pass
        group["rows"].append(row)
    if not groups:
        return []
    # Maximise country coverage first, then year coverage, then prefer the
    # least-disaggregated combination (fewer dimensions).
    best = max(
        groups.items(),
        key=lambda item: (len(item[1]["countries"]), len(item[1]["years"]), -len(item[0])),
    )[1]
    return best["rows"]