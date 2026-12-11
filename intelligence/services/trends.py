"""Transparent statistics for indicator time series.

Everything here is deterministic and unit-aware only through the indicator's
declared direction.  Missing years are not interpolated; a change is computed
between two years that actually have observations, and the years used are
returned with the result.
"""

from __future__ import annotations

import math

import numpy as np


def points_from_rows(rows):
    points = []
    for row in rows:
        if isinstance(row, dict):
            year, value = row.get("year"), row.get("value")
        else:
            year, value = getattr(row, "year", None), getattr(row, "value", None)
        if year is None or value is None:
            continue
        try:
            year, value = int(year), float(value)
        except (TypeError, ValueError):
            continue
        if math.isfinite(value):
            points.append({"year": year, "value": value})
    # One observation per year; callers should already have selected a source,
    # but if two rows survive, the later year wins deterministically.
    by_year = {}
    for point in points:
        by_year[point["year"]] = point["value"]
    return [{"year": year, "value": by_year[year]} for year in sorted(by_year)]


def value_at_or_before(points, year):
    candidates = [point for point in points if point["year"] <= year]
    return candidates[-1] if candidates else None


def exact_value(points, year):
    for point in points:
        if point["year"] == year:
            return point
    return None


def linear_regression(points):
    if len(points) < 2:
        return None
    x = np.array([point["year"] for point in points], dtype=float)
    y = np.array([point["value"] for point in points], dtype=float)
    n = len(points)
    x_mean, y_mean = x.mean(), y.mean()
    sxx = float(((x - x_mean) ** 2).sum())
    if sxx == 0:
        return None
    slope = float(((x - x_mean) * (y - y_mean)).sum() / sxx)
    intercept = float(y_mean - slope * x_mean)
    predicted = slope * x + intercept
    residuals = y - predicted
    ss_res = float((residuals ** 2).sum())
    ss_tot = float(((y - y_mean) ** 2).sum())
    r_squared = 1 - ss_res / ss_tot if ss_tot else None
    residual_std = math.sqrt(ss_res / max(1, n - 2))
    return {
        "slope": slope,
        "intercept": intercept,
        "r_squared": r_squared,
        "n": n,
        "residual_std": residual_std,
        "x_mean": x_mean,
        "sxx": sxx,
        "predicted": predicted,
    }


def moving_average(points, window=3):
    if len(points) < window:
        return []
    values = [point["value"] for point in points]
    result = []
    for index in range(window - 1, len(values)):
        chunk = values[index - window + 1:index + 1]
        result.append({
            "year": points[index]["year"],
            "value": sum(chunk) / window,
        })
    return result


def breakpoint(points):
    """Single structural break by least-squares split, for sufficiently long series.

    This is a descriptive split, not a causal test.  It is only offered for
    series with at least eight observations and at least three observations on
    each side.
    """
    if len(points) < 8:
        return None
    best = None
    for index in range(3, len(points) - 3):
        left = points[:index]
        right = points[index:]
        left_fit = linear_regression(left)
        right_fit = linear_regression(right)
        if not left_fit or not right_fit:
            continue
        left_res = sum((point["value"] - (left_fit["slope"] * point["year"] + left_fit["intercept"])) ** 2
                       for point in left)
        right_res = sum((point["value"] - (right_fit["slope"] * point["year"] + right_fit["intercept"])) ** 2
                        for point in right)
        score = left_res + right_res
        if best is None or score < best["score"]:
            best = {
                "score": score,
                "year": right[0]["year"],
                "before_slope": left_fit["slope"],
                "after_slope": right_fit["slope"],
                "before_years": [left[0]["year"], left[-1]["year"]],
                "after_years": [right[0]["year"], right[-1]["year"]],
            }
    if not best:
        return None
    return {
        "year": best["year"],
        "before_slope": round(best["before_slope"], 3),
        "after_slope": round(best["after_slope"], 3),
        "before_years": best["before_years"],
        "after_years": best["after_years"],
    }


def series_statistics(points):
    points = points_from_rows(points)
    if not points:
        return {
            "points": [], "first": None, "last": None, "n": 0,
            "change": None, "change_5y": None, "change_10y": None,
            "change_since_2000": None, "change_since_2015": None,
            "cagr": None, "volatility": None, "trend": "unavailable",
            "moving_average": [], "breakpoint": None, "regression": None,
        }
    first, last = points[0], points[-1]
    change = last["value"] - first["value"]
    five = value_at_or_before(points, last["year"] - 5)
    ten = value_at_or_before(points, last["year"] - 10)
    since_2000 = exact_value(points, 2000)
    since_2015 = exact_value(points, 2015)
    cagr = None
    if first["value"] > 0 and last["value"] > 0 and last["year"] > first["year"]:
        cagr = (last["value"] / first["value"]) ** (1 / (last["year"] - first["year"])) - 1
    yoy = []
    for previous, current in zip(points, points[1:]):
        if previous["value"]:
            yoy.append((current["value"] - previous["value"]) / abs(previous["value"]))
    volatility = float(np.std(yoy)) if len(yoy) >= 2 else None
    regression = linear_regression(points)
    slope = regression["slope"] if regression else 0
    trend = "flat"
    if slope > 0.01:
        trend = "up"
    elif slope < -0.01:
        trend = "down"
    return {
        "points": points,
        "first": first,
        "last": last,
        "n": len(points),
        "change": change,
        "change_5y": (last["value"] - five["value"]) if five else None,
        "change_5y_years": [five["year"], last["year"]] if five else None,
        "change_10y": (last["value"] - ten["value"]) if ten else None,
        "change_10y_years": [ten["year"], last["year"]] if ten else None,
        "change_since_2000": (last["value"] - since_2000["value"]) if since_2000 else None,
        "change_since_2015": (last["value"] - since_2015["value"]) if since_2015 else None,
        "cagr": cagr,
        "volatility": volatility,
        "trend": trend,
        "slope_per_year": slope,
        "moving_average": moving_average(points),
        "breakpoint": breakpoint(points),
        "regression": {
            "slope": regression["slope"],
            "r_squared": regression["r_squared"],
            "n": regression["n"],
            "residual_std": regression["residual_std"],
        } if regression else None,
    }


def _normal_cdf(value):
    return 0.5 * (1 + math.erf(value / math.sqrt(2)))


def forecast_linear(points, target_year=2030, scenario="current", target_value=None):
    points = points_from_rows(points)
    regression = linear_regression(points)
    if not points or not regression:
        return None
    last = points[-1]
    horizon = target_year - last["year"]
    if horizon <= 0:
        return None
    slope = regression["slope"]
    if scenario == "faster":
        slope *= 1.5
    elif scenario == "slower":
        slope *= 0.5
    elif scenario == "policy" and target_value is not None:
        slope = (target_value - last["value"]) / horizon
    elif scenario == "shock":
        # A one-off level shock, not a permanent trend change.
        slope = regression["slope"]
    prediction = last["value"] + slope * horizon
    if scenario == "shock":
        prediction -= 1.5 * regression["residual_std"]
    se = regression["residual_std"] * math.sqrt(
        1 + 1 / regression["n"] + ((target_year - regression["x_mean"]) ** 2) / regression["sxx"]
    )
    return {
        "model": "linear",
        "scenario": scenario,
        "target_year": target_year,
        "predicted_value": prediction,
        "lower_bound": prediction - 1.96 * se,
        "upper_bound": prediction + 1.96 * se,
        "slope_per_year": slope,
        "r_squared": regression["r_squared"],
        "n": regression["n"],
        "residual_std": regression["residual_std"],
        "last_year": last["year"],
        "last_value": last["value"],
        "method_notes": ("Ordinary least squares on the available observations. "
                         "The interval is an approximate 95% prediction interval "
                         "and assumes independent errors."),
    }


def forecast_cagr(points, target_year=2030, scenario="current"):
    points = points_from_rows(points)
    if len(points) < 3:
        return None
    first, last = points[0], points[-1]
    if first["value"] <= 0 or last["value"] <= 0 or last["year"] <= first["year"]:
        return None
    growth = (last["value"] / first["value"]) ** (1 / (last["year"] - first["year"])) - 1
    if scenario == "faster":
        growth *= 1.25
    elif scenario == "slower":
        growth *= 0.5
    horizon = target_year - last["year"]
    if horizon <= 0:
        return None
    prediction = last["value"] * (1 + growth) ** horizon
    return {
        "model": "cagr",
        "scenario": scenario,
        "target_year": target_year,
        "predicted_value": prediction,
        "lower_bound": None,
        "upper_bound": None,
        "growth_rate": growth,
        "n": len(points),
        "last_year": last["year"],
        "last_value": last["value"],
        "method_notes": "Compound annual growth extrapolation between the first and last observations.",
    }


def forecast_holt(points, target_year=2030, alpha=0.4, beta=0.2, scenario="current"):
    points = points_from_rows(points)
    if len(points) < 4:
        return None
    values = [point["value"] for point in points]
    level = values[0]
    trend = values[1] - values[0]
    for value in values[1:]:
        previous_level = level
        level = alpha * value + (1 - alpha) * (level + trend)
        trend = beta * (level - previous_level) + (1 - beta) * trend
    horizon = target_year - points[-1]["year"]
    if horizon <= 0:
        return None
    if scenario == "faster":
        trend *= 1.5
    elif scenario == "slower":
        trend *= 0.5
    prediction = level + trend * horizon
    residuals = []
    level = values[0]
    trend = values[1] - values[0]
    for value in values[1:]:
        residuals.append(value - (level + trend))
        previous_level = level
        level = alpha * value + (1 - alpha) * (level + trend)
        trend = beta * (level - previous_level) + (1 - beta) * trend
    sd = float(np.std(residuals)) if len(residuals) > 1 else 0
    return {
        "model": "holt",
        "scenario": scenario,
        "target_year": target_year,
        "predicted_value": prediction,
        "lower_bound": prediction - 1.96 * sd * math.sqrt(horizon),
        "upper_bound": prediction + 1.96 * sd * math.sqrt(horizon),
        "n": len(points),
        "last_year": points[-1]["year"],
        "last_value": points[-1]["value"],
        "residual_std": sd,
        "method_notes": "Holt's linear exponential smoothing with fixed alpha and beta.",
    }


def forecast_ar1(points, target_year=2030, scenario="current"):
    points = points_from_rows(points)
    if len(points) < 6:
        return None
    values = np.array([point["value"] for point in points], dtype=float)
    x = values[:-1]
    y = values[1:]
    design = np.column_stack([np.ones(len(x)), x])
    try:
        coefficients, *_ = np.linalg.lstsq(design, y, rcond=None)
    except np.linalg.LinAlgError:
        return None
    intercept, phi = coefficients
    if abs(phi) >= 1:
        return None
    horizon = target_year - points[-1]["year"]
    if horizon <= 0:
        return None
    value = values[-1]
    for _ in range(horizon):
        value = intercept + phi * value
    if scenario == "faster":
        value = values[-1] + (value - values[-1]) * 1.5
    elif scenario == "slower":
        value = values[-1] + (value - values[-1]) * 0.5
    return {
        "model": "ar1",
        "scenario": scenario,
        "target_year": target_year,
        "predicted_value": float(value),
        "lower_bound": None,
        "upper_bound": None,
        "phi": float(phi),
        "n": len(points),
        "last_year": points[-1]["year"],
        "last_value": float(values[-1]),
        "method_notes": "First-order autoregression on consecutive observations.",
    }


def select_forecast(points, target_year=2030, scenario="current", target_value=None):
    points = points_from_rows(points)
    if len(points) < 5:
        return {
            "status": "insufficient_data",
            "reason": f"Only {len(points)} observations are available; at least 5 are required for a transparent projection.",
            "points": points,
        }
    span = points[-1]["year"] - points[0]["year"]
    if span < 4:
        return {
            "status": "insufficient_data",
            "reason": "The observations span fewer than four years.",
            "points": points,
        }
    linear = forecast_linear(points, target_year, scenario, target_value)
    holt = forecast_holt(points, target_year, scenario=scenario)
    ar1 = forecast_ar1(points, target_year, scenario)
    cagr = forecast_cagr(points, target_year, scenario)
    candidates = [candidate for candidate in (linear, holt, ar1, cagr) if candidate]
    if not candidates:
        return {"status": "insufficient_data", "reason": "No model could be fitted.", "points": points}
    # Prefer the linear trend for comparability and explainability; offer the
    # others as sensitivity checks.  A high R² AR(1) is shown as an alternative.
    primary = linear or candidates[0]
    return {
        "status": "ok",
        "primary": primary,
        "alternatives": [candidate for candidate in candidates if candidate is not primary][:3],
        "points": points,
        "target_year": target_year,
        "scenario": scenario,
    }


def target_assessment(points, *, target_value, target_year, direction="higher", baseline_year=2015):
    points = points_from_rows(points)
    if not points:
        return None
    latest = points[-1]
    baseline = exact_value(points, baseline_year) or value_at_or_before(points, baseline_year)
    forecast = select_forecast(points, target_year)
    result = {
        "latest": latest,
        "baseline": baseline,
        "target_value": target_value,
        "target_year": target_year,
        "direction": direction,
        "distance_to_target": None,
        "historical_annual_change": None,
        "required_annual_change": None,
        "years_remaining": max(0, target_year - latest["year"]),
        "projection": forecast,
        "probability": None,
        "status": "insufficient_data",
        "oriented_historical_rate": None,
        "oriented_required_rate": None,
    }
    if target_value is None:
        result["status"] = "no_target"
        return result
    remaining = max(1, target_year - latest["year"])
    if direction == "lower":
        distance = latest["value"] - target_value
        oriented_required = (latest["value"] - target_value) / remaining
        oriented_historical = None
        if baseline and latest["year"] > baseline["year"]:
            oriented_historical = (baseline["value"] - latest["value"]) / (latest["year"] - baseline["year"])
    else:
        distance = target_value - latest["value"]
        oriented_required = (target_value - latest["value"]) / remaining
        oriented_historical = None
        if baseline and latest["year"] > baseline["year"]:
            oriented_historical = (latest["value"] - baseline["value"]) / (latest["year"] - baseline["year"])
    result.update({
        "distance_to_target": distance,
        "oriented_required_rate": oriented_required,
        "oriented_historical_rate": oriented_historical,
        "required_annual_change": oriented_required,
        "historical_annual_change": oriented_historical,
    })
    if distance <= 0:
        result["status"] = "achieved"
        result["probability"] = 1.0
        return result
    if forecast.get("status") != "ok":
        result["status"] = "insufficient_data"
        return result
    primary = forecast["primary"]
    projection = primary["predicted_value"]
    result["projected_value"] = projection
    if primary.get("lower_bound") is not None and primary.get("upper_bound") is not None:
        sd = (primary["upper_bound"] - primary["lower_bound"]) / (2 * 1.96)
        if sd > 0:
            z = (target_value - projection) / sd
            if direction == "lower":
                probability = _normal_cdf(z)  # P(projection <= target)
            else:
                probability = 1 - _normal_cdf(z)  # P(projection >= target)
            result["probability"] = max(0.0, min(1.0, probability))
    projection_meets = projection <= target_value if direction == "lower" else projection >= target_value
    result["status"] = "on_track" if projection_meets else "off_track"
    if result["probability"] is None:
        result["probability_note"] = "A probability is not shown because the model's uncertainty could not be estimated reliably."
    return result


def pearson(x_values, y_values):
    pairs = [(float(x), float(y)) for x, y in zip(x_values, y_values)
             if x is not None and y is not None and math.isfinite(float(x)) and math.isfinite(float(y))]
    if len(pairs) < 3:
        return None
    x = np.array([pair[0] for pair in pairs])
    y = np.array([pair[1] for pair in pairs])
    if x.std() == 0 or y.std() == 0:
        return None
    r = float(np.corrcoef(x, y)[0, 1])
    n = len(pairs)
    if abs(r) >= 1:
        p_value = 0.0
    else:
        t_stat = r * math.sqrt((n - 2) / max(1e-12, 1 - r * r))
        # Two-sided p-value using the normal approximation; adequate for the
        # descriptive sample sizes shown here.
        p_value = 2 * (1 - _normal_cdf(abs(t_stat)))
    return {"r": r, "n": n, "p_value": p_value}


def ols(x_values, y_values):
    pairs = [(float(x), float(y)) for x, y in zip(x_values, y_values)
             if x is not None and y is not None and math.isfinite(float(x)) and math.isfinite(float(y))]
    if len(pairs) < 3:
        return None
    x = np.array([pair[0] for pair in pairs])
    y = np.array([pair[1] for pair in pairs])
    design = np.column_stack([np.ones(len(x)), x])
    coefficients, *_ = np.linalg.lstsq(design, y, rcond=None)
    intercept, slope = coefficients
    predicted = intercept + slope * x
    ss_res = float(((y - predicted) ** 2).sum())
    ss_tot = float(((y - y.mean()) ** 2).sum())
    r_squared = 1 - ss_res / ss_tot if ss_tot else None
    correlation = pearson(x, y)
    return {
        "intercept": float(intercept),
        "slope": float(slope),
        "r_squared": r_squared,
        "r": correlation["r"] if correlation else None,
        "p_value": correlation["p_value"] if correlation else None,
        "n": len(pairs),
        "points": [{"x": xv, "y": yv} for xv, yv in pairs],
    }