"""World Bank Open Data adapter (World Development Indicators)."""

from __future__ import annotations

import datetime as dt

from .. import reference
from .base import AdapterError, BaseAdapter, ObservationRecord

WB_API = "https://api.worldbank.org/v2"


class WorldBankAdapter(BaseAdapter):
    key = "world_bank"
    source_key = "world_bank"
    allowed_hosts = {"api.worldbank.org"}
    timeout = (10, 120)

    @staticmethod
    def _configs(indicators=None):
        wanted = set(indicators or [])
        configs = reference.WORLD_BANK_INDICATORS
        if wanted:
            configs = [row for row in configs if row["code"] in wanted]
        return configs

    def fetch(self, indicators=None, countries=None, **options):
        wanted_countries = {code.upper() for code in (countries or [])}
        for config in self._configs(indicators):
            code = config["code"]
            page = 1
            pages = 1
            while page <= pages:
                payload = self.get_json(
                    f"{WB_API}/country/all/indicator/{code}",
                    params={
                        "format": "json",
                        "per_page": 20000,
                        "page": page,
                        "date": "1990:2025",
                    },
                )
                if not isinstance(payload, list) or len(payload) < 2:
                    raise AdapterError(f"Unexpected World Bank response for {code}")
                pages = int((payload[0] or {}).get("pages", 1))
                for row in payload[1] or []:
                    iso3 = (row.get("countryiso3code") or "").upper()
                    if wanted_countries and iso3 not in wanted_countries:
                        continue
                    if not iso3 or row.get("value") is None:
                        continue
                    try:
                        year = int(row.get("date"))
                        value = float(row["value"])
                    except (TypeError, ValueError):
                        continue
                    yield ObservationRecord(
                        country_iso3=iso3,
                        indicator_code=code,
                        year=year,
                        value=value,
                        unit=config["unit"],
                        status=config["observation_status"],
                        is_estimated=config["observation_status"] in {"estimated", "modelled"},
                        source_record_id=f"{code}:{iso3}:{year}",
                        quality_notes=(
                            f"World Bank WDI value. Editorial observation status: "
                            f"{config['observation_status']}. Retrieved by the ingestion adapter; "
                            f"original publisher is named in the indicator metadata."
                        ),
                        metadata={
                            "world_bank_indicator": code,
                            "retrieved_for": "platform refresh",
                            "as_of": dt.datetime.now(dt.timezone.utc).isoformat(),
                        },
                    )
                page += 1