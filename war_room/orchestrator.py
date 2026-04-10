"""Coordinator: runs tools, agents, and produces the final structured decision."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from war_room import tools
from war_room.agents import (
    data_analyst_run,
    marketing_run,
    product_manager_agent,
    risk_critic_agent,
    sre_reliability_agent,
)

Decision = Literal["Proceed", "Pause", "Roll Back"]


def _tool_result_summary(tool_name: str, payload: dict[str, Any]) -> dict[str, Any]:
    if tool_name == "aggregate_metrics":
        return {"keys": list(payload.get("metrics", {}).keys())}
    if tool_name == "detect_anomalies":
        return {"count": len(payload.get("anomalies", []))}
    if tool_name == "compare_trends":
        return {"metrics": list(payload.get("trends", {}).keys())}
    return {"ok": True}


@dataclass
class TraceEvent:
    kind: str
    detail: str
    payload: dict[str, Any] | None = None


class LaunchOrchestrator:
    def __init__(self, data_dir: Path, log: logging.Logger | None = None) -> None:
        self.data_dir = data_dir
        self.metrics_path = data_dir / "metrics.csv"
        self.feedback_path = data_dir / "feedback.json"
        self.release_notes_path = data_dir / "release_notes.md"
        self.log = log or logging.getLogger(__name__)
        self.trace: list[TraceEvent] = []

    def _trace(self, kind: str, detail: str, payload: dict[str, Any] | None = None) -> None:
        self.trace.append(TraceEvent(kind, detail, payload))
        extra = f" | {payload}" if payload else ""
        self.log.info("[trace] %s: %s%s", kind, detail, extra)

    def _compute_health_score(
        self,
        agg: dict[str, Any],
        sentiment: dict[str, Any],
        anomalies: dict[str, Any],
    ) -> tuple[float, dict[str, Any]]:
        """
        Deterministic composite score 0-100 (higher is healthier).
        """
        m = agg.get("metrics", {})
        crash = m.get("crash_rate_pct", {}).get("latest")
        lat = m.get("p95_latency_ms", {}).get("latest")
        pay = m.get("payment_success_pct", {}).get("latest")
        funnel = m.get("funnel_completion_pct", {}).get("latest")
        neg_share = float(sentiment.get("approx_negative_share") or 0)
        anom_count = len(anomalies.get("anomalies") or [])

        def clamp(x: float, lo: float, hi: float) -> float:
            return max(lo, min(hi, x))

        # SLO-style penalties (weights tuned so typical launch regressions map to Pause/Roll Back bands)
        crash_pen = 0.0
        if crash is not None:
            crash_pen = clamp((float(crash) - 0.12) / 0.5, 0.0, 1.0) * 18
        lat_pen = 0.0
        if lat is not None:
            lat_pen = clamp((float(lat) - 130.0) / 200.0, 0.0, 1.0) * 12
        pay_pen = 0.0
        if pay is not None:
            pay_pen = clamp((97.5 - float(pay)) / 8.0, 0.0, 1.0) * 14
        funnel_pen = 0.0
        if funnel is not None:
            funnel_pen = clamp((68.0 - float(funnel)) / 35.0, 0.0, 1.0) * 8

        sentiment_pen = neg_share * 12
        anomaly_pen = min(12.0, anom_count * 2.0)

        raw = 100.0 - crash_pen - lat_pen - pay_pen - funnel_pen - sentiment_pen - anomaly_pen
        raw = clamp(raw, 0.0, 100.0)
        breakdown = {
            "crash_penalty": round(crash_pen, 2),
            "latency_penalty": round(lat_pen, 2),
            "payments_penalty": round(pay_pen, 2),
            "funnel_penalty": round(funnel_pen, 2),
            "sentiment_penalty": round(sentiment_pen, 2),
            "anomaly_penalty": round(anomaly_pen, 2),
        }
        return raw, breakdown

    def _decide(self, health: float) -> Decision:
        if health < 32:
            return "Roll Back"
        if health < 58:
            return "Pause"
        return "Proceed"

    def run(self) -> dict[str, Any]:
        self.trace.clear()

        rn = self.release_notes_path.read_text(encoding="utf-8")
        self._trace("input", "Loaded release notes", {"chars": len(rn)})

        self._trace("handoff", "Orchestrator → Data Analyst (tools: aggregate_metrics, detect_anomalies, compare_trends)")
        da, da_bundle = data_analyst_run(self.metrics_path)
        for name, payload in da_bundle.items():
            self._trace("tool_call", f"Data Analyst::{name}", {"path": str(self.metrics_path)})
            self._trace("tool_result", f"Data Analyst::{name}", _tool_result_summary(name, payload))
        self._trace("agent", "Data Analyst", {"summary": da.summary})

        fb = tools.load_feedback_json(self.feedback_path)
        self._trace("input", "Loaded feedback entries", {"count": len(fb)})

        self._trace("handoff", "Orchestrator → Marketing/Comms (tool: summarize_sentiment)")
        mk, mk_bundle = marketing_run(fb)
        self._trace("tool_call", "Marketing/Comms::summarize_sentiment", {"entries": len(fb)})
        self._trace("tool_result", "Marketing/Comms::summarize_sentiment", mk_bundle["summarize_sentiment"])

        agg = da_bundle["aggregate_metrics"]
        anomalies = da_bundle["detect_anomalies"]
        trends = da_bundle["compare_trends"]
        sentiment = mk_bundle["summarize_sentiment"]

        health, health_breakdown = self._compute_health_score(agg, sentiment, anomalies)
        decision = self._decide(health)

        self._trace("orchestrator", "Computed health + preliminary decision", {"health": health, "decision": decision})

        pm = product_manager_agent(rn, agg, sentiment)
        self._trace("agent", "Product Manager", {"summary": pm.summary})
        self._trace("agent", "Marketing/Comms", {"summary": mk.summary})
        rk = risk_critic_agent(agg, anomalies, rn)
        self._trace("agent", "Risk/Critic", {"summary": rk.summary})
        sre = sre_reliability_agent(agg, anomalies)
        self._trace("agent", "SRE / Reliability", {"summary": sre.summary})

        # Final decision may be tightened by Risk if health borderline and anomalies heavy
        if decision == "Proceed" and len(anomalies.get("anomalies", [])) >= 4 and health < 70:
            decision = "Pause"
            self._trace("orchestrator", "Adjusted decision due to anomaly burden", {"decision": decision})

        confidence = round(min(0.92, 0.45 + health / 200.0), 2)
        if decision == "Roll Back":
            confidence = round(max(0.35, confidence - 0.15), 2)
        if decision == "Pause":
            confidence = round(min(0.88, confidence + 0.05), 2)

        rationale = self._build_rationale(decision, agg, sentiment, da, health)
        risk_register = self._risk_register(agg, sentiment, rk)
        action_plan = self._action_plan(decision)
        comms = self._comms_plan(decision, mk)

        out: dict[str, Any] = {
            "decision": decision,
            "rationale": rationale,
            "risk_register": risk_register,
            "action_plan_24_48h": action_plan,
            "communication_plan": comms,
            "confidence": {
                "score": confidence,
                "what_would_increase_confidence": [
                    "OS/build split for crash signatures (confirm Settings root cause)",
                    "PSP error-code breakdown and client SDK version cohorts for payments",
                    "Controlled experiment or step-ramp with holdout to validate metric recovery",
                ],
            },
            "health_score": round(health, 2),
            "health_breakdown": health_breakdown,
            "agent_summaries": {
                "Product Manager": pm.summary,
                "Data Analyst": da.summary,
                "Marketing/Comms": mk.summary,
                "Risk/Critic": rk.summary,
                "SRE / Reliability": sre.summary,
            },
            "structured_agent_outputs": {
                "Product Manager": pm.structured,
                "Data Analyst": da.structured,
                "Marketing/Comms": mk.structured,
                "Risk/Critic": rk.structured,
                "SRE / Reliability": sre.structured,
            },
            "tools": {
                "aggregate_metrics": agg,
                "detect_anomalies": anomalies,
                "compare_trends": trends,
                "summarize_sentiment": sentiment,
            },
        }
        return out

    def _build_rationale(
        self,
        decision: Decision,
        agg: dict[str, Any],
        sentiment: dict[str, Any],
        da: Any,
        health: float,
    ) -> dict[str, Any]:
        m = agg.get("metrics", {})
        return {
            "decision": decision,
            "key_metric_drivers": [
                {
                    "metric": "crash_rate_pct",
                    "reference": f"latest={m.get('crash_rate_pct', {}).get('latest')}, "
                    f"delta_recent_vs_baseline_pct={m.get('crash_rate_pct', {}).get('delta_recent_vs_baseline_pct')}",
                },
                {
                    "metric": "p95_latency_ms",
                    "reference": f"latest={m.get('p95_latency_ms', {}).get('latest')}, trend worsening per tool_trends",
                },
                {
                    "metric": "payment_success_pct",
                    "reference": f"latest={m.get('payment_success_pct', {}).get('latest')}, "
                    f"delta_recent_vs_baseline_pct={m.get('payment_success_pct', {}).get('delta_recent_vs_baseline_pct')}",
                },
                {
                    "metric": "funnel_completion_pct",
                    "reference": f"latest={m.get('funnel_completion_pct', {}).get('latest')}",
                },
            ],
            "feedback_summary": {
                "counts": sentiment.get("counts"),
                "themes": sentiment.get("themes"),
                "interpretation": "Repeated narratives on settings/crashes and payment failures align with metric regressions.",
            },
            "data_analyst_take": da.summary,
            "health_score": round(health, 2),
        }

    def _risk_register(self, agg: dict[str, Any], sentiment: dict[str, Any], rk: Any) -> list[dict[str, Any]]:
        return [
            {
                "risk": "Reliability regression (crashes) erodes trust and increases churn risk",
                "severity": "high",
                "mitigation": "Hotfix targeted crash; expand monitoring on Settings; staged rollout",
            },
            {
                "risk": "Payments failure cluster impacts revenue and support load",
                "severity": "high",
                "mitigation": "Incident bridge with PSP; feature flag risky paths; retry and timeout tuning",
            },
            {
                "risk": "Latency regression degrades activation and funnel completion",
                "severity": "medium",
                "mitigation": "Profile client/server; cache tuning; scale checkout dependencies",
            },
            {
                "risk": "Narrative risk from vocal negative feedback channels",
                "severity": "medium",
                "mitigation": "Proactive comms + prioritized fixes; track theme volume daily",
                "evidence": {"approx_negative_share": sentiment.get("approx_negative_share")},
            },
            {
                "risk": rk.structured.get("residual_unknowns", ["Unknown unknowns"])[0],
                "severity": "medium",
                "mitigation": "Collect cohort splits requested by Risk/Critic",
            },
        ]

    def _action_plan(self, decision: Decision) -> list[dict[str, Any]]:
        base = [
            {"action": "Assemble incident owner + daily exec checkpoint", "owner": "PM", "horizon_hours": 8},
            {"action": "Ship crash hotfix candidate and verify on top OS versions", "owner": "Engineering", "horizon_hours": 24},
            {"action": "PSP deep-dive: error codes, declines, timeouts by region", "owner": "Payments", "horizon_hours": 24},
            {"action": "Prepare customer-facing status template and support macros", "owner": "Marketing/Comms", "horizon_hours": 12},
        ]
        if decision == "Proceed":
            return base + [
                {"action": "Continue ramp with enhanced monitoring gates", "owner": "PM + SRE", "horizon_hours": 48}
            ]
        if decision == "Pause":
            return base + [
                {"action": "Freeze rollout %; keep cohort on v2 for diagnosis only if needed", "owner": "PM + Eng", "horizon_hours": 6},
                {"action": "Define exit criteria to resume (crash/latency/payments thresholds)", "owner": "PM + Data", "horizon_hours": 18},
            ]
        return base + [
            {"action": "Disable feature flag `funnel_v2` for general population", "owner": "Engineering", "horizon_hours": 4},
            {"action": "Communicate rollback scope and ETA for remediation", "owner": "Marketing/Comms", "horizon_hours": 8},
            {"action": "Post-incident review: SDK bump + client performance budget", "owner": "Engineering + PM", "horizon_hours": 48},
        ]

    def _comms_plan(self, decision: Decision, mk: Any) -> dict[str, Any]:
        internal = (
            "Internal: share metric dashboard links, anomaly list, and decision rationale; "
            "no silent changes to ramp without SRE sign-off."
        )
        if decision == "Proceed":
            external = "External: light-touch updates; emphasize monitoring and fast fixes if issues emerge."
        elif decision == "Pause":
            external = (
                "External: acknowledge reports, state we are holding rollout while investigating reliability; "
                "provide workaround if any (web checkout)."
            )
        else:
            external = (
                "External: clear rollback message for impacted users; support macros with timelines; "
                "avoid blame; focus on restoration and next steps."
            )
        return {
            "internal_messaging": internal,
            "external_messaging": external,
            "marketing_notes": mk.structured.get("recommended_external_posture"),
            "channels_to_monitor": ["support", "store_reviews", "twitter", "in_app"],
        }


def write_output(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
