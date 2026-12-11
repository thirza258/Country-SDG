"""Normalised data layer for the development intelligence platform.

The legacy ``information`` app keeps reading the two published report CSVs and
its numbers are unchanged.  This app adds the source registry, the official
SDG goal/target/indicator hierarchy, provenance-preserving observations,
ingestion audit logs, forecasts, research documents, saved reports and AI
query logs.

Design rules enforced by the schema:

* one observation row belongs to exactly one country, indicator and source;
* the original source value is never overwritten by a correction;
* missing is represented by the absence of a row, never by zero;
* projections live in ``Forecast`` and carry a model, scenario and interval.
"""

from __future__ import annotations

import uuid

from django.db import models


class DataSource(models.Model):
    """A registered organisation / dataset with its licence and freshness."""

    STATUS = [
        ("catalogued", "Catalogued"),
        ("current", "Current"),
        ("stale", "Stale"),
        ("unavailable", "Unavailable"),
        ("error", "Error"),
        ("disabled", "Disabled"),
    ]

    key = models.SlugField(max_length=80, unique=True)
    organization = models.CharField(max_length=250)
    dataset_name = models.CharField(max_length=300)
    description = models.TextField(blank=True)
    url = models.URLField(max_length=500, blank=True)
    api_url = models.URLField(max_length=500, blank=True)
    license = models.CharField(max_length=300, blank=True)
    attribution = models.TextField(blank=True)
    update_frequency = models.CharField(max_length=150, blank=True)
    retrieval_method = models.CharField(max_length=250, blank=True)
    adapter_key = models.CharField(max_length=100, blank=True)
    enabled = models.BooleanField(default=False)
    priority = models.PositiveSmallIntegerField(default=100)
    status = models.CharField(max_length=30, choices=STATUS, default="catalogued")
    last_success_at = models.DateTimeField(null=True, blank=True)
    last_attempt_at = models.DateTimeField(null=True, blank=True)
    supported_countries = models.JSONField(default=list, blank=True)
    supported_indicators = models.JSONField(default=list, blank=True)
    limitations = models.TextField(blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["priority", "organization", "dataset_name"]

    def __str__(self):
        return f"{self.organization} — {self.dataset_name}"


class Country(models.Model):
    """An ISO 3166-1 country with World Bank classification metadata."""

    iso3 = models.CharField(max_length=3, unique=True)
    iso2 = models.CharField(max_length=2, blank=True, db_index=True)
    numeric_code = models.CharField(max_length=3, blank=True, db_index=True)
    name = models.CharField(max_length=250, unique=True, db_index=True)
    official_name = models.CharField(max_length=350, blank=True)
    region = models.CharField(max_length=120, blank=True, db_index=True)
    subregion = models.CharField(max_length=150, blank=True)
    sdsn_region_code = models.CharField(max_length=80, blank=True)
    sdsn_region_name = models.CharField(max_length=150, blank=True)
    income_group = models.CharField(max_length=80, blank=True, db_index=True)
    income_group_year = models.PositiveSmallIntegerField(null=True, blank=True)
    capital = models.CharField(max_length=200, blank=True)
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    area_km2 = models.FloatField(null=True, blank=True)
    population = models.BigIntegerField(null=True, blank=True)
    population_year = models.PositiveSmallIntegerField(null=True, blank=True)
    population_density = models.FloatField(null=True, blank=True)
    urban_population_pct = models.FloatField(null=True, blank=True)
    rural_population_pct = models.FloatField(null=True, blank=True)
    population_growth = models.FloatField(null=True, blank=True)
    languages = models.CharField(max_length=400, blank=True)
    currency = models.CharField(max_length=300, blank=True)
    government_type = models.CharField(max_length=250, blank=True)
    flag_emoji = models.CharField(max_length=16, blank=True)
    is_un_member = models.BooleanField(default=True)
    landlocked = models.BooleanField(null=True, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "countries"

    def __str__(self):
        return self.name

    @property
    def flag(self):
        return self.flag_emoji or ""

    @property
    def coordinates(self):
        if self.latitude is None or self.longitude is None:
            return ""
        return (
            f"{abs(self.latitude):.2f}° {'N' if self.latitude >= 0 else 'S'}, "
            f"{abs(self.longitude):.2f}° {'E' if self.longitude >= 0 else 'W'}"
        )


class SDGGoal(models.Model):
    number = models.PositiveSmallIntegerField(unique=True)
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    objective = models.TextField(blank=True)
    color = models.CharField(max_length=16, blank=True)
    image = models.CharField(max_length=300, blank=True)
    official_url = models.URLField(max_length=500, blank=True)

    class Meta:
        ordering = ["number"]

    def __str__(self):
        return f"SDG {self.number}: {self.title}"


class SDGTarget(models.Model):
    goal = models.ForeignKey(SDGGoal, on_delete=models.CASCADE, related_name="targets")
    code = models.CharField(max_length=10, unique=True, db_index=True)
    title = models.TextField()
    description = models.TextField(blank=True)
    target_type = models.CharField(max_length=40, blank=True)
    sort_order = models.PositiveSmallIntegerField(default=0)
    official_url = models.URLField(max_length=500, blank=True)

    class Meta:
        ordering = ["goal__number", "sort_order", "code"]

    def __str__(self):
        return f"Target {self.code}"


class Indicator(models.Model):
    """One measurable series, tied to the SDG framework where applicable."""

    FRAMEWORKS = [
        ("UN SDG", "UN SDG Global Database"),
        ("World Bank WDI", "World Bank World Development Indicators"),
        ("SDSN SDG Index", "Sustainable Development Report / SDG Index"),
        ("UNDP HDI", "UNDP Human Development Index"),
        ("WHO", "World Health Organization"),
        ("Other", "Other official framework"),
    ]
    THEMES = [
        ("sdg", "SDG performance"),
        ("economy", "Economy"),
        ("demographics", "Demographics"),
        ("social", "Social development"),
        ("environment", "Environment"),
        ("governance", "Governance"),
        ("digital", "Digital development"),
        ("infrastructure", "Infrastructure"),
    ]
    DIRECTIONS = [
        ("higher", "Higher is better"),
        ("lower", "Lower is better"),
        ("neutral", "No inherent direction"),
    ]

    code = models.CharField(max_length=80, unique=True, db_index=True)
    name = models.CharField(max_length=500)
    definition = models.TextField(blank=True)
    framework = models.CharField(max_length=40, choices=FRAMEWORKS, default="Other")
    theme = models.CharField(max_length=40, choices=THEMES, default="sdg", db_index=True)
    subtheme = models.CharField(max_length=120, blank=True)
    unit = models.CharField(max_length=120, blank=True)
    direction = models.CharField(max_length=20, choices=DIRECTIONS, default="higher")
    frequency = models.CharField(max_length=200, blank=True)
    custodian_agency = models.CharField(max_length=400, blank=True)
    tier = models.CharField(max_length=20, blank=True)
    target = models.ForeignKey(
        SDGTarget, on_delete=models.SET_NULL, null=True, blank=True, related_name="indicators"
    )
    goal = models.ForeignKey(
        SDGGoal, on_delete=models.SET_NULL, null=True, blank=True, related_name="indicators"
    )
    source = models.ForeignKey(
        DataSource, on_delete=models.SET_NULL, null=True, blank=True, related_name="indicators"
    )
    is_official_sdg = models.BooleanField(default=False)
    target_value = models.FloatField(null=True, blank=True)
    target_year = models.PositiveSmallIntegerField(null=True, blank=True)
    target_note = models.TextField(blank=True)
    series_code = models.CharField(max_length=80, blank=True)
    edition = models.CharField(max_length=120, blank=True)
    sort_order = models.PositiveIntegerField(default=0)
    metadata = models.JSONField(default=dict, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["sort_order", "code"]
        indexes = [
            models.Index(fields=["framework", "theme"]),
            models.Index(fields=["goal", "sort_order"]),
        ]

    def __str__(self):
        return f"{self.code} — {self.name}"

    @property
    def metadata_url(self):
        if self.is_official_sdg:
            parts = self.code.replace(".", "-").split("-")
            if len(parts) >= 3:
                padded = "-".join(part.zfill(2) for part in parts[:3])
                return (
                    "https://unstats.un.org/sdgs/metadata/files/"
                    f"Metadata-{padded}.pdf"
                )
        return self.source.url if self.source else ""


class Observation(models.Model):
    """A single country–indicator–year value with full provenance."""

    STATUS = [
        ("observed", "Observed"),
        ("estimated", "Estimated"),
        ("modelled", "Modelled"),
        ("calculated", "Calculated index"),
        ("published", "Published index"),
        ("forecast", "Forecast"),
        ("not_reported", "Not reported"),
        ("not_applicable", "Not applicable"),
        ("suppressed", "Suppressed"),
        ("unavailable", "Unavailable"),
        ("disputed", "Disputed / under revision"),
    ]

    country = models.ForeignKey(Country, on_delete=models.CASCADE, related_name="observations")
    indicator = models.ForeignKey(Indicator, on_delete=models.CASCADE, related_name="observations")
    source = models.ForeignKey(DataSource, on_delete=models.PROTECT, related_name="observations")
    year = models.PositiveSmallIntegerField(db_index=True)
    value = models.FloatField()
    unit = models.CharField(max_length=120, blank=True)
    status = models.CharField(max_length=30, choices=STATUS, default="observed", db_index=True)
    is_estimated = models.BooleanField(default=False)
    disaggregation = models.CharField(max_length=160, default="total")
    retrieved_at = models.DateTimeField(null=True, blank=True)
    source_updated_at = models.DateTimeField(null=True, blank=True)
    quality_notes = models.TextField(blank=True)
    source_record_id = models.CharField(max_length=300, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["country", "indicator", "source", "year", "disaggregation"],
                name="uniq_country_indicator_source_year_disaggregation",
            )
        ]
        indexes = [
            models.Index(fields=["indicator", "year"]),
            models.Index(fields=["country", "indicator", "year"]),
            models.Index(fields=["source", "year"]),
            models.Index(fields=["indicator", "status"]),
        ]
        ordering = ["indicator_id", "country_id", "year"]

    def __str__(self):
        return f"{self.country.iso3} {self.indicator.code} {self.year}: {self.value}"


class DataIngestionRun(models.Model):
    STATUS = [
        ("running", "Running"),
        ("success", "Success"),
        ("partial", "Partial success"),
        ("failed", "Failed"),
        ("skipped", "Skipped"),
    ]

    source = models.ForeignKey(DataSource, on_delete=models.CASCADE, related_name="ingestion_runs")
    adapter = models.CharField(max_length=100, blank=True)
    started_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUS, default="running")
    records_imported = models.PositiveIntegerField(default=0)
    records_rejected = models.PositiveIntegerField(default=0)
    records_skipped = models.PositiveIntegerField(default=0)
    error_details = models.TextField(blank=True)
    log = models.JSONField(default=list, blank=True)
    triggered_by = models.CharField(max_length=150, blank=True)
    snapshot_path = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ["-started_at"]

    def __str__(self):
        return f"{self.source.key} run {self.started_at:%Y-%m-%d %H:%M} ({self.status})"


class DataCorrection(models.Model):
    """An audited proposed correction.  The source observation is immutable."""

    STATUS = [
        ("pending", "Pending review"),
        ("approved", "Approved"),
        ("rejected", "Rejected"),
        ("withdrawn", "Withdrawn"),
    ]

    observation = models.ForeignKey(
        Observation, on_delete=models.SET_NULL, null=True, blank=True, related_name="corrections"
    )
    country = models.ForeignKey(Country, on_delete=models.CASCADE, related_name="corrections")
    indicator = models.ForeignKey(Indicator, on_delete=models.CASCADE, related_name="corrections")
    year = models.PositiveSmallIntegerField()
    original_value = models.FloatField(null=True, blank=True)
    corrected_value = models.FloatField(null=True, blank=True)
    reason = models.TextField()
    source_reference = models.CharField(max_length=500, blank=True)
    status = models.CharField(max_length=20, choices=STATUS, default="pending")
    proposed_by = models.CharField(max_length=150, blank=True)
    reviewed_by = models.CharField(max_length=150, blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Correction {self.indicator.code} {self.country.iso3} {self.year}"


class Forecast(models.Model):
    """A transparent projection, never a historical observation."""

    SCENARIOS = [
        ("current", "Continuation of current trend"),
        ("faster", "Faster improvement"),
        ("slower", "Slower improvement"),
        ("policy", "Policy intervention pathway"),
        ("shock", "External shock"),
    ]
    MODELS = [
        ("linear", "Linear trend (OLS)"),
        ("cagr", "Compound annual growth"),
        ("holt", "Holt exponential smoothing"),
        ("ar1", "First-order autoregression"),
    ]

    country = models.ForeignKey(Country, on_delete=models.CASCADE, related_name="forecasts")
    indicator = models.ForeignKey(Indicator, on_delete=models.CASCADE, related_name="forecasts")
    target_year = models.PositiveSmallIntegerField(default=2030)
    predicted_value = models.FloatField()
    lower_bound = models.FloatField(null=True, blank=True)
    upper_bound = models.FloatField(null=True, blank=True)
    model_name = models.CharField(max_length=20, choices=MODELS, default="linear")
    scenario = models.CharField(max_length=20, choices=SCENARIOS, default="current")
    based_on_start_year = models.PositiveSmallIntegerField(null=True, blank=True)
    based_on_end_year = models.PositiveSmallIntegerField(null=True, blank=True)
    n_observations = models.PositiveSmallIntegerField(default=0)
    r_squared = models.FloatField(null=True, blank=True)
    method_notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["country", "indicator", "target_year", "model_name", "scenario"],
                name="uniq_forecast_country_indicator_year_model_scenario",
            )
        ]
        ordering = ["country", "indicator", "target_year"]

    def __str__(self):
        return f"{self.country.iso3} {self.indicator.code} {self.target_year} ({self.scenario})"


class ResearchDocument(models.Model):
    title = models.CharField(max_length=500)
    organization = models.CharField(max_length=250)
    publication_date = models.DateField(null=True, blank=True)
    country = models.ForeignKey(
        Country, on_delete=models.SET_NULL, null=True, blank=True, related_name="research_documents"
    )
    region = models.CharField(max_length=150, blank=True)
    goal = models.ForeignKey(
        SDGGoal, on_delete=models.SET_NULL, null=True, blank=True, related_name="research_documents"
    )
    url = models.URLField(max_length=800, unique=True)
    document_type = models.CharField(max_length=120, blank=True)
    summary = models.TextField(blank=True)
    language = models.CharField(max_length=20, default="en")
    retrieved_at = models.DateTimeField(null=True, blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-publication_date", "organization", "title"]

    def __str__(self):
        return self.title


class SavedReport(models.Model):
    REPORT_TYPES = [
        ("country", "Country development report"),
        ("sdg", "SDG performance report"),
        ("goal", "Individual goal report"),
        ("comparison", "Country comparison report"),
        ("region", "Regional development report"),
        ("indicator", "Indicator analysis report"),
        ("progress", "2030 progress report"),
        ("quality", "Data quality report"),
    ]

    token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    title = models.CharField(max_length=300)
    report_type = models.CharField(max_length=30, choices=REPORT_TYPES)
    config = models.JSONField(default=dict)
    session_key = models.CharField(max_length=100, blank=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self):
        return self.title


class AIQueryLog(models.Model):
    question = models.TextField()
    country = models.ForeignKey(
        Country, on_delete=models.SET_NULL, null=True, blank=True, related_name="ai_queries"
    )
    goal = models.ForeignKey(
        SDGGoal, on_delete=models.SET_NULL, null=True, blank=True, related_name="ai_queries"
    )
    answer = models.TextField(blank=True)
    model_name = models.CharField(max_length=150, blank=True)
    sources = models.JSONField(default=list, blank=True)
    context = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=30, default="ok")
    latency_ms = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.question[:80]