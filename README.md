# Smart Task & Bug Triage Agent

**Challenge 1: Autonomous Systems** — A zero-dependency, production-ready web application that turns messy bug reports, incident logs, broken checklists, and feature requests into a verified, prioritized execution checklist using a transparent 4-stage autonomous agent pipeline.

## Why This Fits Challenge 1

| Challenge 1 Theme | Implemented Feature | Automated Proof |
| --- | --- | --- |
| **Multi-step execution** | Bounded 4-stage pipeline (`planner` -> `triageTool` -> `refinerTool` -> `llmAdapter`) with visible trace | `test_a_multi_task_decomposition_and_dependencies` |
| **Decisions** | P0–P3 severity, confidence scores, `why_priority`, assumptions, undetermined items, autonomy dial, and irreversible approval gates | `test_b_severity_missing_info_and_risk_mitigation`, `test_autonomy_dial_and_irreversible_approval_gate` |
| **Tools** | 10 allowlisted typed tools (6 analysis + 4 dry-run action drafters) executed in topological dependency order | `test_registry_has_all_ten_tools_and_allowlist` |
| **Adapting to change** | Adaptive replanning (`POST /api/replan`) updates only affected tasks and emits a **Plan Delta** | `test_four_samples_and_replanning_end_to_end` |

## Architecture

```mermaid
flowchart LR
  U["User Input / Sample"] --> V["Validator & Sanitizer"]
  V --> P["Stage 1: Goal & Task Planner"]
  P --> T["Stage 2: Dependency-Ordered Tool Executor"]
  T --> R["Stage 3: Self-Critic & Bounded Refiner"]
  R --> E["Stage 4: Dual Engine (Gemini / Offline)"]
  E --> UI["WCAG 2.2 AA+ UI + Checklist"]
  UI -->|New Info| RP["Adaptive Replanner (Plan Delta)"]
  RP --> T
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [SECURITY.md](SECURITY.md), [docs/TESTING.md](docs/TESTING.md), and [docs/SCORECARD.md](docs/SCORECARD.md).

## Local Setup & Tests

Requires **Python 3.11+** (zero external runtime dependencies).

```bash
# Optional: set GEMINI_API_KEY for live Gemini mode (omit for Offline deterministic mode)
cp .env.example .env

# Run lint, typecheck, secret audit, 90%+ coverage, and 90%+ golden eval
python scripts/manage.py all

# Start the web application
python -m src.services.server
```

Open `http://127.0.0.1:8080`.

## Deployment

- **Google Cloud Run**:
  ```bash
  gcloud run deploy smart-triage-agent --source . --region us-central1 --allow-unauthenticated --set-env-vars GEMINI_MODEL=gemini-2.5-flash
  ```
- **Vercel / Netlify**: Configured via `vercel.json` and `netlify.toml` (static `src/ui/` + security headers).

## Google Tools Used
- **Google Antigravity** (agentic engineering & verification)
- **Gemini API** (`gemini-2.5-flash` via `GEMINI_API_KEY` environment variable)

## 60-Second Demo Script
1. Open `http://127.0.0.1:8080` and verify `Engine: Offline` (works with zero API key).
2. Click **Production Outage Bug** and run **Run 4-Stage Autonomous Agent**.
3. Inspect the **Execution Trace**, **Triage Matrix** (`🔴 P0`, confidence, why-priority), **Dry-Run Artifacts**, and **Self-Correction Diff**.
4. In **Adaptive Replanning**, enter `"rollback failed"` and click **Replan Affected Tasks** to show the **Plan Delta**.
