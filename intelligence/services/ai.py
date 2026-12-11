"""Retrieval-grounded research assistant.

The assistant is optional.  Without an OpenRouter key it still answers with a
structured evidence brief assembled from verified observations.  With a key,
the model receives only the retrieved evidence and is required to cite it.
Every numerical token in the answer is checked against the evidence; anything
unmatched is surfaced as a warning rather than silently trusted.
"""

from __future__ import annotations

import logging
import os
import re
import time

from django.core.cache import cache

from information.services import (
    DEFAULT_OPENROUTER_BASE_URL,
    DEFAULT_OPENROUTER_MODEL,
    get_shuffled_free_models,
    is_credit_exhausted_error,
)

from ..models import AIQueryLog, Country, Indicator, ResearchDocument
from . import catalog, observations, trends

logger = logging.getLogger(__name__)

MAX_EVIDENCE = 14


def _detect_country(question):
    lowered = question.casefold()
    best = None
    for country in Country.objects.all().only("name", "official_name", "iso3", "iso2"):
        candidates = [country.name, country.iso3, country.official_name]
        for candidate in candidates:
            if not candidate:
                continue
            if len(candidate) <= 3:
                if re.search(rf"\b{re.escape(candidate.casefold())}\b", lowered):
                    if best is None or len(candidate) > len(best[1]):
                        best = (country, candidate)
            elif re.search(rf"\b{re.escape(candidate.casefold())}\b", lowered):
                if best is None or len(candidate) > len(best[1]):
                    best = (country, candidate)
    return best[0] if best else None


def _detect_goal(question):
    match = re.search(r"\b(?:sdg|goal)\s*(\d{1,2})\b", question, re.IGNORECASE)
    if not match:
        return None
    number = int(match.group(1))
    return catalog.get_goal(number) if 1 <= number <= 17 else None


def _detect_indicators(question, limit=4):
    words = [word for word in re.findall(r"[A-Za-z]{3,}", question)
             if word.casefold() not in {
                 "the", "and", "for", "with", "how", "does", "what", "which", "why",
                 "country", "countries", "indicator", "indicators", "goal", "goals",
                 "sdg", "sdgs", "since", "from", "than", "has", "have", "are", "was",
                 "were", "between", "compare", "comparison", "improved",
             }]
    from django.db.models import Q

    condition = Q()
    for word in words:
        condition |= Q(name__icontains=word) | Q(code__icontains=word)
    if not condition:
        return []
    return list(Indicator.objects.filter(condition).select_related("goal", "target")[:limit])


def _add_evidence(evidence, *, kind, text, source, url="", value=None, year=None):
    if len(evidence) >= MAX_EVIDENCE:
        return
    evidence.append({
        "id": f"E{len(evidence) + 1}",
        "kind": kind,
        "text": text,
        "source": source,
        "url": url,
        "value": value,
        "year": year,
    })


def retrieve(question, *, country=None, goal=None):
    evidence = []
    country = country or _detect_country(question)
    goal = goal or _detect_goal(question)
    indicators = _detect_indicators(question, limit=4)

    if country:
        from information import analytics

        profile = analytics.country_profile(country.name)
        if profile:
            _add_evidence(
                evidence, kind="country", value=profile["snapshot"]["score"],
                year=profile["snapshot"]["year"],
                text=(f"{country.name} scored {profile['snapshot']['score']} / 100 on the "
                      f"{profile['snapshot']['label']} (published SDSN index, not a UN indicator). "
                      f"Global rank {profile['snapshot']['rank']} of {profile['snapshot']['of']}."),
                source="SDSN Sustainable Development Report 2023",
                url=f"/country/{country.name}/",
            )
            assessed = [item for item in profile["goals"] if item["assessed"]]
            if assessed:
                best = max(assessed, key=lambda item: item["score"])
                worst = min(assessed, key=lambda item: item["score"])
                _add_evidence(
                    evidence, kind="goal", value=best["score"], year=profile["snapshot"]["year"],
                    text=f"{country.name}'s highest goal score is Goal {best['number']} "
                         f"({best['title']}) at {best['score']} / 100.",
                    source="SDSN Sustainable Development Report 2023",
                    url=f"/goal/{best['number']}/",
                )
                _add_evidence(
                    evidence, kind="goal", value=worst["score"], year=profile["snapshot"]["year"],
                    text=f"{country.name}'s lowest goal score is Goal {worst['number']} "
                         f"({worst['title']}) at {worst['score']} / 100.",
                    source="SDSN Sustainable Development Report 2023",
                    url=f"/goal/{worst['number']}/",
                )
            if profile.get("index_change_since_baseline") is not None:
                _add_evidence(
                    evidence, kind="trend", value=profile["index_change_since_baseline"],
                    year=profile["index_latest_year"],
                    text=(f"The SDG Index for {country.name} changed {profile['index_change_since_baseline']:+.1f} "
                          f"points between {profile['baseline_year']} and {profile['index_latest_year']}."),
                    source="SDSN SDG Index 2000–2022",
                    url=f"/country/{country.name}/history/",
                )
        if not indicators:
            indicators = [
                indicator for indicator in catalog.indicators_for_theme("social")[:3]
            ]

    if goal:
        from . import goals as goals_service

        detail = goals_service.goal_detail(goal.number)
        if detail:
            _add_evidence(
                evidence, kind="goal", value=detail.get("world_score"), year=detail.get("latest_year"),
                text=(f"Goal {goal.number} ({goal.title}) has a world score of "
                      f"{detail.get('world_score')} / 100 in {detail.get('latest_year')}."),
                source="SDSN SDG Index 2000–2022",
                url=f"/goal/{goal.number}/",
            )
            if detail.get("region_means"):
                top = detail["region_means"][0]
                _add_evidence(
                    evidence, kind="comparison", value=top["mean"], year=detail.get("report_year"),
                    text=f"The highest regional average on Goal {goal.number} is {top['name']} at {top['mean']} / 100.",
                    source="SDSN Sustainable Development Report 2023",
                    url=f"/goal/{goal.number}/",
                )

    for indicator in indicators:
        coverage = observations.indicator_summary(indicator)
        _add_evidence(
            evidence, kind="indicator", value=coverage.get("median"),
            year=coverage.get("latest_year"),
            text=(f"{indicator.code} — {indicator.name}: {coverage['countries']} countries have a "
                  f"loaded observation; the median of the latest country values is "
                  f"{coverage.get('median')} {indicator.unit}. Latest observation year: "
                  f"{coverage.get('latest_year')}. Unit: {indicator.unit or 'not catalogued'}."),
            source=f"{indicator.framework}; {indicator.custodian_agency or 'custodian see source'}",
            url=f"/indicator/{indicator.code}/",
        )
        if country:
            series = observations.series(indicator, country=country)
            stats = trends.series_statistics(series)
            if stats.get("last"):
                _add_evidence(
                    evidence, kind="observation", value=stats["last"]["value"],
                    year=stats["last"]["year"],
                    text=(f"{country.name} — {indicator.code} latest observation: "
                          f"{stats['last']['value']} {indicator.unit or ''} in {stats['last']['year']}. "
                          f"Change since 2015: {stats.get('change_since_2015')}."),
                    source=indicator.source.organization if indicator.source else indicator.framework,
                    url=f"/indicator/{indicator.code}/?country={country.iso3}",
                )
            if indicator.target_value is not None:
                assessment = trends.target_assessment(
                    series, target_value=indicator.target_value,
                    target_year=indicator.target_year or 2030,
                    direction=indicator.direction,
                )
                if assessment:
                    _add_evidence(
                        evidence, kind="projection", value=assessment.get("projected_value"),
                        year=indicator.target_year or 2030,
                        text=(f"Projection for {country.name} on {indicator.code}: "
                              f"{assessment.get('status')}; projected value in "
                              f"{indicator.target_year or 2030} is "
                              f"{assessment.get('projected_value')}. This is a platform projection, "
                              f"not an observation or an official UN target."),
                        source="Platform linear-trend projection",
                        url=f"/2030/",
                    )

    documents = ResearchDocument.objects.filter(
        title__icontains=(goal.title.split()[0] if goal else "")
    )[:2] if goal else ResearchDocument.objects.all()[:2]
    for document in documents:
        _add_evidence(
            evidence, kind="document", text=f"{document.organization}: {document.title}. {document.summary}",
            source=document.organization, url=document.url,
        )

    return {
        "question": question,
        "country": country,
        "goal": goal,
        "indicators": indicators,
        "evidence": evidence,
    }


def _evidence_text(evidence):
    return "\n".join(
        f"[{item['id']}] ({item['kind']}) {item['text']} Source: {item['source']}. URL: {item['url']}"
        for item in evidence
    )


def _fallback_answer(retrieval):
    evidence = retrieval["evidence"]
    country = retrieval["country"]
    goal = retrieval["goal"]
    if not evidence:
        return (
            "Direct answer\n"
            "No matching verified records were found for this question. Try naming a country, "
            "an SDG goal (for example “Goal 6”) or an indicator (for example “maternal mortality”).\n\n"
            "Limitations\n"
            "The assistant only answers from the observations in this platform’s database; it does "
            "not search the open web or invent statistics."
        )
    pieces = ["Direct answer"]
    if country and goal:
        pieces.append(
            f"The retrieved records describe {country.name} and Goal {goal.number}. "
            f"Use the statistics below as the evidence base; the platform does not establish a causal explanation."
        )
    elif country:
        pieces.append(f"The retrieved records describe {country.name}. The headline figures are below.")
    elif goal:
        pieces.append(f"The retrieved records describe Goal {goal.number} ({goal.title}).")
    else:
        pieces.append("The retrieved records most closely related to this question are listed below.")
    pieces.append("\nRelevant statistics")
    for item in evidence[:8]:
        pieces.append(f"- {item['text']} [{item['id']}]")
    pieces.append("\nHistorical context")
    historical = [item for item in evidence if item["kind"] in {"trend", "observation", "projection"}]
    if historical:
        for item in historical[:5]:
            pieces.append(f"- {item['text']} [{item['id']}]")
    else:
        pieces.append("- No historical series was retrieved for this question.")
    pieces.append("\nComparison with benchmarks")
    comparisons = [item for item in evidence if item["kind"] in {"comparison", "goal"}]
    if comparisons:
        for item in comparisons[:4]:
            pieces.append(f"- {item['text']} [{item['id']}]")
    else:
        pieces.append("- No regional or global benchmark was retrieved. Open a country or goal page to compare.")
    pieces.append("\nSources")
    sources = sorted({item["source"] for item in evidence})
    for source in sources:
        pieces.append(f"- {source}")
    pieces.append("\nLimitations and uncertainty")
    pieces.append(
        "- This is an extractive brief assembled from stored observations, not a causal analysis. "
        "Correlation does not establish causation. Missing observations are not zeros. "
        "Projections, where shown, are platform calculations and are labelled separately from historical data."
    )
    return "\n".join(pieces)


SYSTEM_PROMPT = (
    "You are a careful sustainable-development research assistant. Answer only from the "
    "EVIDENCE block. Every numerical claim must be followed by the evidence id in square "
    "brackets, for example 70.2 [E3]. Never invent a statistic, source, year or target. "
    "Use exactly these headings: Direct answer; Relevant statistics; Historical context; "
    "Comparison with benchmarks; Sources; Limitations and uncertainty. State when evidence "
    "is missing or when a figure is a platform projection rather than an observation. "
    "Do not claim causation from a correlation. Keep the answer under 450 words."
)


def _call_model(question, evidence_text):
    api_key = os.getenv("OPENROUTER_API_KEY")
    if not api_key:
        return None, "", "no_api_key"
    try:
        from openai import OpenAI
    except ImportError:
        return None, "", "openai_not_installed"
    base_url = os.getenv("OPENROUTER_BASE_URL") or DEFAULT_OPENROUTER_BASE_URL
    model = os.getenv("OPENROUTER_MODEL") or DEFAULT_OPENROUTER_MODEL
    client = OpenAI(api_key=api_key, base_url=base_url, timeout=15.0)
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"QUESTION: {question}\n\nEVIDENCE:\n{evidence_text}"},
    ]
    models = [model]
    if model in {"free", "shuffle", "openrouter/free"} or ":free" in model:
        models = get_shuffled_free_models()
        if model not in models:
            models.insert(0, model)
    last_error = None
    for candidate in models[:5]:
        try:
            response = client.chat.completions.create(
                model=candidate,
                messages=messages,
                temperature=0.2,
                top_p=0.9,
                max_tokens=900,
            )
            text = (response.choices[0].message.content or "").strip() if response.choices else ""
            if text:
                return text, candidate, "ok"
        except Exception as error:
            last_error = error
            if is_credit_exhausted_error(error):
                for free_model in get_shuffled_free_models(exclude=candidate)[:4]:
                    try:
                        response = client.chat.completions.create(
                            model=free_model, messages=messages, temperature=0.2,
                            top_p=0.9, max_tokens=900,
                        )
                        text = (response.choices[0].message.content or "").strip() if response.choices else ""
                        if text:
                            return text, free_model, "ok"
                    except Exception as fallback_error:
                        last_error = fallback_error
                break
            logger.warning("Assistant model %s failed: %s", candidate, error)
    logger.warning("Assistant unavailable: %s", last_error)
    return None, model, f"model_error: {last_error}"


NUMBER_RE = re.compile(r"(?<![\w.])[-+]?\d+(?:[.,]\d+)?(?![\w.])")


def _numeric_tokens(text):
    values = []
    for match in NUMBER_RE.finditer(text or ""):
        raw = match.group(0).replace(",", "")
        try:
            value = float(raw)
        except ValueError:
            continue
        if 1900 <= value <= 2100 and value == int(value):
            continue  # years are checked as evidence text, not as measurements
        values.append(value)
    return values


def _verify_numbers(answer, evidence):
    evidence_numbers = []
    for item in evidence:
        if item.get("value") is not None:
            try:
                evidence_numbers.append(float(item["value"]))
            except (TypeError, ValueError):
                pass
        evidence_numbers.extend(_numeric_tokens(item["text"]))
    unsupported = []
    for value in _numeric_tokens(answer):
        if not any(abs(value - candidate) <= max(0.05, abs(candidate) * 0.02)
                   for candidate in evidence_numbers):
            unsupported.append(value)
    return sorted(set(unsupported))


def ask(question, *, country=None, goal=None, request=None, use_model=True):
    started = time.monotonic()
    retrieval = retrieve(question, country=country, goal=goal)
    evidence = retrieval["evidence"]
    answer = None
    model_used = ""
    status = "fallback"
    if use_model:
        answer, model_used, status = _call_model(question, _evidence_text(evidence))
    if not answer:
        answer = _fallback_answer(retrieval)
    unsupported = _verify_numbers(answer, evidence) if status == "ok" else []
    sources = sorted({item["source"] for item in evidence})
    result = {
        "answer": answer,
        "status": status,
        "model": model_used,
        "evidence": evidence,
        "sources": sources,
        "unverified_numbers": unsupported,
        "country": retrieval["country"],
        "goal": retrieval["goal"],
        "indicators": retrieval["indicators"],
    }
    try:
        AIQueryLog.objects.create(
            question=question,
            country=retrieval["country"],
            goal=retrieval["goal"],
            answer=answer,
            model_name=model_used,
            sources=evidence,
            context={"evidence_count": len(evidence)},
            status=status,
            latency_ms=int((time.monotonic() - started) * 1000),
        )
    except Exception:
        logger.exception("Could not record AI query log")
    return result