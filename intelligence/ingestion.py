"""Source-independent ingestion pipeline.

Each source refreshes independently.  A failure is recorded against that
source and never raises into a page render: the site continues to serve the
last validated observations already in the database.
"""

from __future__ import annotations

import datetime as dt
import logging
import traceback

from django.db import transaction
from django.utils import timezone

from .adapters.base import AdapterError
from .adapters.un_sdg import UnSdgAdapter
from .adapters.world_bank import WorldBankAdapter
from .models import Country, DataIngestionRun, DataSource, Indicator, Observation

logger = logging.getLogger(__name__)

ADAPTERS = {
    "world_bank": WorldBankAdapter,
    "un_sdg": UnSdgAdapter,
}

MAX_CONSECUTIVE_FAILURES = 3


def _source_metadata(source):
    return dict(source.metadata or {})


def _mark_failure(source, run, error):
    metadata = _source_metadata(source)
    failures = int(metadata.get("consecutive_failures", 0)) + 1
    metadata.update({
        "consecutive_failures": failures,
        "last_error": str(error)[:1000],
        "last_error_at": timezone.now().isoformat(),
    })
    source.metadata = metadata
    source.last_attempt_at = timezone.now()
    source.last_success_at = source.last_success_at
    source.status = "unavailable" if failures >= MAX_CONSECUTIVE_FAILURES else "error"
    source.save(update_fields=["metadata", "last_attempt_at", "status"])
    run.status = "failed"
    run.completed_at = timezone.now()
    run.error_details = f"{type(error).__name__}: {error}"[:4000]
    run.log = [*(run.log or []), {"level": "error", "message": str(error)[:1000]}][-50:]
    run.save(update_fields=["status", "completed_at", "error_details", "log"])


def run_ingestion(source_key, *, indicators=None, countries=None, triggered_by="command",
                  force=False, batch_size=2000):
    """Refresh one source and return its ``DataIngestionRun``.

    ``indicators`` and ``countries`` are optional filters.  The method never
    deletes existing observations: a failed or partial refresh leaves the
    last-known-good rows untouched.
    """
    try:
        source = DataSource.objects.get(key=source_key)
    except DataSource.DoesNotExist:
        raise AdapterError(f"Unknown data source {source_key!r}") from None

    if not source.enabled:
        run = DataIngestionRun.objects.create(
            source=source, adapter=source.adapter_key, status="skipped",
            triggered_by=triggered_by, completed_at=timezone.now(),
            error_details="Source is disabled in the registry.",
        )
        return run

    metadata = _source_metadata(source)
    if (not force and source.status == "unavailable"
            and int(metadata.get("consecutive_failures", 0)) >= MAX_CONSECUTIVE_FAILURES):
        run = DataIngestionRun.objects.create(
            source=source, adapter=source.adapter_key, status="skipped",
            triggered_by=triggered_by, completed_at=timezone.now(),
            error_details="Circuit breaker open: repeated source failures. Use --force to retry.",
        )
        return run

    adapter_class = ADAPTERS.get(source.adapter_key)
    if adapter_class is None:
        run = DataIngestionRun.objects.create(
            source=source, adapter=source.adapter_key, status="skipped",
            triggered_by=triggered_by, completed_at=timezone.now(),
            error_details="No live adapter is installed for this source.",
        )
        return run

    run = DataIngestionRun.objects.create(
        source=source,
        adapter=source.adapter_key,
        status="running",
        triggered_by=triggered_by,
    )
    source.last_attempt_at = timezone.now()
    source.save(update_fields=["last_attempt_at"])

    country_map = {row.iso3: row for row in Country.objects.all()}
    indicator_map = {row.code: row for row in Indicator.objects.all()}
    adapter = adapter_class()
    batch = []
    seen = set()
    imported = 0
    skipped = 0
    rejected = 0
    rejection_reasons = {}

    def reject(reason):
        nonlocal rejected
        rejected += 1
        rejection_reasons[reason] = rejection_reasons.get(reason, 0) + 1

    def flush():
        nonlocal imported, batch
        if not batch:
            return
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

    try:
        retrieved = timezone.now()
        for record in adapter.fetch(indicators=indicators, countries=countries):
            try:
                adapter.validate(record)
            except AdapterError as error:
                reject(str(error))
                continue
            country = country_map.get(record.country_iso3.upper())
            indicator = indicator_map.get(record.indicator_code)
            if country is None:
                reject("Unknown country ISO3")
                continue
            if indicator is None:
                reject("Unknown indicator code")
                continue
            key = (country.pk, indicator.pk, int(record.year), record.disaggregation)
            if key in seen:
                skipped += 1
                continue
            seen.add(key)
            batch.append(Observation(
                country=country,
                indicator=indicator,
                source=source,
                year=int(record.year),
                value=float(record.value),
                unit=record.unit or indicator.unit,
                status=record.status,
                is_estimated=bool(record.is_estimated),
                disaggregation=record.disaggregation or "total",
                retrieved_at=retrieved,
                quality_notes=record.quality_notes,
                source_record_id=record.source_record_id,
                metadata=record.metadata,
            ))
            if len(batch) >= batch_size:
                flush()
        flush()
    except Exception as error:  # adapter/network/API failure
        flush()
        logger.exception("Ingestion failed for %s", source_key)
        run.records_imported = imported
        run.records_skipped = skipped
        run.records_rejected = rejected
        run.log = [
            {"level": "warning", "message": "Partial data may have been imported before the failure."},
            {"level": "error", "message": traceback.format_exc()[-2000:]},
        ]
        _mark_failure(source, run, error)
        return run

    status = "success" if rejected == 0 else "partial"
    with transaction.atomic():
        run.status = status
        run.completed_at = timezone.now()
        run.records_imported = imported
        run.records_skipped = skipped
        run.records_rejected = rejected
        run.log = [
            {"level": "info", "message": "Import completed."},
            {"level": "info", "message": f"Imported {imported:,}; skipped {skipped:,}; rejected {rejected:,}."},
            *[
                {"level": "warning", "message": f"Rejected {count:,}: {reason}"}
                for reason, count in sorted(rejection_reasons.items(), key=lambda item: -item[1])[:10]
            ],
        ]
        run.save(update_fields=[
            "status", "completed_at", "records_imported", "records_skipped",
            "records_rejected", "log",
        ])
        metadata = _source_metadata(source)
        metadata["consecutive_failures"] = 0
        source.metadata = metadata
        source.status = "current"
        source.last_success_at = timezone.now()
        source.save(update_fields=["metadata", "status", "last_success_at"])

    # Refresh source-level coverage lists.
    rows = Observation.objects.filter(source=source).values_list("country__iso3", "indicator__code")
    country_set, indicator_set = set(), set()
    for iso3, code in rows:
        country_set.add(iso3)
        indicator_set.add(code)
    from .seeding import bump_catalog_version

    bump_catalog_version()
    source.supported_countries = sorted(country_set)
    source.supported_indicators = sorted(indicator_set)
    metadata = _source_metadata(source)
    metadata.update({
        "observation_count": Observation.objects.filter(source=source).count(),
        "country_count": len(country_set),
        "indicator_count": len(indicator_set),
    })
    source.metadata = metadata
    source.save(update_fields=["supported_countries", "supported_indicators", "metadata"])
    return run


def freshness_report():
    """A compact snapshot for the data-quality and admin dashboards."""
    now = timezone.now()
    rows = []
    for source in DataSource.objects.all().order_by("priority", "organization"):
        last_run = source.ingestion_runs.first()
        age_days = None
        if source.last_success_at:
            age_days = (now - source.last_success_at).days
        rows.append({
            "source": source,
            "last_run": last_run,
            "age_days": age_days,
            "observation_count": Observation.objects.filter(source=source).count(),
            "country_count": Country.objects.filter(observations__source=source).distinct().count(),
            "indicator_count": Indicator.objects.filter(observations__source=source).distinct().count(),
        })
    return {
        "generated_at": now,
        "sources": rows,
        "stale": [row for row in rows if row["age_days"] is None or row["age_days"] > 365],
    }