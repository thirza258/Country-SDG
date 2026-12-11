from django.urls import path

from .api import v1
from .views import compare, countries, explorer, goals, overview, reports, research, search

urlpatterns = [
    # Global overview and transparency pages
    path("sitemap-intelligence.xml", overview.intelligence_sitemap, name="intelligence_sitemap"),
    path("overview/", overview.overview, name="overview"),
    path("methodology/", overview.methodology, name="methodology"),
    path("sources/", overview.sources_page, name="sources_page"),
    path("data-quality/", overview.data_quality, name="data_quality"),
    path("2030/", overview.progress_2030, name="progress_2030"),
    path("downloads/", overview.downloads, name="downloads"),
    path("downloads/file/<str:name>/", overview.download_snapshot, name="download_snapshot"),

    # Countries and their profile sections
    path("countries/", countries.countries_index, name="countries_index"),
    path("country/<str:country_name>/<str:section>/", countries.country_section, name="country_section"),

    # SDG framework
    path("goals/", goals.goals_index, name="goals_index"),
    path("targets/", goals.targets_index, name="targets_index"),
    path("target/<str:target_code>/", goals.target_detail, name="target_detail"),
    path("indicators/", goals.indicators_index, name="indicators_index"),
    path("indicator/<str:indicator_code>/", goals.indicator_detail, name="indicator_detail"),

    # Comparison, regions and income groups
    path("compare/", compare.comparison, name="comparison"),
    path("regions/", compare.regions_index, name="regions_index"),
    path("region/<slug:region_slug>/", compare.region_detail, name="region_detail"),
    path("income-groups/", compare.income_index, name="income_groups_index"),
    path("income-group/<slug:group_slug>/", compare.income_detail, name="income_detail"),

    # Data explorer and exports
    path("explorer/", explorer.explorer, name="explorer"),
    path("explorer/export/", explorer.export, name="explorer_export"),

    # Research, assistant, reports
    path("research/", research.research_index, name="research_index"),
    path("research/assistant/", research.assistant, name="assistant"),
    path("research/relationships/", research.relationships_view, name="relationships_view"),
    path("research/documents/", research.documents, name="documents"),
    path("reports/", reports.report_builder, name="report_builder"),
    path("reports/create/", reports.report_create, name="report_create"),
    path("reports/<uuid:token>/", reports.report_detail, name="report_detail"),
    path("reports/<uuid:token>/delete/", reports.report_delete, name="report_delete"),
    path("reports/<uuid:token>/export/<str:fmt>/", reports.report_export, name="report_export"),

    # Search
    path("search/", search.search, name="search"),

    # Public API v1
    path("api/v1/", v1.docs, name="api_v1_docs"),
    path("api/v1/docs/", v1.docs, name="api_v1_docs_slash"),
    path("api/v1/countries/", v1.countries_list, name="api_v1_countries"),
    path("api/v1/countries/<str:identifier>/<str:section>/", v1.country_section, name="api_v1_country_section"),
    path("api/v1/countries/<str:identifier>/", v1.country_detail, name="api_v1_country"),
    path("api/v1/goals/", v1.goals_list, name="api_v1_goals"),
    path("api/v1/goals/<int:number>/targets/", v1.goal_targets, name="api_v1_goal_targets"),
    path("api/v1/goals/<int:number>/", v1.goal_detail, name="api_v1_goal"),
    path("api/v1/targets/<str:target_code>/", v1.target_detail, name="api_v1_target"),
    path("api/v1/indicators/", v1.indicators_list, name="api_v1_indicators"),
    path("api/v1/indicators/<str:code>/observations/", v1.indicator_observations, name="api_v1_indicator_observations"),
    path("api/v1/indicators/<str:code>/", v1.indicator_detail, name="api_v1_indicator"),
    path("api/v1/comparisons/", v1.comparisons, name="api_v1_comparisons"),
    path("api/v1/regions/", v1.regions_list, name="api_v1_regions"),
    path("api/v1/income-groups/", v1.regions_list, name="api_v1_income_groups"),
    path("api/v1/data-sources/", v1.data_sources, name="api_v1_data_sources"),
    path("api/v1/data-quality/", v1.data_quality, name="api_v1_data_quality"),
    path("api/v1/forecasts/", v1.forecasts, name="api_v1_forecasts"),
    path("api/v1/reports/", v1.reports_list, name="api_v1_reports"),
    path("api/v1/search/", v1.search, name="api_v1_search"),
    path("api/v1/assistant/", v1.assistant, name="api_v1_assistant"),
]