"""Orchestrator for the 4-stage autonomous pipeline, LRU cache, and adaptive replanning."""

from __future__ import annotations

import time
from typing import Callable, TypeVar

from src.agent.constants import CHALLENGE_TITLE, LRU_CACHE_MAX_SIZE
from src.agent.models import (
    AgentPipelineResult,
    ExecutionTraceStep,
    PlanDelta,
    PlannerResult,
    Severity,
    SubTask,
    TriageAnalysisResult,
    TriageRequest,
)
from src.agent.planner import GoalTaskPlanner
from src.agent.refiner_tool import SelfCriticRefiner
from src.agent.triage_tool import TriageRiskAnalyzer
from src.services.cache import LRUCache
from src.services.llm_adapter import GeminiLLMAdapter, LLMAdapterError
from src.services.validator import sanitize_text

_T = TypeVar("_T")


class AutonomousTriageOrchestrator:
    """Runs Planner -> TriageTool -> RefinerTool with Dual Execution Engine and Adaptive Replanning."""

    def __init__(
        self,
        planner: GoalTaskPlanner | None = None,
        triage_tool: TriageRiskAnalyzer | None = None,
        refiner_tool: SelfCriticRefiner | None = None,
        llm_adapter: GeminiLLMAdapter | None = None,
        cache: LRUCache[AgentPipelineResult] | None = None,
    ) -> None:
        self._planner = planner or GoalTaskPlanner()
        self._triage_tool = triage_tool or TriageRiskAnalyzer()
        self._refiner_tool = refiner_tool or SelfCriticRefiner()
        self._llm = llm_adapter or GeminiLLMAdapter()
        self._cache = cache if cache is not None else LRUCache(max_size=LRU_CACHE_MAX_SIZE)

    def run(self, request: TriageRequest) -> AgentPipelineResult:
        """Execute the 4-stage autonomous pipeline with LRU caching for deterministic runs."""
        use_live = request.prefer_live_llm and self._llm.is_configured
        cache_key = (
            f"{request.raw_input}|{request.context}|{request.environment}|{request.autonomy_level.value}"
        )
        if not use_live:
            cached = self._cache.get(cache_key)
            if cached is not None:
                return cached

        result = self._execute_pipeline(request, use_live)
        if result.execution_mode == "deterministic_fallback":
            self._cache.put(cache_key, result)
        return result

    def replan(self, previous: AgentPipelineResult, new_information: str) -> AgentPipelineResult:
        """Adaptively replan ONLY affected tasks when new information arrives."""
        cleaned_info = sanitize_text(new_information)
        updated_tasks, affected_ids, added, reasons = self._apply_update_to_tasks(
            previous.planner.sub_tasks, cleaned_info
        )
        updated_req = TriageRequest(
            raw_input=previous.request.raw_input,
            context=f"{previous.request.context} | New info: {cleaned_info}".strip(" |"),
            environment=previous.request.environment,
            autonomy_level=previous.request.autonomy_level,
            prefer_live_llm=previous.request.prefer_live_llm,
        )
        updated_planner = PlannerResult(
            detected_input_type=previous.planner.detected_input_type,
            sub_tasks=tuple(updated_tasks),
            execution_order=tuple(t.id for t in updated_tasks),
            cycles_detected=previous.planner.cycles_detected,
            reasoning=f"Adaptive replanning applied for: {cleaned_info}",
        )
        triage_res, tool_trace = self._triage_tool.analyze_deterministic(updated_req, updated_planner)
        reprioritized = self._compute_reprioritized(previous.triage, triage_res, reasons)
        if not reasons:
            reasons.append(f"Updated affected task(s) {', '.join(affected_ids)} with new context.")
        refiner_res = self._refiner_tool.refine_deterministic(updated_req, triage_res)
        delta = PlanDelta(cleaned_info, tuple(affected_ids), tuple(added), (), tuple(reprioritized), tuple(reasons))
        trace = previous.execution_trace + (
            ExecutionTraceStep(
                stage=5,
                component="adaptiveReplanner",
                title="Adaptive Replan — New Information",
                engine="Offline",
                status="completed",
                duration_ms=2,
                summary=f"Replanned {len(affected_ids)} task(s); {len(added)} added.",
            ),
        )
        return AgentPipelineResult(
            challenge=CHALLENGE_TITLE,
            engine_label="Offline",
            execution_mode="deterministic_fallback",
            fallback_reason="Adaptive replanning uses deterministic dependency-preserving pass.",
            autonomy_level=updated_req.autonomy_level,
            request=updated_req,
            planner=updated_planner,
            triage=triage_res,
            refiner=refiner_res,
            tool_trace=tool_trace,
            execution_trace=trace,
            plan_delta=delta,
        )

    def _apply_update_to_tasks(
        self, tasks: tuple[SubTask, ...], cleaned_info: str
    ) -> tuple[list[SubTask], list[str], list[str], list[str]]:
        lowered = cleaned_info.lower()
        affected_ids: list[str] = []
        added: list[str] = []
        reasons: list[str] = []
        updated: list[SubTask] = []

        for task in tasks:
            if self._is_task_affected(task, lowered):
                affected_ids.append(task.id)
                updated.append(self._append_task_note(task, cleaned_info))
            else:
                updated.append(task)

        if not affected_ids and updated:
            affected_ids.append(updated[0].id)
            updated[0] = self._append_task_note(updated[0], cleaned_info)

        if any(kw in lowered for kw in ("rollback failed", "failed", "worse", "outage", "breach")):
            new_id = f"T-{len(updated) + 1}"
            updated.insert(
                0,
                SubTask(
                    id=new_id,
                    title=f"Emergency containment: {cleaned_info[:50]}",
                    category=updated[0].category,
                    description=f"Immediate incident mitigation due to: {cleaned_info}",
                    dependencies=(),
                    assigned_tools=updated[0].assigned_tools,
                ),
            )
            added.append(f"{new_id}: Emergency containment step")
            reasons.append(f"Added {new_id} because '{cleaned_info}' indicates escalation.")
        return updated, affected_ids, added, reasons

    @staticmethod
    def _compute_reprioritized(
        prev_triage: TriageAnalysisResult, new_triage: TriageAnalysisResult, reasons: list[str]
    ) -> list[str]:
        prev_sev: dict[str, Severity] = {i.sub_task_id: i.severity for i in prev_triage.items}
        reprioritized: list[str] = []
        for item in new_triage.items:
            if item.sub_task_id in prev_sev and prev_sev[item.sub_task_id] != item.severity:
                reprioritized.append(f"{item.sub_task_id}: {prev_sev[item.sub_task_id].value} -> {item.severity.value}")
                reasons.append(f"Reprioritized {item.sub_task_id} based on updated risk context.")
        return reprioritized

    def _execute_pipeline(self, request: TriageRequest, use_live: bool) -> AgentPipelineResult:
        reason = self._initial_fallback_reason(request, use_live)
        trace: list[ExecutionTraceStep] = []

        planner_res, use_live, err1, dur1 = self._run_stage(
            use_live,
            lambda: self._planner.plan_with_llm(request, self._llm),
            lambda: self._planner.plan_deterministic(request),
        )
        reason = f"Fallback in Stage 1: {err1}" if err1 else reason
        trace.append(self._make_trace(1, "planner", "Stage 1 — Goal & Task Planner", use_live and not err1, dur1, planner_res.reasoning))

        (triage_res, tool_trace), use_live, err2, dur2 = self._run_stage(
            use_live,
            lambda: self._triage_tool.analyze_with_llm(request, planner_res, self._llm),
            lambda: self._triage_tool.analyze_deterministic(request, planner_res),
        )
        reason = f"Fallback in Stage 2: {err2}" if err2 else reason
        trace.append(self._make_trace(2, "triageTool", "Stage 2 — Triage, Risk & Gap Analyzer", use_live and not err2, dur2, triage_res.summary))

        refiner_res, use_live, err3, dur3 = self._run_stage(
            use_live,
            lambda: self._refiner_tool.refine_with_llm(request, triage_res, self._llm),
            lambda: self._refiner_tool.refine_deterministic(request, triage_res),
        )
        reason = f"Fallback in Stage 3: {err3}" if err3 else reason
        trace.append(self._make_trace(3, "refinerTool", "Stage 3 — Self-Critic & Bounded Refiner", use_live and not err3, dur3, refiner_res.final_summary))

        engine = "Gemini" if use_live else "Offline"
        mode = "live_gemini" if use_live else "deterministic_fallback"
        trace.append(self._make_trace(4, "llmAdapter", "Stage 4 — Dual Execution Engine", use_live, dur1 + dur2 + dur3, f"Engine: {engine}" + (f" ({reason})" if reason else ".")))

        return AgentPipelineResult(
            challenge=CHALLENGE_TITLE,
            engine_label=engine,
            execution_mode=mode,
            fallback_reason=reason,
            autonomy_level=request.autonomy_level,
            request=request,
            planner=planner_res,
            triage=triage_res,
            refiner=refiner_res,
            tool_trace=tool_trace,
            execution_trace=tuple(trace),
            plan_delta=None,
        )

    @staticmethod
    def _initial_fallback_reason(request: TriageRequest, use_live: bool) -> str | None:
        if use_live:
            return None
        return "Live Gemini disabled by user." if not request.prefer_live_llm else "GEMINI_API_KEY not set; using Offline deterministic engine."

    @staticmethod
    def _make_trace(stage: int, comp: str, title: str, live: bool, dur: int, summary: str) -> ExecutionTraceStep:
        return ExecutionTraceStep(stage=stage, component=comp, title=title, engine="Gemini" if live else "Offline", status="completed", duration_ms=dur, summary=summary)

    @staticmethod
    def _append_task_note(task: SubTask, note: str) -> SubTask:
        return SubTask(task.id, task.title, task.category, f"{task.description} [Update: {note}]", task.dependencies, task.assigned_tools)

    @staticmethod
    def _is_task_affected(task: SubTask, lowered_info: str) -> bool:
        words = [w for w in lowered_info.split() if len(w) > 3]
        task_text = f"{task.title} {task.description}".lower()
        return any(w in task_text for w in words)

    @staticmethod
    def _run_stage(use_live: bool, live_fn: Callable[[], _T], fallback_fn: Callable[[], _T]) -> tuple[_T, bool, str | None, int]:
        start = time.perf_counter()
        if not use_live:
            return fallback_fn(), False, None, max(1, int((time.perf_counter() - start) * 1000))
        try:
            return live_fn(), True, None, max(1, int((time.perf_counter() - start) * 1000))
        except LLMAdapterError as exc:
            return fallback_fn(), False, str(exc), max(1, int((time.perf_counter() - start) * 1000))
