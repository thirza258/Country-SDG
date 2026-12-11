"""Regional and income-group intelligence.

Group membership comes from the current World Bank classification (recorded
with its effective year on each country row).  Averages are unweighted means
of country values unless explicitly described otherwise; they are not
official World Bank regional aggregates.
"""

from __future__ import annotations

from collections import defaultdict
from statistics import median

from django.db.models import Max

from information import analytics

from ..models import Country, Observation
from ..reference import INCOME_SLUGS, REGION_SLUGS
from . import catalog, observations

SDSN_REGION_AGGREGATES = {
    "East Asia & Pacific": "East and South Asia",
    "Europe & Central Asia": "Eastern Europe and Central Asia",
    "Latin America & Caribbean": "Latin America and the Caribbean",
    "Middle East & North Africa": "Middle East and North Africa",
    "South Asia": "East and South Asia",
    "Sub-Saharan Africa": "Sub-Saharan Africa",
    "North America": "OECD members",
}

KEY_INDICATORS = [
    "NY.GDP.PCAP.PP.CD",
    "SP.DYN.LE00.IN",
    "UNDP.HDI.XD",
    "SE.ADT.LITR.ZS",
    "SH.H2O.BASW.ZS",
    "EG.ELC.ACCS.ZS",
    "EN.GHG.CO2.PC.CE.AR5",
    "EG.FEC.RNEW.ZS",
    "GE.EST",
]


def _dataset_names(countries):
    dataset = analytics.get_dataset()
    names = [country.name for country in countries if country.name in dataset.ranked.index]
    return names


def _goal_averages(names):
    dataset = analytics.get_dataset()
    subset = dataset.ranked.loc[[name for name in names if name in dataset.ranked.index]]
    rows = []
    for goal in catalog.all_goals():
        column = f"goal_{goal.number}_score"
        values = subset[column].dropna().tolist() if column in subset else []
        rows.append({
            "goal": goal,
            "mean": round(sum(values) / len(values), 1) if values else None,
            "median": round(median(values), 1) if values else None,
            "min": round(min(values), 1) if values else None,
            "max": round(max(values), 1) if values else None,
            "countries": len(values),
        })
    return rows


def _historical_series(names, year_end=2022):
    dataset = analytics.get_dataset()
    subset = dataset.index[dataset.index["country"].isin(names)]
    series = []
    for year in sorted(subset["year"].unique()):
        if year > year_end:
            continue
        values = subset.loc[subset["year"] == year, "sdg_index_score"].dropna().tolist()
        if values:
            series.append({"year": int(year), "value": round(sum(values) / len(values), 1), "n": len(values)})
    return series


def _country_rows(countries):
    dataset = analytics.get_dataset()
    rows = []
    for country in countries:
        if country.name not in dataset.ranked.index:
            rows.append({"country": country, "score": None, "rank": None,
                         "profile_url": f"/country/{country.name}/"})
            continue
        row = dataset.ranked.loc[country.name]
        score = row["overall_score"]
        score = None if score is None or (isinstance(score, float) and score != score) else round(float(score), 1)
        rank = row["rank_overall"]
        rank = None if rank is None or (isinstance(rank, float) and rank != rank) else int(rank)
        rows.append({
            "country": country,
            "score": score,
            "rank": rank,
            "profile_url": f"/country/{country.name}/",
        })
    rows.sort(key=lambda row: (row["score"] is None, -(row["score"] or 0)))
    return rows


def _indicator_comparison(countries):
    indicators = [indicator for indicator in catalog.all_indicators() if indicator.code in KEY_INDICATORS]
    result = []
    for indicator in indicators:
        latest = observations.latest_per_country(indicator)
        values = [latest[country.pk].value for country in countries if country.pk in latest]
        result.append({
            "indicator": indicator,
            "countries": len(values),
            "mean": sum(values) / len(values) if values else None,
            "median": median(values) if values else None,
            "min": min(values) if values else None,
            "max": max(values) if values else None,
            "unit": indicator.unit,
            "url": f"/indicator/{indicator.code}/",
        })
    return result


def _coverage(countries):
    total = len(countries) * len(catalog.all_indicators())
    if not total:
        return {"observed": 0, "pct": 0}
    observed = (Observation.objects.filter(country__in=countries)
                .values("country_id", "indicator_id").distinct().count())
    return {"observed": observed, "pct": round(observed / total * 100, 1)}


def build_group_profile(*, region=None, income_group=None):
    if region:
        countries = list(Country.objects.filter(region=region).order_by("name"))
        label = region
        kind = "region"
        slug = REGION_SLUGS.get(region, "")
    elif income_group:
        countries = list(Country.objects.filter(income_group=income_group).order_by("name"))
        label = income_group
        kind = "income"
        slug = INCOME_SLUGS.get(income_group, "")
    else:
        return None
    names = _dataset_names(countries)
    goal_rows = _goal_averages(names)
    country_rows = _country_rows(countries)
    historical = _historical_series(names)
    indicator_rows = _indicator_comparison(countries)
    latest_year = Observation.objects.filter(country__in=countries).aggregate(
        latest=Max("year")
    )["latest"]
    return {
        "kind": kind,
        "label": label,
        "slug": slug,
        "countries": countries,
        "country_rows": country_rows,
        "country_count": len(countries),
        "goal_rows": goal_rows,
        "historical": historical,
        "indicator_rows": indicator_rows,
        "coverage": _coverage(countries),
        "latest_year": latest_year,
        "aggregate_name": SDSN_REGION_AGGREGATES.get(label) if region else None,
        "income_group_year": max((country.income_group_year or 0 for country in countries), default=None),
        "membership_note": (
            "Group membership follows the World Bank classification recorded at seed time. "
            "Classification is not permanent: countries can move between income groups."
            if kind == "income" else
            "Regional groupings follow the World Bank regional classification. They are not "
            "the same as the SDSN report's regional aggregates."
        ),
    }


def group_index():
    regions = []
    for row in catalog.regions():
        countries = list(Country.objects.filter(region=row["name"]))
        rows = _country_rows(countries)
        scores = [item["score"] for item in rows if item["score"] is not None]
        regions.append({
            "name": row["name"],
            "slug": REGION_SLUGS.get(row["name"], ""),
            "count": row["count"],
            "mean": round(sum(scores) / len(scores), 1) if scores else None,
            "best": rows[0] if rows else None,
        })
    regions.sort(key=lambda row: (row["mean"] is None, -(row["mean"] or 0)))
    income = []
    for row in catalog.income_groups():
        countries = list(Country.objects.filter(income_group=row["name"]))
        rows = _country_rows(countries)
        scores = [item["score"] for item in rows if item["score"] is not None]
        income.append({
            "name": row["name"],
            "slug": INCOME_SLUGS.get(row["name"], ""),
            "count": row["count"],
            "mean": round(sum(scores) / len(scores), 1) if scores else None,
        })
    order = ["Low income", "Lower middle income", "Upper middle income", "High income"]
    income.sort(key=lambda row: order.index(row["name"]) if row["name"] in order else 99)
    return {"regions": regions, "income_groups": income}