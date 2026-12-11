"""Administration for the development intelligence layer.

Observations are deliberately read-only in the admin: a correction is a
separate, audited record that never overwrites the source value.  Ingestion is
triggered per source and failures are logged, not raised into pages.
"""

from django.contrib import admin, messages
from django.utils import timezone

from .ingestion import run_ingestion
from .models import (
    AIQueryLog,
    Country,
    DataCorrection,
    DataIngestionRun,
    DataSource,
    Forecast,
    Indicator,
    Observation,
    ResearchDocument,
    SavedReport,
    SDGGoal,
    SDGTarget,
)


@admin.register(Country)
class CountryAdmin(admin.ModelAdmin):
    list_display = ("iso3", "name", "region", "income_group", "population", "population_year")
    list_filter = ("region", "income_group", "is_un_member")
    search_fields = ("name", "official_name", "iso3", "iso2", "capital")
    ordering = ("name",)


class TargetInline(admin.TabularInline):
    model = SDGTarget
    extra = 0
    fields = ("code", "title", "target_type", "sort_order")


@admin.register(SDGGoal)
class SDGGoalAdmin(admin.ModelAdmin):
    list_display = ("number", "title", "targets_count", "indicators_count")
    search_fields = ("title", "description")
    inlines = [TargetInline]

    @admin.display(description="Targets")
    def targets_count(self, obj):
        return obj.targets.count()

    @admin.display(description="Indicators")
    def indicators_count(self, obj):
        return obj.indicators.count()


@admin.register(SDGTarget)
class SDGTargetAdmin(admin.ModelAdmin):
    list_display = ("code", "goal", "title", "target_type", "indicators_count")
    list_filter = ("goal", "target_type")
    search_fields = ("code", "title", "description")

    @admin.display(description="Indicators")
    def indicators_count(self, obj):
        return obj.indicators.count()


class ObservationInline(admin.TabularInline):
    model = Observation
    extra = 0
    can_delete = False
    fields = ("country", "source", "year", "value", "unit", "status", "is_estimated")
    readonly_fields = fields
    max_num = 20

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Indicator)
class IndicatorAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "framework", "theme", "unit", "direction", "source", "observations_count")
    list_filter = ("framework", "theme", "direction", "source", "is_official_sdg")
    search_fields = ("code", "name", "definition", "series_code")
    list_select_related = ("goal", "target", "source")
    fieldsets = (
        ("Identity", {"fields": ("code", "name", "definition", "framework", "theme", "subtheme")}),
        ("Measurement", {"fields": ("unit", "direction", "frequency", "custodian_agency", "tier", "series_code", "edition")}),
        ("Framework", {"fields": ("goal", "target", "is_official_sdg", "sort_order")}),
        ("Source and target", {"fields": ("source", "target_value", "target_year", "target_note")}),
        ("Metadata", {"fields": ("metadata",)}),
    )

    @admin.display(description="Observations")
    def observations_count(self, obj):
        return obj.observations.count()


@admin.register(DataSource)
class DataSourceAdmin(admin.ModelAdmin):
    list_display = ("key", "organization", "dataset_name", "status", "enabled", "priority", "last_success_at")
    list_filter = ("status", "enabled")
    search_fields = ("key", "organization", "dataset_name", "description")
    readonly_fields = ("last_success_at", "last_attempt_at")
    actions = ("run_refresh",)

    @admin.action(description="Refresh selected source(s) now")
    def run_refresh(self, request, queryset):
        for source in queryset:
            if not source.enabled:
                self.message_user(request, f"{source.key}: disabled; skipped.", messages.WARNING)
                continue
            run = run_ingestion(source.key, triggered_by=f"admin:{request.user}")
            level = messages.SUCCESS if run.status in {"success", "partial"} else messages.ERROR
            self.message_user(
                request,
                f"{source.key}: {run.status}; {run.records_imported:,} imported, "
                f"{run.records_rejected:,} rejected.",
                level,
            )


@admin.register(Observation)
class ObservationAdmin(admin.ModelAdmin):
    list_display = ("country", "indicator", "year", "value", "unit", "status", "source", "is_estimated")
    list_filter = ("status", "is_estimated", "source", "indicator__framework")
    search_fields = ("country__name", "country__iso3", "indicator__code", "indicator__name", "source_record_id")
    list_select_related = ("country", "indicator", "source")
    date_hierarchy = "retrieved_at"
    readonly_fields = tuple(field.name for field in Observation._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        # Inspect only.  Corrections go through DataCorrection.
        return False


@admin.register(DataIngestionRun)
class DataIngestionRunAdmin(admin.ModelAdmin):
    list_display = ("source", "started_at", "completed_at", "status", "records_imported",
                    "records_rejected", "records_skipped")
    list_filter = ("status", "source")
    readonly_fields = tuple(field.name for field in DataIngestionRun._meta.fields)

    def has_add_permission(self, request):
        return False


@admin.register(DataCorrection)
class DataCorrectionAdmin(admin.ModelAdmin):
    list_display = ("indicator", "country", "year", "original_value", "corrected_value", "status", "created_at")
    list_filter = ("status", "indicator__framework")
    search_fields = ("country__name", "indicator__code", "reason", "source_reference")
    readonly_fields = ("created_at", "reviewed_at")
    actions = ("approve", "reject")

    @admin.action(description="Approve selected corrections (source observation untouched)")
    def approve(self, request, queryset):
        updated = queryset.update(
            status="approved", reviewed_by=str(request.user), reviewed_at=timezone.now()
        )
        self.message_user(request, f"{updated} correction(s) approved. Original observations remain unchanged.")

    @admin.action(description="Reject selected corrections")
    def reject(self, request, queryset):
        updated = queryset.update(
            status="rejected", reviewed_by=str(request.user), reviewed_at=timezone.now()
        )
        self.message_user(request, f"{updated} correction(s) rejected.")


@admin.register(Forecast)
class ForecastAdmin(admin.ModelAdmin):
    list_display = ("country", "indicator", "target_year", "scenario", "model_name",
                    "predicted_value", "r_squared", "created_at")
    list_filter = ("scenario", "model_name", "target_year")
    search_fields = ("country__name", "indicator__code")
    readonly_fields = ("created_at",)


@admin.register(ResearchDocument)
class ResearchDocumentAdmin(admin.ModelAdmin):
    list_display = ("title", "organization", "document_type", "country", "publication_date")
    list_filter = ("organization", "document_type")
    search_fields = ("title", "organization", "summary")


@admin.register(SavedReport)
class SavedReportAdmin(admin.ModelAdmin):
    list_display = ("title", "report_type", "session_key", "created_at", "updated_at")
    list_filter = ("report_type",)
    search_fields = ("title", "session_key")
    readonly_fields = ("token", "created_at", "updated_at")


@admin.register(AIQueryLog)
class AIQueryLogAdmin(admin.ModelAdmin):
    list_display = ("question", "country", "goal", "status", "model_name", "latency_ms", "created_at")
    list_filter = ("status",)
    search_fields = ("question", "answer")
    readonly_fields = tuple(field.name for field in AIQueryLog._meta.fields)

    def has_add_permission(self, request):
        return False