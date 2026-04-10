"""
Tools invoked programmatically by agents (metric aggregation, anomalies, sentiment, trends).
"""

from __future__ import annotations

import csv
import re
import statistics
from pathlib import Path
from typing import Any


def _read_metrics_rows(path: Path) -> tuple[list[str], list[dict[str, Any]]]:
    with path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rows = []
        for row in reader:
            clean = {}
            for k, v in row.items():
                if k is None:
                    continue
                key = k.strip()
                if key == "date":
                    clean[key] = v
                else:
                    clean[key] = float(v) if v not in (None, "") else None
            rows.append(clean)
        fieldnames = reader.fieldnames or []
    return list(fieldnames), rows


def aggregate_metrics(metrics_path: Path) -> dict[str, Any]:
    """
    Aggregate key statistics per metric column: mean, latest, delta latest vs baseline (first week mean).
    """
    fieldnames, rows = _read_metrics_rows(metrics_path)
    numeric_cols = [c for c in fieldnames if c != "date"]
    out: dict[str, Any] = {"window_days": len(rows), "metrics": {}}
    mid = max(1, len(rows) // 2)
    baseline_rows = rows[:mid]
    recent_rows = rows[mid:]
    for col in numeric_cols:
        series = [r[col] for r in rows if r.get(col) is not None]
        if not series:
            continue
        base = [r[col] for r in baseline_rows if r.get(col) is not None]
        rec = [r[col] for r in recent_rows if r.get(col) is not None]
        baseline_mean = statistics.mean(base) if base else None
        recent_mean = statistics.mean(rec) if rec else None
        delta_pct = None
        if baseline_mean not in (None, 0) and recent_mean is not None:
            delta_pct = (recent_mean - baseline_mean) / abs(baseline_mean) * 100.0
        out["metrics"][col] = {
            "mean": round(statistics.mean(series), 4),
            "min": round(min(series), 4),
            "max": round(max(series), 4),
            "latest": round(series[-1], 4),
            "baseline_mean": None if baseline_mean is None else round(baseline_mean, 4),
            "recent_mean": None if recent_mean is None else round(recent_mean, 4),
            "delta_recent_vs_baseline_pct": None if delta_pct is None else round(delta_pct, 2),
        }
    return out


def detect_anomalies(metrics_path: Path, z_threshold: float = 2.0) -> dict[str, Any]:
    """
    Flag last-day values that deviate strongly from the series mean (z-score).
    For crash/latency/support, high z is bad; for success/retention, low z is bad.
    """
    _, rows = _read_metrics_rows(metrics_path)
    if not rows:
        return {"anomalies": []}
    numeric_keys = [k for k in rows[0] if k != "date"]
    anomalies: list[dict[str, Any]] = []
    direction_map = {
        "crash_rate_pct": "higher_is_worse",
        "p95_latency_ms": "higher_is_worse",
        "support_tickets": "higher_is_worse",
        "payment_success_pct": "lower_is_worse",
        "retention_d7_pct": "lower_is_worse",
        "funnel_completion_pct": "lower_is_worse",
        "activation_pct": "lower_is_worse",
        "dau": "lower_is_worse",
    }
    for key in numeric_keys:
        series = [float(r[key]) for r in rows if r.get(key) is not None]
        if len(series) < 3:
            continue
        mu = statistics.mean(series)
        sigma = statistics.pstdev(series) or 1e-9
        last = series[-1]
        z = abs(last - mu) / sigma
        if z >= z_threshold:
            anomalies.append(
                {
                    "metric": key,
                    "last_value": round(last, 4),
                    "series_mean": round(mu, 4),
                    "z_score": round(z, 2),
                    "direction": direction_map.get(key, "contextual"),
                }
            )
    anomalies.sort(key=lambda x: x["z_score"], reverse=True)
    return {"anomalies": anomalies, "z_threshold": z_threshold}


def summarize_sentiment(feedback_items: list[dict[str, Any]]) -> dict[str, Any]:
    """
    Lexicon-based sentiment buckets + theme counts (proxy for NLP).
    """
    positive = re.compile(
        r"\b(love|great|nice|happy|delighted|faster|clearer|positive|good|better|intuitive|smoother)\b",
        re.I,
    )
    negative = re.compile(
        r"\b(crash|failed|failure|negative|slow|latency|awful|error|hang|spinner|worse|"
        r"frustrat|drain|rollback|churn|angry|blocking|charge|ssl)\b",
        re.I,
    )
    pos_n = neg_n = neu_n = 0
    themes: dict[str, int] = {}
    for item in feedback_items:
        text = item.get("text") or ""
        p_hit = bool(positive.search(text))
        n_hit = bool(negative.search(text))
        if p_hit and not n_hit:
            pos_n += 1
        elif n_hit and not p_hit:
            neg_n += 1
        elif p_hit and n_hit:
            neu_n += 1
        else:
            neu_n += 1
        low = text.lower()
        if "settings" in low or "crash" in low:
            themes["settings_crash"] = themes.get("settings_crash", 0) + 1
        if "payment" in low or "checkout" in low or "purchase" in low:
            themes["payments_checkout"] = themes.get("payments_checkout", 0) + 1
        if "slow" in low or "latency" in low or "jank" in low:
            themes["performance"] = themes.get("performance", 0) + 1
    total = max(1, pos_n + neg_n + neu_n)
    return {
        "counts": {"positive": pos_n, "negative": neg_n, "neutral_mixed": neu_n},
        "approx_negative_share": round(neg_n / total, 3),
        "themes": themes,
        "total_entries": len(feedback_items),
    }


def compare_trends(metrics_path: Path) -> dict[str, Any]:
    """
    Simple linear slope (per day index) for each numeric metric; classify direction.
    """
    _, rows = _read_metrics_rows(metrics_path)
    if len(rows) < 2:
        return {"trends": {}}
    xs = list(range(len(rows)))
    trends: dict[str, Any] = {}
    numeric_keys = [k for k in rows[0] if k != "date"]
    for key in numeric_keys:
        ys = [float(r[key]) for r in rows if r.get(key) is not None]
        if len(ys) != len(rows):
            continue
        n = len(xs)
        mean_x = statistics.mean(xs)
        mean_y = statistics.mean(ys)
        num = sum((xi - mean_x) * (yi - mean_y) for xi, yi in zip(xs, ys))
        den = sum((xi - mean_x) ** 2 for xi in xs) or 1e-9
        slope = num / den
        trends[key] = {
            "slope_per_day": round(slope, 6),
            "direction": "up" if slope > 0 else "down" if slope < 0 else "flat",
        }
    return {"trends": trends}


def load_feedback_json(path: Path) -> list[dict[str, Any]]:
    import json

    with path.open(encoding="utf-8") as f:
        return json.load(f)
