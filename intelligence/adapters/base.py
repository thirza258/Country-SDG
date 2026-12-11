"""Shared adapter machinery: safe URLs, bounded retries and record shape."""

from __future__ import annotations

import ipaddress
import json
import logging
import socket
import time
from dataclasses import dataclass, field
from urllib.parse import urlparse

import requests

logger = logging.getLogger(__name__)

USER_AGENT = "Country-SDG data ingestion (https://github.com/thirza258/Country-SDG)"


class AdapterError(Exception):
    """A source returned something the adapter cannot safely interpret."""


@dataclass
class ObservationRecord:
    country_iso3: str
    indicator_code: str
    year: int
    value: float
    unit: str = ""
    status: str = "observed"
    is_estimated: bool = False
    disaggregation: str = "total"
    source_record_id: str = ""
    quality_notes: str = ""
    metadata: dict = field(default_factory=dict)


def validate_remote_url(url: str, *, allowed_hosts: set[str] | None = None) -> str:
    """Reject non-HTTPS and private-network URLs before a request is made.

    Source URLs are configuration, not user input, but the registry is
    editable in the admin.  Resolving the hostname and checking every address
    prevents a mistyped or malicious registry row from becoming an SSRF
    primitive.
    """
    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise AdapterError("Only HTTPS source URLs are permitted")
    host = parsed.hostname
    if not host:
        raise AdapterError("Source URL has no hostname")
    if allowed_hosts and host not in allowed_hosts:
        raise AdapterError(f"Host {host!r} is not in the adapter allow-list")
    try:
        addresses = {item[4][0] for item in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)}
    except OSError as error:
        raise AdapterError(f"Cannot resolve source host {host!r}: {error}") from error
    for address in addresses:
        ip = ipaddress.ip_address(address)
        if (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved
                or ip.is_multicast or ip.is_unspecified):
            raise AdapterError(f"Source host {host!r} resolves to a non-public address")
    return url


class BaseAdapter:
    key = ""
    source_key = ""
    allowed_hosts: set[str] = set()
    timeout = (5, 60)
    attempts = 3

    def fetch(self, **options):
        raise NotImplementedError

    def get_json(self, url, *, params=None):
        validate_remote_url(url, allowed_hosts=self.allowed_hosts or None)
        last_error = None
        for attempt in range(1, self.attempts + 1):
            try:
                response = requests.get(
                    url,
                    params=params,
                    timeout=self.timeout,
                    headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
                )
                response.raise_for_status()
                return json.loads(response.content.decode("utf-8-sig"))
            except (requests.RequestException, ValueError) as error:
                last_error = error
                if attempt == self.attempts:
                    break
                time.sleep(min(20, 2 ** attempt))
        raise AdapterError(f"GET {url} failed after {self.attempts} attempts: {last_error}") from last_error

    def validate(self, record: ObservationRecord) -> None:
        if not record.country_iso3 or len(record.country_iso3) != 3:
            raise AdapterError("Record has no ISO3 country code")
        if not record.indicator_code:
            raise AdapterError("Record has no indicator code")
        if not 1900 <= int(record.year) <= 2100:
            raise AdapterError("Observation year outside the permitted range")
        try:
            value = float(record.value)
        except (TypeError, ValueError) as error:
            raise AdapterError("Observation value is not numeric") from error
        if value != value or value in (float("inf"), float("-inf")):
            raise AdapterError("Observation value is not finite")
        if abs(value) > 1_000_000_000_000_000:
            raise AdapterError("Observation value is implausibly large")
        if record.status not in {
            "observed", "estimated", "modelled", "calculated", "published",
            "forecast", "not_reported", "not_applicable", "suppressed",
            "unavailable", "disputed",
        }:
            raise AdapterError(f"Unknown observation status {record.status!r}")
        if record.disaggregation in {"", None}:
            raise AdapterError("Observation disaggregation is empty")