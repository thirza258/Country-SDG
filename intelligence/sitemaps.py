"""Discoverable URLs for the expanded intelligence sections."""

from django.contrib.sitemaps import Sitemap
from django.urls import reverse

from .models import Country, Indicator, Observation, SDGTarget
from .services import catalog

STATIC_PAGES = [
    ("overview", 1.0),
    ("countries_index", 0.9),
    ("goals_index", 0.9),
    ("targets_index", 0.8),
    ("indicators_index", 0.9),
    ("comparison", 0.8),
    ("regions_index", 0.8),
    ("income_groups_index", 0.8),
    ("explorer", 0.8),
    ("research_index", 0.7),
    ("documents", 0.6),
    ("report_builder", 0.5),
    ("methodology", 0.8),
    ("sources_page", 0.6),
    ("data_quality", 0.6),
    ("progress_2030", 0.8),
    ("downloads", 0.5),
]

COUNTRY_SECTIONS = [
    "economy", "demographics", "social", "environment",
    "governance", "indicators", "history", "progress", "research",
]


class IntelligenceSitemap(Sitemap):
    limit = 50000

    def items(self):
        items = [(name, None, priority) for name, priority in STATIC_PAGES]
        items.extend(("goal", goal.number, 0.8) for goal in catalog.all_goals())
        items.extend(
            ("target_detail", code, 0.7)
            for code in SDGTarget.objects.values_list("code", flat=True)
        )
        items.extend(
            ("indicator_detail", code, 0.7)
            for code in Indicator.objects.values_list("code", flat=True)
        )
        for country in Country.objects.all():
            for section in COUNTRY_SECTIONS:
                items.append(("country_section", (country.name, section), 0.6))
        return items

    def location(self, item):
        name, value, _ = item
        if value is None:
            return reverse(name)
        if isinstance(value, tuple):
            return reverse(name, args=list(value))
        return reverse(name, args=[value])

    def priority(self, item):
        return item[2]

    def changefreq(self, item):
        name = item[0]
        return "daily" if name == "overview" else "monthly"

    def lastmod(self, item):
        # A single database-wide freshness timestamp would be misleading for
        # static pages, so no lastmod is emitted for this sitemap.
        return None