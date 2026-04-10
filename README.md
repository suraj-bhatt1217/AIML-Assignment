# Launch War Room — Multi-Agent System (Assessment 1)

Simulates a cross-functional “war room” during a product launch: agents review mock dashboard metrics, user feedback, and release notes, call analysis **tools**, and produce a structured **Proceed / Pause / Roll Back** decision with action and communication plans.

## Prerequisites

- **Python 3.10+** (stdlib only; no `pip install` required for the default run)

## Project layout

| Path | Purpose |
|------|---------|
| `data/metrics.csv` | 14-day time series (activation, DAU, retention D7, crash rate, p95 latency, payment success, support tickets, funnel completion) |
| `data/feedback.json` | 40 short feedback entries (mixed sentiment + themes + outliers) |
| `data/release_notes.md` | Feature summary + known risks |
| `war_room/tools.py` | **Tools**: `aggregate_metrics`, `detect_anomalies`, `compare_trends`, `summarize_sentiment` |
| `war_room/agents.py` | PM, Data Analyst, Marketing/Comms, Risk/Critic, **SRE/Reliability** (extra agent) |
| `war_room/orchestrator.py` | Coordinator: health score, final decision, JSON assembly |
| `war_room/main.py` | CLI |

## Orchestration flow (how agents interact)

1. **Orchestrator** loads `release_notes.md` and `feedback.json`.
2. **Data Analyst** run (`data_analyst_run`): invokes `aggregate_metrics` → `detect_anomalies` → `compare_trends` on `metrics.csv`, then interprets outputs.
3. **Marketing/Comms** run (`marketing_run`): invokes `summarize_sentiment` on feedback entries.
4. **Orchestrator** computes a deterministic **health score** (0–100) and preliminary **Proceed / Pause / Roll Back** from tool outputs.
5. **Product Manager** synthesizes success criteria and user-impact framing using aggregates + sentiment.
6. **Risk/Critic** challenges assumptions and lists evidence gaps.
7. **SRE / Reliability** flags SLO-style breach signals from metrics + anomalies.
8. **Orchestrator** may tighten **Proceed** → **Pause** if anomaly burden is high; then writes final JSON.

Handoffs and tool calls are logged to the **console** (see Traceability).

## Environment variables

| Variable | Required? | Notes |
|----------|-----------|--------|
| `OPENAI_API_KEY` | No | Not used by the default deterministic pipeline. If you extend agents with an LLM, load keys **only** from env (do not hard-code). |

## How to run (end-to-end)

From the repository root (`Asgmt/`):

```bash
python -m war_room --out output/launch_decision.json -v
```

- **`-v`**: verbose trace logs (agent steps + tool calls).
- **`--stdout-json`**: print the final JSON to stdout as well as writing the file.
- **`--data-dir path/to/data`**: override the default `./data` folder.

Example with explicit data directory:

```bash
python -m war_room --data-dir data --out output/launch_decision.json --stdout-json
```

## Output

- **File**: `output/launch_decision.json` (created automatically; contains decision, rationale, risk register, 24–48h action plan, communication plan, confidence, health score, agent summaries, and full tool payloads).

## Traceability

- **Where**: Standard error / console when you run with `-v` (or default INFO logs).
- **What**: Lines prefixed with `[trace]` include `input`, `handoff`, `tool_call`, `tool_result`, `orchestrator`, and `agent` events so reviewers can follow the run.
- **Artifact**: The same run’s structured tool outputs are embedded under `"tools"` in `launch_decision.json`.

## Submission packaging

Use the employer’s required filename pattern when zipping or naming the repo, e.g. `AI_ML_Engineer_YourName_April2026` (adjust spacing to match their PDF). Push to **GitHub** and include the repo link plus the short **demo video** per instructions.

## Demo video (checklist)

1. Run: `python -m war_room --out output/launch_decision.json -v`
2. Open `output/launch_decision.json` and show the final structured JSON (no verbal walkthrough required).
