"""Regression tests for the expanded development intelligence platform."""

from __future__ import annotations

import json
import zipfile
from io import BytesIO
from unittest.mock import patch
from urllib.parse import unquote

from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings

from .models import (
    Country,
    DataSource,
    Indicator,
    Observation,
    SDGGoal,
    SDGTarget,
)
from .services import catalog, compare, countries, goals, observations, trends


class CatalogShapeTests(TestCase):
    def test_framework_is_complete(self):
        self.assertEqual(SDGGoal.objects.count(), 17)
        self.assertEqual(SDGTarget.objects.count(), 169)
        self.assertEqual(Indicator.objects.filter(is_official_sdg=True).count(), 251)
        self.assertEqual(Country.objects.count(), 166)

    def test_sources_and_provenance(self):
        self.assertGreaterEqual(DataSource.objects.count(), 18)
        for key in ("sdsn", "world_bank", "un_sdg", "undp", "who", "unesco_uis"):
            self.assertTrue(DataSource.objects.filter(key=key).exists(), key)
        self.assertGreater(Observation.objects.count(), 200_000)
        # Every observation has a source and a status.
        self.assertFalse(Observation.objects.filter(source__isnull=True).exists())
        self.assertFalse(Observation.objects.filter(status="").exists())

    def test_latest_year_and_coverage(self):
        counts = catalog.counts()
        self.assertGreaterEqual(counts["latest_year"], 2022)
        self.assertEqual(counts["countries"], 166)
        self.assertGreater(counts["recent_indicators"], 0)

    def test_sdsn_editions_are_separate_indicators(self):
        self.assertTrue(Indicator.objects.filter(code="SDSN.INDEX").exists())
        self.assertTrue(Indicator.objects.filter(code="SDSN.INDEX.2023").exists())
        self.assertFalse(
            Observation.objects.filter(indicator__code="SDSN.INDEX", year=2023).exists()
        )


class MissingDataTests(TestCase):
    def test_missing_goal_series_has_no_zero_rows(self):
        burundi = Country.objects.get(iso3="BDI")
        qatar = Country.objects.get(iso3="QAT")
        austria = Country.objects.get(iso3="AUT")
        goal_1 = Indicator.objects.get(code="SDSN.GOAL.01")
        goal_13 = Indicator.objects.get(code="SDSN.GOAL.13")
        goal_14 = Indicator.objects.get(code="SDSN.GOAL.14")
        # Genuine zeros are preserved.
        self.assertTrue(Observation.objects.filter(country=burundi, indicator=goal_1, value=0).exists())
        self.assertTrue(Observation.objects.filter(country=qatar, indicator=goal_13, value=0).exists())
        # Not assessed is absent, not zero.
        self.assertFalse(Observation.objects.filter(country=austria, indicator=goal_14).exists())

    def test_units_are_retained(self):
        indicator = Indicator.objects.get(code="NY.GDP.MKTP.CD")
        row = Observation.objects.filter(indicator=indicator).first()
        self.assertIsNotNone(row)
        self.assertIn("US$", row.unit)

    def test_estimation_status_is_retained(self):
        indicator = Indicator.objects.get(code="SH.STA.MMRT")
        row = Observation.objects.filter(indicator=indicator).first()
        if row:
            self.assertIn(row.status, {"estimated", "modelled"})
            self.assertTrue(row.is_estimated)


class ServiceTests(TestCase):
    def test_country_profile_has_all_themes(self):
        country = Country.objects.get(iso3="IDN")
        profile = countries.build_profile(country)
        for key in ("economy", "demographics", "social", "environment", "governance"):
            self.assertIn(key, profile["themes"])
            self.assertGreater(profile["themes"][key]["total"], 0)
        self.assertEqual(profile["country"].iso3, "IDN")
        self.assertTrue(profile["brief"])

    def test_indicator_detail_has_series_and_provenance(self):
        detail = goals.indicator_detail("SH.STA.MMRT")
        self.assertIsNotNone(detail)
        self.assertGreater(len(detail["rows"]), 0)
        self.assertGreater(len(detail["source_rows"]), 0)
        self.assertTrue(detail["metadata_url"])
        self.assertEqual(detail["indicator"].framework, "World Bank WDI")

    def test_comparison_engine(self):
        data = compare.build_comparison(["Indonesia", "Malaysia"], dimension="sdg", year=2023)
        self.assertEqual(len(data["countries"]), 2)
        self.assertEqual(len(data["rows"]), 18)  # overall + 17 goals
        self.assertEqual(len(data["radar"]["labels"]), 17)
        normalised = compare.build_comparison(["Indonesia", "Malaysia"], normalise="percentile")
        for row in normalised["rows"]:
            for value in row["values"]:
                if value["display"] is not None:
                    self.assertGreaterEqual(value["display"], 0)
                    self.assertLessEqual(value["display"], 100)

    def test_trend_math_rejects_sparse_series(self):
        sparse = [{"year": 2015, "value": 1}, {"year": 2020, "value": 2}]
        self.assertEqual(trends.select_forecast(sparse)["status"], "insufficient_data")
        full = [{"year": 2000 + index, "value": 10 + index * 0.5} for index in range(20)]
        forecast = trends.select_forecast(full, target_year=2030)
        self.assertEqual(forecast["status"], "ok")
        self.assertGreater(forecast["primary"]["predicted_value"], full[-1]["value"])

    def test_forecast_is_not_an_observation(self):
        indicator = Indicator.objects.get(code="SDSN.INDEX")
        country = Country.objects.get(iso3="IDN")
        points = observations.series(indicator, country=country)
        projected = trends.select_forecast(points, target_year=2030, target_value=100)
        self.assertEqual(projected["status"], "ok")
        projected_value = projected["primary"]["predicted_value"]
        self.assertFalse(
            Observation.objects.filter(
                indicator=indicator, country=country, year=2030, value=projected_value
            ).exists()
        )


@override_settings(SECURE_SSL_REDIRECT=False)
class PageTests(TestCase):
    def test_every_new_page_renders(self):
        paths = [
            "/overview/", "/countries/", "/country/Indonesia/economy/",
            "/country/Indonesia/demographics/", "/country/Indonesia/social/",
            "/country/Indonesia/environment/", "/country/Indonesia/governance/",
            "/country/Indonesia/indicators/", "/country/Indonesia/history/",
            "/country/Indonesia/research/", "/country/Indonesia/progress/",
            "/goals/", "/targets/", "/target/6.1/", "/indicators/", "/indicator/3.1.1/",
            "/compare/", "/regions/", "/region/east-asia-pacific/", "/income-groups/",
            "/income-group/high-income/", "/explorer/", "/research/", "/research/assistant/",
            "/research/relationships/", "/research/documents/", "/reports/", "/2030/",
            "/methodology/", "/sources/", "/data-quality/", "/downloads/",
            "/search/?q=Indonesia+poverty", "/sitemap-intelligence.xml",
        ]
        for path in paths:
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200, path)
                self.assertNotIn(b"Traceback", response.content)

    def test_search_contract(self):
        response = self.client.get("/search/", {"q": "south korea"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(unquote(response["Location"]), "/country/Korea, Rep./")
        self.assertEqual(self.client.get("/search/", {"q": "Atlantis"}).status_code, 404)
        response = self.client.get("/search/", {"q": "Indonesia poverty"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Indonesia")

    def test_country_section_rejects_unknown(self):
        self.assertEqual(self.client.get("/country/Atlantis/economy/").status_code, 404)
        self.assertEqual(self.client.get("/country/Indonesia/not-a-section/").status_code, 404)

    def test_explorer_exports(self):
        base = "/explorer/export/?indicator=3.1.1"
        csv_response = self.client.get(base + "&format=csv")
        self.assertEqual(csv_response.status_code, 200)
        self.assertTrue(csv_response["Content-Type"].startswith("text/csv"))
        xlsx_response = self.client.get(base + "&format=xlsx")
        self.assertEqual(xlsx_response.status_code, 200)
        with zipfile.ZipFile(BytesIO(xlsx_response.content)) as archive:
            self.assertIn("xl/workbook.xml", archive.namelist())
        pdf_response = self.client.get(base + "&format=pdf")
        self.assertTrue(pdf_response.content.startswith(b"%PDF"))
        json_response = self.client.get(base + "&format=json")
        self.assertEqual(json_response.status_code, 200)
        self.assertIn("rows", json_response.json())

    def test_reports_round_trip(self):
        response = self.client.post("/reports/create/", {
            "report_type": "country", "country": "IDN",
        })
        self.assertEqual(response.status_code, 302)
        token = response["Location"].strip("/").split("/")[-1]
        detail = self.client.get(f"/reports/{token}/")
        self.assertEqual(detail.status_code, 200)
        for fmt, marker in (("csv", b"Section"), ("json", b'"sections"'), ("pdf", b"%PDF")):
            export = self.client.get(f"/reports/{token}/export/{fmt}/")
            self.assertEqual(export.status_code, 200, fmt)
            self.assertIn(marker, export.content)


@override_settings(SECURE_SSL_REDIRECT=False)
class ApiTests(TestCase):
    def test_api_endpoints(self):
        for path in [
            "/api/v1/", "/api/v1/countries/?page_size=5", "/api/v1/countries/IDN/",
            "/api/v1/countries/IDN/economy/", "/api/v1/goals/", "/api/v1/goals/3/targets/",
            "/api/v1/targets/6.1/", "/api/v1/indicators/?page_size=5",
            "/api/v1/indicators/3.1.1/", "/api/v1/indicators/3.1.1/observations/?country=IDN",
            "/api/v1/comparisons/?countries=IDN,MYS", "/api/v1/regions/",
            "/api/v1/data-sources/", "/api/v1/data-quality/", "/api/v1/search/?q=poverty",
        ]:
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200, path)
                self.assertEqual(response["Access-Control-Allow-Origin"], "*")

    def test_api_missing_is_not_zero(self):
        payload = self.client.get("/api/v1/indicators/3.1.1/observations/?country=AUT&page_size=5").json()
        self.assertIn("results", payload)
        for row in payload["results"]:
            self.assertIsNotNone(row["value"])
            self.assertIn("status", row)

    def test_forecast_api_is_labelled(self):
        response = self.client.get("/api/v1/forecasts/?indicator=SDSN.INDEX&country=IDN")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertIn("scenarios", payload)
        self.assertIn("projection", payload["note"].lower())

    @patch.dict("os.environ", {"OPENROUTER_API_KEY": ""}, clear=False)
    def test_assistant_falls_back_to_evidence(self):
        response = self.client.post(
            "/api/v1/assistant/",
            data=json.dumps({"question": "How is Indonesia doing on poverty?", "country": "IDN"}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertIn("answer", payload)
        self.assertTrue(payload["evidence"])
        self.assertIn("limitations", payload)


class IngestionFailureTests(TestCase):
    def test_failed_source_does_not_break_pages(self):
        from .ingestion import run_ingestion

        before = Observation.objects.count()
        with patch("intelligence.ingestion.WorldBankAdapter.fetch", side_effect=RuntimeError("upstream down")):
            run = run_ingestion("world_bank", triggered_by="test")
        self.assertEqual(run.status, "failed")
        self.assertEqual(Observation.objects.count(), before)
        with override_settings(SECURE_SSL_REDIRECT=False):
            response = self.client.get("/overview/")
        self.assertEqual(response.status_code, 200)