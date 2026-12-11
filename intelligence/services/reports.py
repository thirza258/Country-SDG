"""Report builder for the eight supported report types.

Reports are stored as a small configuration, not a frozen copy of the data, so
a saved report reflects the latest validated observations when reopened.  The
page always includes methodology, limitations and a bibliography; exports
flatten the same sections.
"""

from __future__ import annotations

import datetime as dt
from statistics import median

from django.db.models import Count, Max

from ..models import DataSource, Indicator, Observation, SavedReport
from . import catalog, compare, countries, goals, groups, observations, progress, relationships

REPORT_TYPES = dict(SavedReport.REPORT_TYPES)


def _stat(label, value, note=""):
    return {"label": label, "value": value, "note": note}


def _table(headers, rows):
    return {"headers": headers, "rows": rows}


def _bibliography():
    rows = []
    seen = set()
    for source in catalog.all_sources():
        if source.key not in seen:
            seen.add(source.key)
            rows.append({
                "organization": source.organization,
                "dataset": source.dataset_name,
                "url": source.url,
                "license": source.license,
                "attribution": source.attribution,
            })
    return rows


def _methodology_section():
    return {
        "heading": "Methodology",
        "paragraphs": [
            "The SDG Index and goal scores are published SDSN figures. They are not recalculated by this platform. "
            "The 2023 report edition and the 2000–2022 index series are separate vintages and are never spliced into one series.",
            "Indicator observations retain their source, unit, observation year, estimation status and retrieval metadata. "
            "Selected values come from each indicator's declared primary source; secondary sources are retained but not averaged in.",
            "Missing values are absent, not zero. Rankings and means are calculated only over countries with an observation. "
            "Regional and income-group averages on this platform are unweighted country means unless explicitly labelled otherwise.",
            "Projections are platform calculations from transparent trend models. They are labelled separately from observations "
            "and are never presented as official UN targets.",
        ],
    }


def _limitations_section():
    return {
        "heading": "Data limitations",
        "paragraphs": [
            "Coverage differs by indicator and country. Some series are observed annually, some every few years, and some are modelled or estimated by international agencies.",
            "Different organisations use different definitions, units and vintages. The platform keeps those systems distinguishable; it does not force them into one composite.",
            "Cross-country relationships are descriptive associations. Correlation does not establish causation.",
            "The research library links to official publishers; summaries are indicative and the original report remains authoritative.",
        ],
    }


def _report_bibliography_section():
    return {
        "heading": "Source bibliography",
        "table": _table(
            ["Organisation", "Dataset", "Licence / attribution"],
            [[row["organization"], row["dataset"], row["license"] or row["attribution"]]
             for row in _bibliography()],
        ),
    }


def _country_sections(country):
    profile = countries.build_profile(country)
    sdg = profile["sdg"]
    brief = profile["brief"]
    snapshot = sdg["snapshot"] if sdg else {}
    stats = [
        _stat("SDG Index", snapshot.get("score"), snapshot.get("label", "")),
        _stat("Global rank", snapshot.get("rank"), f"of {snapshot.get('of')} countries" if snapshot else ""),
        _stat("Region", country.region, country.subregion),
        _stat("Income group", country.income_group, f"World Bank classification, {country.income_group_year or ''}"),
        _stat("Population", country.population, country.population_year),
        _stat("Latest data update", profile["overview"]["latest_update"]),
    ]
    summary = {
        "heading": "Executive summary",
        "paragraphs": [row["text"] for row in brief],
    }
    sdg_table = None
    if sdg:
        sdg_table = _table(
            ["Goal", "Score", "Global rank", "Change since 2015"],
            [[f"{goal['number']}. {goal['title']}", goal["score"], goal["rank"],
              goal["change_since_baseline"]] for goal in sdg["goals"] if goal["assessed"]],
        )
    sections = [
        {"heading": "Key statistics", "stats": stats},
        summary,
        {
            "heading": "SDG performance",
            "paragraphs": [
                f"{country.name} is assessed on {sdg['goals_assessed']} of 17 goals in the 2023 report."
                if sdg else "No SDSN report profile is available for this country.",
            ],
            "table": sdg_table,
            "bars": [
                {"label": f"Goal {goal['number']}", "value": goal["score"],
                 "width": goal["score"]}
                for goal in (sdg["goals"] if sdg else []) if goal["assessed"]
            ],
        },
    ]
    for theme in profile["themes"].values():
        rows = []
        for entry in theme["indicators"]:
            if not entry["latest"]:
                continue
            rows.append([
                entry["indicator"].code,
                entry["indicator"].name,
                entry["latest"]["value"],
                entry["latest"]["unit"],
                entry["latest"]["year"],
                entry["latest"]["status"],
                entry["trend_label"],
            ])
            if len(rows) == 12:
                break
        sections.append({
            "heading": theme["label"],
            "paragraphs": [
                f"{theme['with_data']} of {theme['total']} indicators have a loaded observation; "
                f"{theme['recent']} have an observation in the last five years."
            ],
            "table": _table(["Code", "Indicator", "Latest", "Unit", "Year", "Status", "Trend"], rows) if rows else None,
        })
    if sdg:
        sections.append({
            "heading": "Comparisons",
            "table": _table(
                ["Benchmark", "Value"],
                [
                    ["National SDG Index", sdg["index_latest_score"]],
                    ["Region average", sdg["region_mean"]],
                    ["Global country average", sdg["global_mean"]],
                    ["World aggregate", sdg["world_score"]],
                ],
            ),
        })
    sections.extend([_methodology_section(), _limitations_section(), _report_bibliography_section()])
    return {
        "title": f"{country.name}: country development report",
        "subtitle": f"Generated {dt.date.today().isoformat()} from verified platform data",
        "sections": sections,
    }


def _goal_sections(goal_number):
    detail = goals.goal_detail(goal_number)
    if not detail:
        return {"title": f"Goal {goal_number}", "subtitle": "", "sections": []}
    goal = detail["db_goal"]
    stats = [
        _stat("World score", detail["world_score"], f"{detail['latest_year']}"),
        _stat("Median country score", detail["median"], f"{detail['report_year']} report"),
        _stat("Countries assessed", detail["assessed"]),
        _stat("Targets", len(detail["targets"])),
        _stat("Indicators", len(detail["indicators"])),
        _stat("Indicators with data", detail["indicators_with_data"]),
    ]
    target_rows = [
        [row["target"].code, row["target"].title[:180], row["indicator_count"], row["indicators_with_data"]]
        for row in detail["targets"]
    ]
    country_rows = [
        [row["rank"], row["country"], row["region"], row["score"]]
        for row in detail["leaderboard"][:40]
    ]
    region_rows = [[row["name"], row["mean"]] for row in detail["region_means"]]
    indicator_rows = [
        [row["indicator"].code, row["indicator"].name, row["indicator"].unit,
         row["coverage"]["countries"], row["coverage"]["latest_year"]]
        for row in detail["indicators"]
    ]
    sections = [
        {"heading": "Executive summary", "paragraphs": [
            f"Goal {goal_number} — {goal.title}. {goal.description}",
            f"The world score is {detail['world_score']} in {detail['latest_year']}; "
            f"{detail['assessed']} countries are assessed in the 2023 report.",
        ]},
        {"heading": "Key statistics", "stats": stats},
        {"heading": "Targets", "table": _table(["Target", "Official target", "Indicators", "With data"], target_rows)},
        {"heading": "Country rankings", "table": _table(["Rank", "Country", "Region", "Score"], country_rows)},
        {"heading": "Regional performance", "table": _table(["Region", "Mean score"], region_rows),
         "bars": [{"label": row["name"], "value": row["mean"], "width": max(0, min(100, row["mean"] or 0))}
                  for row in detail["region_means"]]},
        {"heading": "Official indicators and coverage",
         "table": _table(["Code", "Indicator", "Unit", "Countries", "Latest year"], indicator_rows)},
        {"heading": "Related goals", "table": _table(
            ["Goal", "Correlation with this goal"],
            [[f"{row['goal'].number}. {row['goal'].title}", round(row["r"], 3)] for row in detail["related_goals"]],
        )},
        _methodology_section(), _limitations_section(), _report_bibliography_section(),
    ]
    return {"title": f"Goal {goal_number}: {goal.title}", "subtitle": "SDG performance report", "sections": sections}


def _comparison_sections(config):
    data = compare.build_comparison(
        config.get("countries", []),
        dimension=config.get("dimension", "sdg"),
        year=config.get("year", 2023),
        normalise=config.get("normalise", "raw"),
    )
    rows = []
    for row in data["rows"]:
        rows.append([row["label"]] + [value.get("display") for value in row["values"]] + [row["unit"]])
    sections = [
        {"heading": "Comparison summary", "paragraphs": [
            f"Compared {', '.join(country.name for country in data['countries'])} on "
            f"{data['dimension_label']} for {data['year']}.",
            data["normalisation_note"],
        ]},
        {"heading": "Comparison table", "table": _table(
            ["Measure"] + [country.name for country in data["countries"]] + ["Unit"], rows
        )},
    ]
    if data.get("time_series"):
        sections.append({"heading": "Historical comparison", "paragraphs": [
            f"Time series for {data['time_series']['label']} ({data['time_series']['unit']})."
        ]})
    sections.extend([_methodology_section(), _limitations_section(), _report_bibliography_section()])
    return {
        "title": "Country comparison report",
        "subtitle": f"{data['dimension_label']}, {data['year']}",
        "sections": sections,
    }


def _group_sections(region=None, income_group=None):
    profile = groups.build_group_profile(region=region, income_group=income_group)
    if not profile:
        return {"title": "Group report", "subtitle": "", "sections": []}
    stats = [
        _stat("Countries", profile["country_count"]),
        _stat("Mean SDG Index", round(sum(row["score"] for row in profile["country_rows"] if row["score"] is not None) / max(1, sum(1 for row in profile["country_rows"] if row["score"] is not None)), 1)),
        _stat("Data coverage", f"{profile['coverage']['pct']}%"),
        _stat("Latest observation", profile["latest_year"]),
    ]
    sections = [
        {"heading": "Executive summary", "paragraphs": [profile["membership_note"]]},
        {"heading": "Key statistics", "stats": stats},
        {"heading": "Countries", "table": _table(
            ["Country", "SDG Index", "Global rank"],
            [[row["country"].name, row["score"], row["rank"]] for row in profile["country_rows"]],
        )},
        {"heading": "Goal averages", "table": _table(
            ["Goal", "Mean", "Median", "Min", "Max", "Countries"],
            [[f"{row['goal'].number}. {row['goal'].title}", row["mean"], row["median"],
              row["min"], row["max"], row["countries"]] for row in profile["goal_rows"]],
        ),
         "bars": [{"label": f"Goal {row['goal'].number}", "value": row["mean"],
                   "width": max(0, min(100, row["mean"] or 0))}
                  for row in profile["goal_rows"]]},
        {"heading": "Key indicators", "table": _table(
            ["Indicator", "Unit", "Mean", "Countries"],
            [[row["indicator"].name, row["unit"], row["mean"], row["countries"]]
             for row in profile["indicator_rows"]],
        )},
        _methodology_section(), _limitations_section(), _report_bibliography_section(),
    ]
    return {"title": f"{profile['label']}: development report", "subtitle": profile["membership_note"], "sections": sections}


def _indicator_sections(code):
    detail = goals.indicator_detail(code)
    if not detail:
        return {"title": f"Indicator {code}", "subtitle": "", "sections": []}
    indicator = detail["indicator"]
    stats = [
        _stat("Framework", indicator.framework),
        _stat("Unit", indicator.unit),
        _stat("Latest year", detail["summary"]["latest_year"]),
        _stat("Countries", detail["summary"]["countries"]),
        _stat("Median latest value", detail["summary"]["median"]),
        _stat("Custodian", indicator.custodian_agency),
    ]
    rows = [[row["country"].name, row["value"], row["unit"], row["year"], row["status"]]
            for row in detail["rows"][:100]]
    sections = [
        {"heading": "Definition", "paragraphs": [
            indicator.definition or indicator.name,
            f"Desired direction: {indicator.get_direction_display()}. Frequency: {indicator.frequency or 'not catalogued'}.",
            f"Official metadata: {indicator.metadata_url}" if indicator.metadata_url else "",
        ]},
        {"heading": "Key statistics", "stats": stats},
        {"heading": "Latest country observations",
         "table": _table(["Country", "Value", "Unit", "Year", "Status"], rows)},
        {"heading": "Regional comparison", "table": _table(
            ["Region", "Mean", "Median", "Countries"],
            [[row["region"], row["mean"], row["median"], row["countries"]] for row in detail["regional"]],
        ),
         "bars": [{"label": row["region"], "value": row["mean"],
                   "width": max(0, min(100, row["mean"] or 0))} for row in detail["regional"]]},
        {"heading": "Data quality", "paragraphs": [
            f"{len(detail['missing'])} countries have no loaded observation.",
            f"{len(detail['conflicts'])} country-year records have more than one source." if detail["conflicts"] else "No conflicting multi-source records were found.",
        ]},
        _methodology_section(), _limitations_section(), _report_bibliography_section(),
    ]
    return {"title": f"{indicator.code}: {indicator.name}", "subtitle": "Indicator analysis report", "sections": sections}


def _progress_sections(country=None):
    if country:
        data = progress.country_progress(country)
        rows = [[row["indicator"].code, row["indicator"].name, row["latest"]["value"],
                 row["target_value"], row["status"], row.get("probability")] for row in data["rows"]]
        headers = ["Indicator", "Name", "Latest", "Target", "Status", "Probability"]
        title = f"{country.name}: 2030 progress report"
    else:
        data = progress.global_progress()
        rows = [[summary["indicator"].code, summary["indicator"].name,
                 summary["statuses"].get("on_track", 0), summary["statuses"].get("off_track", 0),
                 summary["statuses"].get("insufficient_data", 0)] for summary in data["summaries"]]
        headers = ["Indicator", "Name", "On track", "Off track", "Insufficient"]
        title = "Global 2030 progress report"
    sections = [
        {"heading": "Executive summary", "paragraphs": [
            "Projections are platform calculations from transparent trend models. They are not observations and not official UN targets."
        ]},
        {"heading": "Progress table", "table": _table(headers, rows)},
        _methodology_section(), _limitations_section(), _report_bibliography_section(),
    ]
    return {"title": title, "subtitle": "SDG 2030 progress report", "sections": sections}


def _quality_sections():
    coverage = observations.coverage_summary()
    statuses = observations.status_counts()
    sources = observations.source_counts()
    sections = [
        {"heading": "Coverage", "stats": [
            _stat("Indicators", coverage["total_indicators"]),
            _stat("With data", coverage["indicators_with_data"]),
            _stat("Recent (last 5 years)", coverage["indicators_recent"]),
            _stat("Latest observation year", coverage["latest_year"]),
        ]},
        {"heading": "Observation status", "table": _table(
            ["Status", "Count"], [[row["status"], row["count"]] for row in statuses]
        )},
        {"heading": "Source coverage", "table": _table(
            ["Source", "Observations", "Countries", "Indicators"],
            [[row["source__organization"], row["count"], row["countries"], row["indicators"]] for row in sources],
        )},
        _methodology_section(), _limitations_section(), _report_bibliography_section(),
    ]
    return {"title": "Data quality report", "subtitle": "Coverage, provenance and freshness", "sections": sections}


def create_report(report_type, config, session_key=""):
    if report_type not in REPORT_TYPES:
        raise ValueError("Unknown report type")
    config = dict(config or {})
    title = config.get("title") or REPORT_TYPES[report_type]
    if report_type == "country":
        country = catalog.get_country(config.get("country"))
        if not country:
            raise ValueError("Choose a country")
        config["country"] = country.name
        title = f"{country.name}: country development report"
    elif report_type == "goal":
        goal = catalog.get_goal(config.get("goal"))
        if not goal:
            raise ValueError("Choose a goal")
        config["goal"] = goal.number
        title = f"Goal {goal.number}: {goal.title}"
    elif report_type == "comparison":
        selected = compare.resolve_countries(config.get("countries", []))
        if len(selected) < 2:
            raise ValueError("Choose at least two countries")
        config["countries"] = [country.iso3 for country in selected]
        title = "Country comparison report"
    elif report_type == "region":
        if not config.get("region"):
            raise ValueError("Choose a region")
        title = f"{config['region']}: regional development report"
    elif report_type == "indicator":
        indicator = catalog.get_indicator(config.get("indicator"))
        if not indicator:
            raise ValueError("Choose an indicator")
        config["indicator"] = indicator.code
        title = f"{indicator.code}: indicator analysis report"
    elif report_type == "progress":
        country = catalog.get_country(config.get("country")) if config.get("country") else None
        config["country"] = country.name if country else ""
    elif report_type == "quality":
        config = {}
    return SavedReport.objects.create(
        title=title,
        report_type=report_type,
        config=config,
        session_key=session_key or "",
    )


def build_report(saved):
    config = saved.config or {}
    if saved.report_type == "country":
        country = catalog.get_country(config.get("country"))
        return _country_sections(country) if country else None
    if saved.report_type == "goal":
        return _goal_sections(config.get("goal"))
    if saved.report_type == "comparison":
        return _comparison_sections(config)
    if saved.report_type == "region":
        return _group_sections(region=config.get("region"))
    if saved.report_type == "indicator":
        return _indicator_sections(config.get("indicator"))
    if saved.report_type == "progress":
        country = catalog.get_country(config.get("country")) if config.get("country") else None
        return _progress_sections(country)
    if saved.report_type == "quality":
        return _quality_sections()
    return None


def flatten_report(report):
    """Rows for CSV/XLSX exports: one row per section/stat/table row."""
    rows = []
    for section in report.get("sections", []):
        for stat in section.get("stats", []):
            rows.append([section.get("heading"), "statistic", stat.get("label"), stat.get("value"), stat.get("note", "")])
        for paragraph in section.get("paragraphs", []):
            rows.append([section.get("heading"), "paragraph", paragraph, "", ""])
        table = section.get("table")
        if table:
            for row in table.get("rows", []):
                rows.append([section.get("heading"), "table", *row])
    return rows


def report_pdf(saved):
    from .exports import pdf_bytes

    report = build_report(saved)
    if not report:
        return None
    return pdf_bytes(report["title"], report["subtitle"], report["sections"])