"""Load the bundled official snapshots into the normalised database.

The loader is idempotent: reference rows are upserted and observations rely on
the natural key (country, indicator, source, year, disaggregation).  It is used
by the initial data migration and by ``manage.py seed_platform``.

The database is only a serving copy of a reproducible snapshot.  Rebuilding a
snapshot never edits a source value in place without recording the retrieval
date and source record identifier.
"""

from __future__ import annotations

import csv
import datetime as dt
import gzip
import json
import logging
from pathlib import Path

from django.conf import settings
from django.core.cache import cache
from django.db import transaction

from .models import (
    Country,
    DataSource,
    Indicator,
    Observation,
    ResearchDocument,
    SDGGoal,
    SDGTarget,
)

logger = logging.getLogger(__name__)

REFERENCE = Path(settings.BASE_DIR) / "data" / "reference"
OBSERVATIONS = Path(settings.BASE_DIR) / "data" / "observations"

CACHE_KEY = "intelligence_catalog_version"


def _load(name):
    path = REFERENCE / name
    if not path.exists():
        logger.warning("Reference snapshot missing: %s", path)
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _parse_date(value):
    if not value:
        return None
    try:
        return dt.date.fromisoformat(value[:10])
    except (TypeError, ValueError):
        return None


def _parse_dt(value):
    if not value:
        return None
    try:
        return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def bump_catalog_version():
    # Cached profiles and overview dashboards are derived from the catalogue;
    # clear them so a completed refresh is visible immediately.
    cache.clear()
    cache.set(CACHE_KEY, dt.datetime.now(dt.timezone.utc).timestamp(), timeout=None)


def seed_sources(payload, counts_by_source=None):
    sources = {}
    for row in (payload or {}).get("sources", []):
        sources[row["key"]] = DataSource.objects.update_or_create(
            key=row["key"],
            defaults={
                "organization": row.get("organization", ""),
                "dataset_name": row.get("dataset_name", ""),
                "description": row.get("description", ""),
                "url": row.get("url", ""),
                "api_url": row.get("api_url", ""),
                "license": row.get("license", ""),
                "attribution": row.get("attribution", ""),
                "update_frequency": row.get("update_frequency", ""),
                "retrieval_method": row.get("retrieval_method", ""),
                "adapter_key": row.get("adapter_key", ""),
                "enabled": bool(row.get("enabled", False)),
                "priority": int(row.get("priority", 100)),
                "status": "current" if row.get("enabled") else "catalogued",
                "limitations": row.get("limitations", ""),
                "supported_countries": row.get("supported_countries", []),
                "supported_indicators": [],
            },
        )[0]
    if counts_by_source:
        for key, stats in counts_by_source.items():
            source = sources.get(key)
            if not source:
                continue
            source.supported_countries = sorted(stats.get("countries", []))
            source.supported_indicators = sorted(stats.get("indicators", []))
            source.metadata = {
                **(source.metadata or {}),
                "observation_count": stats.get("observations", 0),
                "indicator_count": len(stats.get("indicators", [])),
                "country_count": len(stats.get("countries", [])),
            }
            source.save(update_fields=["supported_countries", "supported_indicators", "metadata"])
    return sources


def seed_framework(payload):
    goals = {}
    targets = {}
    for row in (payload or {}).get("goals", []):
        goal, _ = SDGGoal.objects.update_or_create(
            number=int(row["number"]),
            defaults={
                "title": row.get("title", ""),
                "description": row.get("description", ""),
                "objective": row.get("description", ""),
                "color": row.get("color", ""),
                "image": row.get("image", ""),
                "official_url": row.get("official_url", ""),
            },
        )
        goals[int(row["number"])] = goal
        for order, target_row in enumerate(row.get("targets", []), start=1):
            target, _ = SDGTarget.objects.update_or_create(
                code=target_row["code"],
                defaults={
                    "goal": goal,
                    "title": target_row.get("title", ""),
                    "description": target_row.get("description", ""),
                    "target_type": target_row.get("target_type", ""),
                    "sort_order": order,
                    "official_url": f"https://sdgs.un.org/goals/goal{row['number']}",
                },
            )
            targets[target_row["code"]] = target
    return goals, targets


def seed_countries(payload):
    countries = {}
    for row in (payload or {}).get("countries", []):
        country, _ = Country.objects.update_or_create(
            iso3=row["iso3"],
            defaults={
                "iso2": row.get("iso2", ""),
                "numeric_code": row.get("numeric_code", ""),
                "name": row["name"],
                "official_name": row.get("official_name", ""),
                "region": row.get("region", ""),
                "subregion": row.get("subregion", ""),
                "sdsn_region_code": row.get("sdsn_region_code", ""),
                "sdsn_region_name": row.get("sdsn_region_name", ""),
                "income_group": row.get("income_group", ""),
                "income_group_year": row.get("income_group_year"),
                "capital": row.get("capital", ""),
                "latitude": row.get("latitude"),
                "longitude": row.get("longitude"),
                "area_km2": row.get("area_km2"),
                "population": row.get("population"),
                "population_year": row.get("population_year"),
                "population_density": row.get("population_density"),
                "urban_population_pct": row.get("urban_population_pct"),
                "rural_population_pct": row.get("rural_population_pct"),
                "population_growth": row.get("population_growth"),
                "languages": row.get("languages", ""),
                "currency": row.get("currency", ""),
                "government_type": row.get("government_type", ""),
                "flag_emoji": row.get("flag_emoji", ""),
                "is_un_member": bool(row.get("is_un_member", True)),
                "landlocked": row.get("landlocked"),
                "metadata": row.get("metadata", {}),
            },
        )
        countries[row["iso3"]] = country
    return countries


def seed_indicators(payload, goals, targets, sources):
    indicators = {}
    for row in (payload or {}).get("indicators", []):
        goal = goals.get(row.get("goal_number")) if row.get("goal_number") else None
        target = targets.get(row.get("target_code")) if row.get("target_code") else None
        source = sources.get(row.get("source_key"))
        indicator, _ = Indicator.objects.update_or_create(
            code=row["code"],
            defaults={
                "name": row.get("name", ""),
                "definition": row.get("definition", ""),
                "framework": row.get("framework", "Other"),
                "theme": row.get("theme", "sdg"),
                "subtheme": row.get("subtheme", ""),
                "unit": row.get("unit", ""),
                "direction": row.get("direction", "neutral"),
                "frequency": row.get("frequency", ""),
                "custodian_agency": row.get("custodian_agency", ""),
                "tier": row.get("tier", ""),
                "target": target,
                "goal": goal,
                "source": source,
                "is_official_sdg": bool(row.get("is_official_sdg", False)),
                "target_value": row.get("target_value"),
                "target_year": row.get("target_year"),
                "target_note": row.get("target_note", ""),
                "series_code": row.get("series_code", ""),
                "edition": row.get("edition", ""),
                "sort_order": int(row.get("sort_order", 0)),
                "metadata": row.get("metadata", {}),
            },
        )
        indicators[row["code"]] = indicator
    return indicators


def _observation_rows(filename):
    path = OBSERVATIONS / filename
    if not path.exists() and not filename.endswith(".gz"):
        compressed = OBSERVATIONS / f"{filename}.gz"
        if compressed.exists():
            path = compressed
    if not path.exists():
        logger.warning("Observation snapshot missing: %s", path)
        return
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            yield row


def seed_observations(countries, indicators, sources, filename, *, batch_size=3000):
    imported = 0
    rejected = 0
    skipped = 0
    batch = []
    retrieved = dt.datetime.now(dt.timezone.utc)
    for row in _observation_rows(filename):
        country = countries.get((row.get("country_iso3") or "").upper())
        indicator = indicators.get(row.get("indicator_code"))
        source = sources.get(row.get("source_key"))
        if not country or not indicator or not source:
            skipped += 1
            continue
        try:
            year = int(float(row.get("year")))
            value = float(row.get("value"))
        except (TypeError, ValueError):
            rejected += 1
            continue
        if not (-1_000_000_000_000_000 <= value <= 1_000_000_000_000_000):
            rejected += 1
            continue
        try:
            metadata = json.loads(row.get("metadata") or "{}")
        except ValueError:
            metadata = {}
        batch.append(Observation(
            country=country,
            indicator=indicator,
            source=source,
            year=year,
            value=value,
            unit=row.get("unit", "") or indicator.unit,
            status=row.get("status") or "observed",
            is_estimated=(row.get("is_estimated") in {"1", "True", "true"}),
            disaggregation=row.get("disaggregation") or "total",
            retrieved_at=retrieved,
            quality_notes=row.get("quality_notes", ""),
            source_record_id=row.get("source_record_id", ""),
            metadata=metadata,
        ))
        if len(batch) >= batch_size:
            Observation.objects.bulk_create(
                batch,
                batch_size=batch_size,
                update_conflicts=True,
                unique_fields=["country", "indicator", "source", "year", "disaggregation"],
                update_fields=[
                    "value", "unit", "status", "is_estimated", "quality_notes",
                    "source_record_id", "metadata", "retrieved_at",
                ],
            )
            imported += len(batch)
            batch = []
    if batch:
        Observation.objects.bulk_create(
            batch,
            batch_size=batch_size,
            update_conflicts=True,
            unique_fields=["country", "indicator", "source", "year", "disaggregation"],
            update_fields=[
                "value", "unit", "status", "is_estimated", "quality_notes",
                "source_record_id", "metadata", "retrieved_at",
            ],
        )
        imported += len(batch)
    return {"imported": imported, "rejected": rejected, "skipped": skipped}


def seed_documents(payload, countries):
    documents = 0
    for row in (payload or {}).get("documents", []):
        ResearchDocument.objects.update_or_create(
            url=row["url"],
            defaults={
                "title": row.get("title", ""),
                "organization": row.get("organization", ""),
                "publication_date": _parse_date(row.get("publication_date")),
                "region": row.get("region", ""),
                "document_type": row.get("document_type", ""),
                "summary": row.get("summary", ""),
                "language": row.get("language", "en"),
                "retrieved_at": _parse_dt(row.get("retrieved_at")),
                "metadata": row.get("metadata", {}),
            },
        )
        documents += 1

    # Official country portals.  These are directories with stable URLs, not
    # AI-written summaries of reports we have not read.
    for country in countries.values():
        for document in reference_country_portals(country):
            ResearchDocument.objects.update_or_create(
                url=document["url"],
                defaults={
                    "title": document["title"],
                    "organization": document["organization"],
                    "country": country,
                    "document_type": document["document_type"],
                    "summary": document["summary"],
                    "language": "en",
                },
            )
            documents += 1
    return documents


def reference_country_portals(country):
    name = country.name
    iso3 = country.iso3
    iso2 = country.iso2 or ""
    slug = name.lower().replace(" ", "-")
    return [
        {
            "title": f"{name}: World Bank country data",
            "organization": "World Bank",
            "url": f"https://data.worldbank.org/country/{iso3}",
            "document_type": "Official data portal",
            "summary": "World Bank country data portal with the latest WDI series, metadata and downloadable datasets.",
        },
        {
            "title": f"{name}: WHO country profile",
            "organization": "World Health Organization (WHO)",
            "url": f"https://www.who.int/countries/{iso2.lower()}/" if iso2 else f"https://www.who.int/countries/",
            "document_type": "Official data portal",
            "summary": "WHO country page with health statistics, publications and country office information.",
        },
        {
            "title": f"{name}: United Nations sustainable development gateway",
            "organization": "United Nations",
            "url": f"https://sdgs.un.org/#country-{iso3}",
            "document_type": "Official data portal",
            "summary": "UN gateway to the 2030 Agenda, Voluntary National Reviews and country-level SDG information.",
        },
        {
            "title": f"{name}: UNDP human development data",
            "organization": "United Nations Development Programme (UNDP)",
            "url": f"https://hdr.undp.org/data-center/specific-country-data#/countries/{iso3}",
            "document_type": "Official data portal",
            "summary": "UNDP Human Development Report data centre. Select the country in the publisher's interface for the latest HDI and related series.",
        },
    ]


def seed_all(verbosity=1):
    sources_payload = _load("sources.json") or {}
    framework_payload = _load("sdg_framework.json") or {}
    countries_payload = _load("countries.json") or {}
    indicators_payload = _load("indicators.json") or {}
    documents_payload = _load("documents.json") or {}
    manifest = _load("build_manifest.json") or {}

    with transaction.atomic():
        sources = seed_sources(sources_payload)
        goals, targets = seed_framework(framework_payload)
        countries = seed_countries(countries_payload)
        indicators = seed_indicators(indicators_payload, goals, targets, sources)

    # Observations are the large tables.  Keep them outside one giant
    # transaction so SQLite can commit in batches.
    totals = {"imported": 0, "rejected": 0, "skipped": 0}
    for filename in ("sdsn.csv", "world_bank.csv", "un_sdg.csv"):
        stats = seed_observations(countries, indicators, sources, filename)
        for key in totals:
            totals[key] += stats.get(key, 0)
        if verbosity >= 1:
            print(f"  {filename}: {stats['imported']:,} imported, "
                  f"{stats['skipped']:,} skipped, {stats['rejected']:,} rejected")

    # Refresh source-level coverage.
    counts = {}
    for source_key, source in sources.items():
        rows = Observation.objects.filter(source=source).values_list(
            "country__iso3", "indicator__code"
        )
        country_set, indicator_set = set(), set()
        for iso3, code in rows:
            country_set.add(iso3)
            indicator_set.add(code)
        counts[source_key] = {
            "countries": sorted(country_set),
            "indicators": sorted(indicator_set),
            "observations": Observation.objects.filter(source=source).count(),
        }
    seed_sources(sources_payload, counts)
    for source_key, source in sources.items():
        stats = counts.get(source_key, {})
        source.supported_countries = stats.get("countries", [])
        source.supported_indicators = stats.get("indicators", [])
        if source_key == "country_metadata":
            source.supported_countries = sorted(countries)
        source.save(update_fields=["supported_countries", "supported_indicators"])

    seed_documents(documents_payload, countries)
    generated = _parse_dt(manifest.get("generated_at"))
    if generated:
        DataSource.objects.filter(key__in=["sdsn", "world_bank", "un_sdg", "country_metadata"]).update(
            last_success_at=generated, last_attempt_at=generated, status="current"
        )

    bump_catalog_version()
    return {
        "sources": len(sources),
        "countries": len(countries),
        "goals": len(goals),
        "targets": len(targets),
        "indicators": len(indicators),
        **totals,
    }