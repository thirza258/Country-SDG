#!/usr/bin/env python3
"""Build the bundled reference and observation snapshots for the platform.

Run from the repository root, preferably with the project virtualenv:

    .venv/bin/python scripts/build_platform_data.py

The script talks to the official public APIs, validates every response, and
writes reproducible snapshots under ``data/reference`` and ``data/observations``.
It never writes to the application database.  The Django data migration reads
the snapshots, so the website works offline and deployments are deterministic.

Sources:
  * UN SDG API (goal/target/indicator framework and selected observations)
  * World Bank Open Data (country metadata and WDI observations)
  * mledoze/countries (country names, languages, currencies, flags, area)
  * UN M49 country-code mapping (via the datasets/country-codes project)
"""

from __future__ import annotations

import csv
import datetime as dt
import gzip
import json
import math
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

import requests

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from intelligence import reference  # noqa: E402
from information.constant import GOALS, REGIONS  # noqa: E402

DATA = BASE_DIR / "data"
REFERENCE_DIR = DATA / "reference"
OBS_DIR = DATA / "observations"
REFERENCE_DIR.mkdir(parents=True, exist_ok=True)
OBS_DIR.mkdir(parents=True, exist_ok=True)

NOW = dt.datetime.now(dt.timezone.utc)
TODAY = NOW.date().isoformat()
CURRENT_YEAR = NOW.year
SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "Country-SDG data builder (https://github.com/thirza258/Country-SDG)"})

UN_API = "https://unstats.un.org/sdgapi/v1"
WB_API = "https://api.worldbank.org/v2"
WB_COUNTRY_URL = "https://api.worldbank.org/v2/country"
MLEDOZE_URL = "https://raw.githubusercontent.com/mledoze/countries/master/countries.json"
COUNTRY_CODES_URL = "https://raw.githubusercontent.com/datasets/country-codes/master/data/country-codes.csv"


def log(message):
    print(f"[{dt.datetime.now():%H:%M:%S}] {message}", flush=True)


def fetch_json(url, *, params=None, timeout=90, attempts=4):
    last_error = None
    for attempt in range(1, attempts + 1):
        try:
            response = SESSION.get(url, params=params, timeout=timeout)
            response.raise_for_status()
            return response.json()
        except Exception as error:  # network, JSON, HTTP
            last_error = error
            wait = min(30, 2 ** attempt)
            log(f"  retry {attempt}/{attempts} after {error!r}; waiting {wait}s")
            time.sleep(wait)
    raise RuntimeError(f"Could not fetch {url}: {last_error}") from last_error


def fetch_csv(url, timeout=120):
    response = SESSION.get(url, timeout=timeout)
    response.raise_for_status()
    text = response.content.decode("utf-8-sig")
    return list(csv.DictReader(text.splitlines()))


def write_json(path: Path, payload: Any):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
    log(f"wrote {path.relative_to(BASE_DIR)} ({path.stat().st_size:,} bytes)")


# ---------------------------------------------------------------------------
# Framework
# ---------------------------------------------------------------------------

GOAL_THEMES = {
    1: "social", 2: "social", 3: "social", 4: "social", 5: "social",
    6: "environment", 7: "environment", 8: "economy", 9: "economy",
    10: "social", 11: "environment", 12: "environment", 13: "environment",
    14: "environment", 15: "environment", 16: "governance", 17: "governance",
}


def build_framework():
    log("fetching UN SDG goal/target/indicator framework")
    raw = fetch_json(f"{UN_API}/sdg/Goal/List", params={"includechildren": "true"})
    if not isinstance(raw, list) or len(raw) != 17:
        raise RuntimeError("Unexpected SDG goal list")

    framework_goals = []
    indicators = []
    un_meta = {goal["number"]: goal for goal in GOALS}
    for goal_row in raw:
        number = int(goal_row["code"])
        meta = un_meta[number]
        targets = []
        for target_row in goal_row.get("targets", []):
            target_code = target_row["code"]
            target_indicators = []
            for indicator_row in target_row.get("indicators", []):
                code = indicator_row["code"]
                selected = reference.UN_SDG_BY_CODE.get(code, {})
                series = indicator_row.get("series", []) or []
                series_codes = [item.get("code") for item in series if item.get("code")]
                name = (indicator_row.get("description") or "").strip()
                target_indicators.append({
                    "code": code,
                    "name": name,
                    "description": name,
                    "tier": str(indicator_row.get("tier") or ""),
                    "series": series[:12],
                    "selected": bool(selected),
                })
                indicators.append({
                    "code": code,
                    "name": name,
                    "definition": name,
                    "framework": "UN SDG",
                    "theme": selected.get("theme") or GOAL_THEMES.get(number, "sdg"),
                    "subtheme": f"Goal {number} — {meta['title']}",
                    "unit": selected.get("unit", ""),
                    "direction": selected.get("direction", "neutral"),
                    "frequency": "Periodic, as published by the custodian agency",
                    "custodian_agency": selected.get("custodian", ""),
                    "tier": str(indicator_row.get("tier") or ""),
                    "goal_number": number,
                    "target_code": target_code,
                    "source_key": "un_sdg",
                    "is_official_sdg": True,
                    "target_value": selected.get("target_value"),
                    "target_year": selected.get("target_year"),
                    "target_note": selected.get("target_note", ""),
                    "series_code": selected.get("series", ""),
                    "edition": "",
                    "sort_order": 1000 + number * 10000 + len(indicators),
                    "metadata": {
                        "un_goal": number,
                        "un_target": target_code,
                        "tier": str(indicator_row.get("tier") or ""),
                        "series": series_codes,
                        "selected_series": selected.get("series", ""),
                        "dimensions": selected.get("dimensions", {}),
                    },
                })
            targets.append({
                "code": target_code,
                "title": (target_row.get("title") or "").strip(),
                "description": (target_row.get("description") or "").strip(),
                "target_type": (
                    "means_of_implementation"
                    if re.search(r"[a-z]", target_code)
                    else "outcome"
                ),
                "indicators": target_indicators,
            })
        framework_goals.append({
            "number": number,
            "title": goal_row["title"],
            "description": goal_row.get("description", ""),
            "color": meta["color"],
            "image": meta["image"],
            "official_url": f"https://sdgs.un.org/goals/goal{number}",
            "targets": targets,
        })

    write_json(REFERENCE_DIR / "sdg_framework.json", {
        "generated_at": NOW.isoformat(),
        "source": {
            "organization": "United Nations Statistics Division",
            "dataset": "UN SDG Global Database — goal/target/indicator framework",
            "url": f"{UN_API}/sdg/Goal/List?includechildren=true",
            "retrieved_at": NOW.isoformat(),
            "note": "Tier classifications are as supplied by the API at retrieval time.",
        },
        "goals": framework_goals,
        "counts": {
            "goals": len(framework_goals),
            "targets": sum(len(g["targets"]) for g in framework_goals),
            "indicators": len(indicators),
        },
    })
    return indicators, framework_goals


# ---------------------------------------------------------------------------
# Country metadata
# ---------------------------------------------------------------------------

def load_report_countries():
    rows = []
    with (DATA / "sustainable_development_report_2023.csv").open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            rows.append({
                "iso3": (row.get("country_code") or "").strip(),
                "name": (row.get("country") or "").strip(),
                "sdsn_region_code": (row.get("region") or "").strip(),
            })
    return rows


def build_countries(wb_observations):
    log("fetching country reference metadata")
    wb_raw = fetch_json(WB_COUNTRY_URL, params={"format": "json", "per_page": 400})
    wb_rows = wb_raw[1] if isinstance(wb_raw, list) and len(wb_raw) > 1 else []
    wb_by_iso3 = {row.get("id"): row for row in wb_rows if row.get("id")}

    mledoze = fetch_json(MLEDOZE_URL, timeout=120)
    ml_by_iso3 = {row.get("cca3"): row for row in mledoze if row.get("cca3")}

    code_rows = fetch_csv(COUNTRY_CODES_URL)
    codes_by_iso3 = {
        (row.get("ISO3166-1-Alpha-3") or "").upper(): row
        for row in code_rows
        if row.get("ISO3166-1-Alpha-3")
    }

    report_rows = load_report_countries()
    countries = []
    for row in report_rows:
        iso3 = row["iso3"].upper()
        if not iso3:
            continue
        wb = wb_by_iso3.get(iso3, {})
        ml = ml_by_iso3.get(iso3, {})
        un = codes_by_iso3.get(iso3, {})
        sdsn_region = REGIONS.get(row["sdsn_region_code"], {})
        name = row["name"] or (ml.get("name", {}) or {}).get("common") or wb.get("name") or iso3
        official_name = ((ml.get("name") or {}).get("official") or un.get("UNTERM English Short")
                         or name)
        languages = ", ".join(sorted((ml.get("languages") or {}).values()))
        currencies = []
        for code, meta in (ml.get("currencies") or {}).items():
            if isinstance(meta, dict):
                currencies.append(f"{code} — {meta.get('name', '')}".strip())
            else:
                currencies.append(str(code))
        currency = "; ".join(currencies)
        if not currency and un.get("ISO4217-currency_name"):
            currency = f"{un.get('ISO4217-currency_alphabetic_code', '')} — {un.get('ISO4217-currency_name')}".strip()
        latlng = ml.get("latlng") or []
        region = ((wb.get("region") or {}).get("value") if wb else "") or ""
        region = {
            "Middle East, North Africa, Afghanistan & Pakistan": "Middle East & North Africa",
        }.get(region.strip(), region.strip())
        if not region:
            region = {
                "OECD": "Europe & Central Asia",
                "E. Europe & C. Asia": "Europe & Central Asia",
                "LAC": "Latin America & Caribbean",
                "MENA": "Middle East & North Africa",
                "East & South Asia": "East Asia & Pacific",
                "Oceania": "East Asia & Pacific",
                "Sub-Saharan Africa": "Sub-Saharan Africa",
            }.get(row["sdsn_region_code"], "")

        latest = {}
        for code in ("SP.POP.TOTL", "SP.POP.GROW", "EN.POP.DNST",
                     "SP.URB.TOTL.IN.ZS", "SP.RUR.TOTL.ZS"):
            series = wb_observations.get(code, {}).get(iso3, {})
            if series:
                year = max(series)
                latest[code] = (year, series[year])

        def latest_value(code):
            return latest.get(code, (None, None))[1]

        countries.append({
            "iso3": iso3,
            "iso2": (wb.get("iso2Code") or (ml.get("cca2") or un.get("ISO3166-1-Alpha-2") or "")).upper(),
            "numeric_code": str(un.get("M49") or un.get("ISO3166-1-numeric") or ""),
            "name": name,
            "official_name": official_name,
            "region": region,
            "subregion": (ml.get("subregion") or ""),
            "sdsn_region_code": row["sdsn_region_code"],
            "sdsn_region_name": sdsn_region.get("name", ""),
            "income_group": ((wb.get("incomeLevel") or {}).get("value") if wb else "") or "",
            "income_group_year": CURRENT_YEAR,
            "capital": ((ml.get("capital") or [""])[0] or (wb.get("capitalCity") or "")),
            "latitude": float(wb["latitude"]) if wb.get("latitude") not in (None, "") else (latlng[0] if latlng else None),
            "longitude": float(wb["longitude"]) if wb.get("longitude") not in (None, "") else (latlng[1] if len(latlng) > 1 else None),
            "area_km2": float(ml["area"]) if ml.get("area") is not None else None,
            "population": int(latest_value("SP.POP.TOTL")) if latest_value("SP.POP.TOTL") is not None else None,
            "population_year": latest.get("SP.POP.TOTL", (None, None))[0],
            "population_density": latest_value("EN.POP.DNST"),
            "urban_population_pct": latest_value("SP.URB.TOTL.IN.ZS"),
            "rural_population_pct": latest_value("SP.RUR.TOTL.ZS"),
            "population_growth": latest_value("SP.POP.GROW"),
            "languages": languages,
            "currency": currency,
            "government_type": "",
            "flag_emoji": ml.get("flag") or "",
            "is_un_member": bool(ml.get("unMember", True)),
            "landlocked": ml.get("landlocked"),
            "metadata": {
                "source": "World Bank country metadata; mledoze/countries; UN M49",
                "world_bank_income_level_id": (wb.get("incomeLevel") or {}).get("id", ""),
                "world_bank_region_id": (wb.get("region") or {}).get("id", ""),
                "m49": str(un.get("M49") or ""),
                "government_type_note": "No single comparable international source is bundled for government type. The field is left blank rather than populated from an unverified source.",
            },
        })

    write_json(REFERENCE_DIR / "countries.json", {
        "generated_at": NOW.isoformat(),
        "sources": [
            "https://api.worldbank.org/v2/country",
            "https://github.com/mledoze/countries",
            "https://github.com/datasets/country-codes (UN M49 mapping)",
        ],
        "count": len(countries),
        "countries": countries,
    })
    return countries


# ---------------------------------------------------------------------------
# World Bank observations
# ---------------------------------------------------------------------------

def _wb_indicator_metadata(code):
    payload = fetch_json(f"{WB_API}/indicator/{code}", params={"format": "json"}, attempts=3)
    if isinstance(payload, list) and len(payload) > 1 and payload[1]:
        return payload[1][0]
    return {}


def fetch_world_bank(countries):
    iso3 = {row["iso3"] for row in countries}
    theme_order = {
        "economy": 0, "demographics": 1, "social": 2,
        "environment": 3, "governance": 4, "digital": 5,
    }
    indicator_definitions = []
    observations = []
    series_cache: dict[str, dict[str, dict[int, float]]] = {}
    diagnostics = []
    total = len(reference.WORLD_BANK_INDICATORS)
    for position, config in enumerate(reference.WORLD_BANK_INDICATORS, start=1):
        code = config["code"]
        log(f"WDI {position}/{total}: {code}")
        try:
            meta = _wb_indicator_metadata(code)
        except Exception as error:
            log(f"  metadata unavailable for {code}: {error}")
            meta = {}
        definition = (meta.get("sourceNote") or config["definition"] or "").strip()
        organization = (meta.get("sourceOrganization") or "").strip()
        try:
            payload = fetch_json(
                f"{WB_API}/country/all/indicator/{code}",
                params={"format": "json", "per_page": 20000, "date": "1990:2025"},
                timeout=120,
            )
            pages = payload[0].get("pages", 1) if isinstance(payload, list) and payload else 1
            rows = list(payload[1] or []) if isinstance(payload, list) and len(payload) > 1 else []
            for page in range(2, pages + 1):
                extra = fetch_json(
                    f"{WB_API}/country/all/indicator/{code}",
                    params={"format": "json", "per_page": 20000, "page": page,
                            "date": "1990:2025"},
                    timeout=120,
                )
                rows.extend(extra[1] or [])
        except Exception as error:
            log(f"  FAILED {code}: {error}")
            diagnostics.append({"code": code, "error": str(error)})
            continue

        by_country: dict[str, dict[int, float]] = series_cache.setdefault(code, {})
        for row in rows:
            country_iso3 = row.get("countryiso3code") or ""
            if country_iso3 not in iso3:
                continue
            if row.get("value") is None:
                continue
            try:
                year = int(row.get("date"))
                value = float(row["value"])
            except (TypeError, ValueError):
                continue
            if not math.isfinite(value):
                continue
            by_country.setdefault(country_iso3, {})[year] = value

        kept = 0
        for country_iso3, years in by_country.items():
            selected = set(reference.STORE_YEARS)
            selected.add(max(years))
            for year in sorted(set(years) & selected):
                observations.append({
                    "country_iso3": country_iso3,
                    "indicator_code": code,
                    "source_key": "world_bank",
                    "year": year,
                    "value": years[year],
                    "unit": config["unit"],
                    "status": config["observation_status"],
                    "is_estimated": int(config["observation_status"] in {"estimated", "modelled"}),
                    "disaggregation": "total",
                    "source_record_id": f"{code}:{country_iso3}:{year}",
                    "quality_notes": (
                        f"World Bank WDI value. Editorial observation status: "
                        f"{config['observation_status']}."
                    ),
                    "metadata": {"world_bank_indicator": code},
                })
                kept += 1
        diagnostics.append({
            "code": code,
            "countries": len(by_country),
            "observations": kept,
            "pages": pages,
        })

        indicator_definitions.append({
            **{key: value for key, value in config.items() if key != "observation_status"},
            "definition": definition or config["definition"] or config["name"],
            "custodian_agency": organization or "World Bank",
            "source_key": "world_bank",
            "target_code": "",
            "goal_number": None,
            "is_official_sdg": False,
            "series_code": code,
            "edition": "",
            "sort_order": 100000 + theme_order.get(config["theme"], 9) * 10000 + position,
            "metadata": {
                "world_bank_indicator": code,
                "world_bank_indicator_name": meta.get("name", config["name"]),
                "topics": [topic.get("value") for topic in (meta.get("topics") or [])],
                "unit_note": "Unit recorded editorially where the World Bank API does not return one.",
                "observation_status": config["observation_status"],
            },
        })

    write_observations("world_bank.csv", observations)
    write_json(REFERENCE_DIR / "world_bank_build.json", {
        "generated_at": NOW.isoformat(),
        "source": "World Bank Open Data REST API",
        "diagnostics": diagnostics,
    })
    return indicator_definitions, observations


# ---------------------------------------------------------------------------
# UN SDG observations
# ---------------------------------------------------------------------------

def _parse_un_value(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        value = float(value)
        return value if math.isfinite(value) else None
    text = str(value).strip().replace(",", "")
    match = re.search(r"[-+]?\d+(?:\.\d+)?", text)
    if not match:
        return None
    try:
        number = float(match.group(0))
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def _un_status(record):
    attributes = record.get("attributes") or {}
    nature = attributes.get("Nature") or ""
    status = attributes.get("Observation Status") or ""
    if nature == "M":
        return "modelled"
    if nature == "E":
        return "estimated"
    if nature == "G":
        return "estimated"
    if status == "E":
        return "estimated"
    return "observed"


RECORD_PRIORITY = {
    "Reporting Type": {"N": 0, "G": 1, "R": 2},
    "Nature": {"C": 0, "CA": 1, "E": 2, "G": 3, "M": 4, "N": 5},
    "Observation Status": {"A": 0, "E": 1, "U": 2},
}


def _record_priority(record):
    score = 0
    attributes = record.get("attributes") or {}
    for field, values in RECORD_PRIORITY.items():
        if field in attributes:
            score += values.get(attributes[field], 9) * 10
    return score


def fetch_un_sdg(countries):
    from intelligence import sdg_api

    numeric_to_iso3 = {
        str(row["numeric_code"]): row["iso3"]
        for row in countries
        if row.get("numeric_code")
    }
    observations = []
    diagnostics = []
    total = len(reference.UN_SDG_SELECTED)
    for position, config in enumerate(reference.UN_SDG_SELECTED, start=1):
        code = config["code"]
        log(f"UN SDG {position}/{total}: {code} ({config['series']})")
        try:
            records = sdg_api.fetch_indicator_records(code, config.get("dimensions"), years=reference.UN_FETCH_YEARS)
        except Exception as error:
            log(f"  FAILED {code}: {error}")
            diagnostics.append({"code": code, "error": str(error)})
            continue
        canonical = sdg_api.canonical_records(records, config["series"], config.get("dimensions"))
        chosen: dict[tuple[str, int], dict] = {}
        for record in canonical:
            iso3 = numeric_to_iso3.get(str(record.get("geoAreaCode") or ""))
            if not iso3:
                continue
            try:
                year = int(float(record.get("timePeriodStart")))
            except (TypeError, ValueError):
                continue
            if year < 1990 or year > 2025:
                continue
            value = sdg_api.parse_value(record.get("value"))
            if value is None:
                continue
            key = (iso3, year)
            previous = chosen.get(key)
            if previous is None or sdg_api.record_priority(record) < sdg_api.record_priority(previous):
                chosen[key] = record

        by_country: dict[str, dict[int, dict]] = {}
        for (iso3, year), record in chosen.items():
            by_country.setdefault(iso3, {})[year] = record

        kept = 0
        for iso3, years in by_country.items():
            selected = set(reference.UN_STORE_YEARS)
            selected.add(max(years))
            for year in sorted(set(years) & selected):
                record = years[year]
                attributes = record.get("attributes") or {}
                record_dimensions = record.get("dimensions") or {}
                status = sdg_api.observation_status(record)
                unit_code = attributes.get("Units") or ""
                unit = reference.UN_UNIT_LABELS.get(unit_code, config.get("unit", ""))
                footnotes = " ".join(str(note) for note in (record.get("footnotes") or []) if note)
                observations.append({
                    "country_iso3": iso3,
                    "indicator_code": code,
                    "source_key": "un_sdg",
                    "year": year,
                    "value": sdg_api.parse_value(record.get("value")),
                    "unit": unit,
                    "status": status,
                    "is_estimated": int(status in {"estimated", "modelled"}),
                    "disaggregation": "total",
                    "source_record_id": f"{config['series']}:{record.get('geoAreaCode')}:{year}",
                    "quality_notes": (
                        f"UN SDG series {config['series']}; nature {attributes.get('Nature', 'n/a')}; "
                        f"observation status {attributes.get('Observation Status', 'n/a')}; "
                        f"reporting type {record_dimensions.get('Reporting Type', 'n/a')}. "
                        f"{footnotes[:500]}"
                    ).strip(),
                    "metadata": {
                        "series": config["series"],
                        "series_description": record.get("seriesDescription", ""),
                        "dimensions": record_dimensions,
                        "nature": attributes.get("Nature", ""),
                        "observation_status": attributes.get("Observation Status", ""),
                        "unit_code": unit_code,
                        "source_in_record": record.get("source", ""),
                    },
                })
                kept += 1
        diagnostics.append({
            "code": code,
            "series": config["series"],
            "records": len(records),
            "canonical": len(canonical),
            "countries": len(by_country),
            "observations": kept,
        })

    write_observations("un_sdg.csv", observations)
    write_json(REFERENCE_DIR / "un_sdg_build.json", {
        "generated_at": NOW.isoformat(),
        "source": "UN SDG API",
        "diagnostics": diagnostics,
    })
    return observations


# ---------------------------------------------------------------------------
# SDSN index series
# ---------------------------------------------------------------------------

def build_sdsn():
    log("building the SDSN index snapshots")
    from information import analytics  # imported here so Django setup is not required

    dataset = analytics.get_dataset()
    indicators = []
    observations = []
    indicator_defs = [
        ("SDSN.INDEX", "SDG Index score", None, "Published overall SDG Index score for the 2000–2022 series."),
        ("SDSN.INDEX.2023", "SDG Index score (2023 report)", None, "Published overall SDG Index score in the 2023 edition. It is a separate edition from the 2000–2022 series and the two are never spliced into one series."),
    ]
    for number in range(1, 18):
        goal = next(item for item in GOALS if item["number"] == number)
        indicator_defs.append((
            f"SDSN.GOAL.{number:02d}",
            f"SDG {number} score — {goal['title']}",
            number,
            f"Published goal score for Goal {number}, 2000–2022 series.",
        ))
        indicator_defs.append((
            f"SDSN.GOAL.2023.{number:02d}",
            f"SDG {number} score (2023 report) — {goal['title']}",
            number,
            f"Published goal score for Goal {number} in the 2023 report edition.",
        ))
    for code, name, goal_number, definition in indicator_defs:
        edition = "2023 report" if ".2023" in code else "2000–2022 series"
        indicators.append({
            "code": code,
            "name": name,
            "definition": definition,
            "framework": "SDSN SDG Index",
            "theme": "sdg",
            "subtheme": "Sustainable Development Report",
            "unit": "score (0–100)",
            "direction": "higher",
            "frequency": "Annual (historical series); annual report edition",
            "custodian_agency": "Sustainable Development Solutions Network (SDSN)",
            "tier": "",
            "goal_number": goal_number,
            "target_code": "",
            "source_key": "sdsn",
            "is_official_sdg": False,
            "target_value": 100,
            "target_year": 2030,
            "target_note": (
                "Platform benchmark: 100 on the SDSN index scale means all measured targets "
                "behind that score have been reached. This is not an official UN target value."
            ),
            "series_code": code,
            "edition": edition,
            "sort_order": 0 if code == "SDSN.INDEX" else (1 if code == "SDSN.INDEX.2023" else 100 + (goal_number or 0)),
            "metadata": {
                "published_by": "Sustainable Development Solutions Network",
                "not_united_nations": True,
                "edition": edition,
            },
        })

    # Build a name→ISO3 map from the report rows.  The historical index file
    # uses several non-ISO codes for aggregates, which are excluded below.
    iso_by_name = {row["country"]: row["country_code"] for _, row in dataset.report.iterrows()}
    for name, frame in dataset.by_entity.items():
        if dataset.is_aggregate(name):
            continue
        iso3 = iso_by_name.get(name)
        if not iso3:
            continue
        for row in frame.itertuples():
            for code, column in [("SDSN.INDEX", "sdg_index_score")] + [
                (f"SDSN.GOAL.{n:02d}", f"goal_{n}_score") for n in range(1, 18)
            ]:
                value = getattr(row, column)
                if value is None or (isinstance(value, float) and math.isnan(value)):
                    continue
                observations.append({
                    "country_iso3": iso3,
                    "indicator_code": code,
                    "source_key": "sdsn",
                    "year": int(row.year),
                    "value": float(value),
                    "unit": "score (0–100)",
                    "status": "published",
                    "is_estimated": 0,
                    "disaggregation": "total",
                    "source_record_id": f"{code}:{name}:{int(row.year)}",
                    "quality_notes": "Published SDSN index score; not an official UN observation.",
                    "metadata": {"edition": "2000–2022 series"},
                })
        # 2023 report snapshot
        if name in dataset.report.index:
            report_row = dataset.report.loc[name]
            for code, column in [("SDSN.INDEX.2023", "overall_score")] + [
                (f"SDSN.GOAL.2023.{n:02d}", f"goal_{n}_score") for n in range(1, 18)
            ]:
                value = report_row[column]
                if value is None or (isinstance(value, float) and math.isnan(value)):
                    continue
                observations.append({
                    "country_iso3": iso3,
                    "indicator_code": code,
                    "source_key": "sdsn",
                    "year": 2023,
                    "value": float(value),
                    "unit": "score (0–100)",
                    "status": "published",
                    "is_estimated": 0,
                    "disaggregation": "total",
                    "source_record_id": f"{code}:{name}:2023",
                    "quality_notes": "Published SDSN 2023 report score; separate edition.",
                    "metadata": {"edition": "2023 report"},
                })

    # The loop above used dataset.report.loc lookup in add(), which is unused;
    # remove any rows without an ISO3 (aggregates or unmatched names).
    observations = [row for row in observations if row.get("country_iso3")]
    write_observations("sdsn.csv", observations)
    return indicators, observations


# ---------------------------------------------------------------------------
# Sources / documents / writing
# ---------------------------------------------------------------------------

OBS_FIELDS = [
    "country_iso3", "indicator_code", "source_key", "year", "value", "unit",
    "status", "is_estimated", "disaggregation", "source_record_id",
    "quality_notes", "metadata",
]


def write_observations(filename, observations):
    path = OBS_DIR / f"{filename}.gz"
    with gzip.open(path, "wt", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=OBS_FIELDS)
        writer.writeheader()
        for row in observations:
            writer.writerow({
                **row,
                "metadata": json.dumps(row.get("metadata") or {}, ensure_ascii=False, separators=(",", ":")),
            })
    log(f"wrote {path.relative_to(BASE_DIR)} ({path.stat().st_size:,} bytes compressed, {len(observations):,} rows)")


def write_sources_and_documents():
    write_json(REFERENCE_DIR / "sources.json", {
        "generated_at": NOW.isoformat(),
        "sources": reference.SOURCES,
    })
    write_json(REFERENCE_DIR / "documents.json", {
        "generated_at": NOW.isoformat(),
        "documents": reference.RESEARCH_DOCUMENTS,
    })


def main():
    write_sources_and_documents()
    un_indicators, framework_goals = build_framework()

    log("fetching World Bank observations (this is the long step)")
    wb_indicators, wb_observations = fetch_world_bank([
        # Population metadata is needed for country rows; fetch it first so the
        # country snapshot can carry population and density.
        {"iso3": row["iso3"]} for row in load_report_countries()
    ])
    # The call above builds observations keyed by ISO3; countries are written
    # after the WDI fetch so the population fields are available.
    countries = build_countries({
        code: {
            row["country_iso3"]: {row["year"]: row["value"]}
            for row in wb_observations if row["indicator_code"] == code
        }
        for code in ("SP.POP.TOTL", "SP.POP.GROW", "EN.POP.DNST",
                     "SP.URB.TOTL.IN.ZS", "SP.RUR.TOTL.ZS")
    })
    un_observations = fetch_un_sdg(countries)
    sdsn_indicators, _ = build_sdsn()

    all_indicators = []
    seen = set()
    for row in sdsn_indicators + un_indicators + wb_indicators:
        if row["code"] in seen:
            continue
        seen.add(row["code"])
        all_indicators.append(row)
    write_json(REFERENCE_DIR / "indicators.json", {
        "generated_at": NOW.isoformat(),
        "count": len(all_indicators),
        "indicators": all_indicators,
    })
    write_json(REFERENCE_DIR / "build_manifest.json", {
        "generated_at": NOW.isoformat(),
        "counts": {
            "countries": len(countries),
            "framework_goals": len(framework_goals),
            "framework_targets": sum(len(g["targets"]) for g in framework_goals),
            "framework_indicators": len(un_indicators),
            "indicators_total": len(all_indicators),
            "world_bank_observations": len(wb_observations),
            "un_sdg_observations": len(un_observations),
        },
        "notes": [
            "Missing values are omitted, never converted to zero.",
            "World Bank and UN SDG observations retain their estimation status.",
            "SDSN 2023 and 2000–2022 series are separate indicators.",
        ],
    })
    log("done")


if __name__ == "__main__":
    main()