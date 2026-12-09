# Architecture & Design Decisions

## 4-Stage Autonomous Pipeline
1. **Stage 1 (`src/agent/planner.py`)**: Decomposes unstructured input into atomic `SubTask`s, assigns allowlisted tools, and computes topological execution order with cycle detection (`src/agent/graph.py`).
2. **Stage 2 (`src/agent/triage_tool.py`)**: Executes analysis tools (`severityScorer`, `riskDetector`, `gapDetector`, `duplicateDetector`, `ownerSuggester`, `verificationPlanner`) and dry-run action tools (`incidentReportDrafter`, `ticketDrafter`, `stakeholderUpdateDrafter`, `rollbackCommandDrafter`) in dependency order.
3. **Stage 3 (`src/agent/refiner_tool.py`)**: Performs one bounded self-critique pass, emitting a side-by-side `before -> after` Self-Correction Diff and prioritized checklist.
4. **Stage 4 (`src/services/llm_adapter.py`)**: Dual Execution Engine using Gemini REST (`gemini-2.5-flash`, 10s timeout, strict schema validation) when `GEMINI_API_KEY` is set, and deterministic offline fallback otherwise.

## Key Trade-offs
- **Zero external runtime dependencies**: Built on Python 3.12 stdlib + vanilla HTML/CSS/JS so the repo stays under 2 MB, boots in <1s, and never breaks on missing packages.
- **Dry-run action tools**: Action tools generate ready-to-use artifacts without mutating external systems, ensuring safe autonomous demos.
