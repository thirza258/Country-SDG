"""UN SDG Global Database adapter for the selected official indicators."""

from __future__ import annotations

from .. import reference, sdg_api
from .base import BaseAdapter, ObservationRecord


class UnSdgAdapter(BaseAdapter):
    key = "un_sdg"
    source_key = "un_sdg"
    allowed_hosts = {"unstats.un.org"}
    timeout = (10, 120)

    def _configs(self, indicators=None):
        wanted = set(indicators or [])
        rows = reference.UN_SDG_SELECTED
        if wanted:
            rows = [row for row in rows if row["code"] in wanted]
        return rows

    def fetch(self, indicators=None, countries=None, **options):
        wanted_countries = {code.upper() for code in (countries or [])}
        from ..models import Country

        numeric_to_iso3 = {
            str(row.numeric_code): row.iso3
            for row in Country.objects.exclude(numeric_code="")
            if not wanted_countries or row.iso3 in wanted_countries
        }
        for config in self._configs(indicators):
            try:
                records = sdg_api.fetch_indicator_records(config["code"], config.get("dimensions"), years=reference.UN_FETCH_YEARS)
            except RuntimeError:
                continue
            canonical = sdg_api.canonical_records(records, config["series"], config.get("dimensions"))
            chosen: dict[tuple[str, int], dict] = {}
            for record in canonical:
                iso3 = numeric_to_iso3.get(str(record.get("geoAreaCode") or ""))
                if not iso3:
                    if wanted_countries:
                        continue
                    iso3 = self._map_iso3(record)
                if not iso3:
                    continue
                try:
                    year = int(float(record.get("timePeriodStart")))
                except (TypeError, ValueError):
                    continue
                if not 1990 <= year <= 2025:
                    continue
                if sdg_api.parse_value(record.get("value")) is None:
                    continue
                key = (iso3, year)
                if key not in chosen or sdg_api.record_priority(record) < sdg_api.record_priority(chosen[key]):
                    chosen[key] = record

            for (iso3, year), record in chosen.items():
                attributes = record.get("attributes") or {}
                dimensions = record.get("dimensions") or {}
                status = sdg_api.observation_status(record)
                unit_code = attributes.get("Units") or ""
                unit = reference.UN_UNIT_LABELS.get(unit_code, config.get("unit", ""))
                footnotes = " ".join(str(note) for note in (record.get("footnotes") or []) if note)
                yield ObservationRecord(
                    country_iso3=iso3,
                    indicator_code=config["code"],
                    year=year,
                    value=sdg_api.parse_value(record.get("value")),
                    unit=unit,
                    status=status,
                    is_estimated=status in {"estimated", "modelled"},
                    source_record_id=f"{config['series']}:{record.get('geoAreaCode')}:{year}",
                    quality_notes=(
                        f"UN SDG series {config['series']}; nature {attributes.get('Nature', 'n/a')}; "
                        f"observation status {attributes.get('Observation Status', 'n/a')}; "
                        f"reporting type {dimensions.get('Reporting Type', 'n/a')}. "
                        f"{footnotes[:500]}"
                    ).strip(),
                    metadata={
                        "series": config["series"],
                        "series_description": record.get("seriesDescription", ""),
                        "dimensions": dimensions,
                        "nature": attributes.get("Nature", ""),
                        "observation_status": attributes.get("Observation Status", ""),
                        "unit_code": unit_code,
                        "source_in_record": record.get("source", ""),
                    },
                )

    @staticmethod
    def _map_iso3(record):
        from ..models import Country

        name = (record.get("geoAreaName") or "").strip()
        if not name:
            return ""
        country = Country.objects.filter(name__iexact=name).only("iso3").first()
        return country.iso3 if country else ""