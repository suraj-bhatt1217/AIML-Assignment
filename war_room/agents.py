"""Agent roles: PM, Data Analyst, Marketing/Comms, Risk/Critic."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from war_room import tools


@dataclass
class AgentResult:
    role: str
    summary: str
    structured: dict[str, Any] = field(default_factory=dict)


def product_manager_agent(
    release_notes_excerpt: str,
    tool_aggregate: dict[str, Any],
    tool_sentiment: dict[str, Any],
) -> AgentResult:
    """Defines success framing and user-impact interpretation."""
    m = tool_aggregate.get("metrics", {})
    act = m.get("activation_pct", {})
    pay = m.get("payment_success_pct", {})
    crash = m.get("crash_rate_pct", {})
    funnel = m.get("funnel_completion_pct", {})
    success_criteria = [
        "Maintain or improve activation and funnel completion vs baseline",
        "Keep crash rate within SLO and avoid payment regressions",
        "Preserve trust: support load should not runaway during rollout",
    ]
    user_impact = (
        f"Recent window shows activation moving from ~{act.get('baseline_mean')} toward "
        f"{act.get('latest')} (latest); payment success trending to {pay.get('latest')}. "
        f"Crash rate latest {crash.get('latest')} vs baseline mean {crash.get('baseline_mean')}. "
        f"Funnel completion latest {funnel.get('latest')}."
    )
    go_no_go_framing = (
        "If reliability and monetization metrics regress together while negative feedback clusters on "
        "crashes/payments, default posture should be conservative (pause scope or rollback lever) "
        "until mitigations are verified."
    )
    structured = {
        "success_criteria": success_criteria,
        "user_impact_summary": user_impact,
        "go_no_go_framing": go_no_go_framing,
        "release_notes_signals": release_notes_excerpt[:800],
        "sentiment_headline": tool_sentiment.get("counts"),
    }
    summary = (
        "PM: success criteria anchored on activation/funnel + reliability + payments; "
        "mixed qualitative signals require explicit mitigation before full proceed."
    )
    return AgentResult("Product Manager", summary, structured)


def data_analyst_agent(
    tool_aggregate: dict[str, Any],
    tool_anomalies: dict[str, Any],
    tool_trends: dict[str, Any],
) -> AgentResult:
    """Interprets quantitative metrics, anomalies, and trend directions."""
    top_anom = tool_anomalies.get("anomalies", [])[:5]
    worsening = []
    trends = tool_trends.get("trends", {})
    for name, t in trends.items():
        if name in ("crash_rate_pct", "p95_latency_ms", "support_tickets") and t.get("direction") == "up":
            worsening.append(name)
        if name in ("payment_success_pct", "retention_d7_pct", "funnel_completion_pct", "activation_pct") and t.get(
            "direction"
        ) == "down":
            worsening.append(name)
    structured = {
        "confidence_data": "medium: 14-day window; causal attribution not proven",
        "top_anomalies": top_anom,
        "worsening_trend_metrics": sorted(set(worsening)),
        "highlights": tool_aggregate.get("metrics"),
    }
    summary = (
        "Data: multiple guardrail metrics deteriorate in the second half of the window; "
        "anomaly screen highlights instability in crash/latency/payments path."
    )
    return AgentResult("Data Analyst", summary, structured)


def marketing_comms_agent(tool_sentiment: dict[str, Any]) -> AgentResult:
    """Messaging, perception, and comms actions."""
    themes = tool_sentiment.get("themes", {})
    structured = {
        "perception_risks": [
            "Repeated 'settings crash' and 'payment failure' narratives can dominate social proof",
            "Performance complaints can amplify if latency issues persist through peak",
        ],
        "recommended_external_posture": "Transparent, concise status updates; avoid overpromising dates",
        "customer_promise": "Prioritize reliability fixes; acknowledge known issues explicitly where verified",
        "theme_counts": themes,
    }
    summary = (
        "Marketing/Comms: negative themes cluster around crashes/settings and payments; "
        "proactive messaging reduces support pressure and protects brand trust."
    )
    return AgentResult("Marketing/Comms", summary, structured)


def risk_critic_agent(
    tool_aggregate: dict[str, Any],
    tool_anomalies: dict[str, Any],
    release_notes_excerpt: str,
) -> AgentResult:
    """Challenges assumptions and requests evidence."""
    _ = tool_aggregate
    _ = tool_anomalies
    challenges = [
        "Correlation vs causation: metric shifts may include seasonality or campaign effects not modeled here",
        "Feedback sample may over-represent vocal users; validate against probabilistic surveys",
        "Payments regression: need PSP error codes and client version splits to confirm blast radius",
    ]
    evidence_requests = [
        "Split crash rate by OS/build; symbolicated stack for Settings",
        "Payment funnel breakdown: authorize vs capture vs network timeouts",
        "Compare p95 latency by region and time-of-day to isolate infra vs client",
    ]
    structured = {
        "challenges": challenges,
        "evidence_requests": evidence_requests,
        "known_issue_alignment": "release notes mention Settings crashes and checkout latency under load",
        "residual_unknowns": [
            "Exact % on payments SDK interaction with caches",
            "Enterprise SSO anecdote not quantified in dashboard extract",
        ],
    }
    summary = (
        "Risk/Critic: proceed-only-if we have targeted mitigations; avoid silent full rollout while "
        "guardrails are breached without independent confirmation."
    )
    return AgentResult("Risk/Critic", summary, structured)


def sre_reliability_agent(tool_aggregate: dict[str, Any], tool_anomalies: dict[str, Any]) -> AgentResult:
    """Optional: SRE lens on SLO breaches and operational next steps."""
    m = tool_aggregate.get("metrics", {})
    crash = m.get("crash_rate_pct", {}).get("latest")
    lat = m.get("p95_latency_ms", {}).get("latest")
    breached = []
    if crash is not None and float(crash) > 0.25:
        breached.append("crash_rate_pct above error-budget-style threshold for launch window")
    if lat is not None and float(lat) > 200:
        breached.append("p95_latency_ms elevated vs service expectations")
    structured = {
        "slo_breaches_observed": breached,
        "anomaly_count": len(tool_anomalies.get("anomalies") or []),
        "ops_actions": [
            "Page on-call for payments + client crash",
            "Ensure dashboards split by flag cohort and region",
        ],
    }
    summary = (
        "SRE: treat as multi-signal incident; prioritize burn-down of crash and checkout latency regressions."
    )
    return AgentResult("SRE / Reliability", summary, structured)


def data_analyst_run(metrics_path: Path) -> tuple[AgentResult, dict[str, Any]]:
    """Data Analyst invokes quantitative tools, then interprets results."""
    agg = tools.aggregate_metrics(metrics_path)
    anomalies = tools.detect_anomalies(metrics_path)
    trends = tools.compare_trends(metrics_path)
    bundle = {
        "aggregate_metrics": agg,
        "detect_anomalies": anomalies,
        "compare_trends": trends,
    }
    return data_analyst_agent(agg, anomalies, trends), bundle


def marketing_run(feedback_items: list[dict[str, Any]]) -> tuple[AgentResult, dict[str, Any]]:
    """Marketing invokes sentiment tooling over feedback entries."""
    sentiment = tools.summarize_sentiment(feedback_items)
    return marketing_comms_agent(sentiment), {"summarize_sentiment": sentiment}
