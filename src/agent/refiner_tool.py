"""Stage 3: Self-Critic & Bounded Refiner (`refinerTool`) with side-by-side Self-Correction Diff."""

from __future__ import annotations

from typing import Any

from src.agent.models import (
    ChecklistItem,
    RefinementResult,
    RiskLevel,
    SelfCorrectionEntry,
    Severity,
    TriagedTask,
    TriageAnalysisResult,
    TriageRequest,
)
from src.services.llm_adapter import GeminiLLMAdapter, LLMAdapterError

_SEV_RANK: dict[Severity, int] = {
    Severity.P0: 0,
    Severity.P1: 1,
    Severity.P2: 2,
    Severity.P3: 3,
}


class SelfCriticRefiner:
    """Performs ONE bounded audit & refinement pass and produces a before->after diff."""

    def refine_deterministic(
        self, request: TriageRequest, triage: TriageAnalysisResult
    ) -> RefinementResult:
        """Audit Stage 2 output, record before->after diff, and emit final checklist."""
        audit_findings: list[str] = []
        assumptions: list[str] = []
        diff: list[SelfCorrectionEntry] = []

        if triage.flagged_gaps:
            audit_findings.append(f"{len(triage.flagged_gaps)} information gap(s) lack upfront discovery gate.")
            assumptions.append("Assumed requester or logs can supply missing reproduction details.")
            diff.append(
                SelfCorrectionEntry(
                    target="Execution Order",
                    before="Immediate implementation on incomplete task descriptions.",
                    after="Inserted blocking gate CHK-0 to confirm reproduction and criteria first.",
                    why="Prevents wasted or unsafe edits before root cause is confirmed.",
                )
            )

        if triage.contradictions:
            audit_findings.append("Stage 2 flagged constraint or dependency conflicts.")
            diff.append(
                SelfCorrectionEntry(
                    target="Policy & Constraints",
                    before="Proceeding with conflicting constraints unguarded.",
                    after="Marked CHK-0 as requiring explicit human approval to resolve conflicts.",
                    why="Zero-downtime / schema-freeze conflicts require explicit sign-off.",
                )
            )

        irrev_items = [item for item in triage.items if item.irreversible_action]
        if irrev_items:
            audit_findings.append(f"{len(irrev_items)} irreversible action(s) require pre-change backups.")
            diff.append(
                SelfCorrectionEntry(
                    target=", ".join(i.sub_task_id for i in irrev_items),
                    before="Standard execution without mandatory pre-change snapshot.",
                    after="Added pre-change snapshot/backup and human approval gate.",
                    why="Irreversible DB/deploy/key actions must remain recoverable.",
                )
            )

        if not diff:
            audit_findings.append("Scope verified; standardized regression and health-check gates.")
            assumptions.append("Assumed staging environment parity with production.")
            diff.append(
                SelfCorrectionEntry(
                    target="Verification Criteria",
                    before="Generic completion expectation.",
                    after="Attached concrete per-task verification and done criteria.",
                    why="Ensures objective verification before closing tasks.",
                )
            )

        checklist = self._build_checklist(request, triage)
        final_summary = (
            f"Completed 1 bounded refinement pass ({len(diff)} self-correction(s)); "
            f"emitted {len(checklist)} prioritized checklist step(s)."
        )
        return RefinementResult(
            audit_findings=tuple(audit_findings),
            unverified_assumptions=tuple(assumptions),
            self_correction_diff=tuple(diff),
            final_summary=final_summary,
            checklist=tuple(checklist),
        )

    def refine_with_llm(
        self, request: TriageRequest, triage: TriageAnalysisResult, llm: GeminiLLMAdapter
    ) -> RefinementResult:
        """Use Gemini with strict schema validation for ONE bounded refinement pass."""
        system_prompt = (
            "You are Stage 3 (refinerTool) of an Autonomous Triage Agent. "
            "Audit Stage 2 output, perform ONE bounded refinement pass, and return JSON: "
            "audit_findings (string[]), unverified_assumptions (string[]), "
            "self_correction_diff (array of {target, before, after, why}), "
            "final_summary (string), checklist (array of {order, id, title, action, owner, "
            "priority [P0-P3], confidence [0-1], risk_level [low|medium|high|critical], "
            "requires_approval [bool], approval_reason, verification, done_criteria})."
        )
        user_prompt = f"Environment: {request.environment}\nStage 2 Output: {triage.to_dict()}"
        data = llm.generate_json(system_prompt, user_prompt)
        return self._validate_and_parse(data)

    def _build_checklist(
        self, request: TriageRequest, triage: TriageAnalysisResult
    ) -> list[ChecklistItem]:
        ordered = sorted(
            triage.items,
            key=lambda i: (_SEV_RANK[i.severity], -i.priority_score, i.sub_task_id),
        )
        checklist: list[ChecklistItem] = []
        order_num = 1

        if triage.flagged_gaps or triage.contradictions:
            checklist.append(
                ChecklistItem(
                    order=order_num,
                    id="CHK-0",
                    title="Resolve missing info & constraint conflicts",
                    action="Collect missing logs/criteria and resolve flagged policy conflicts.",
                    owner="triage-lead",
                    priority=ordered[0].severity if ordered else Severity.P1,
                    confidence=0.95,
                    risk_level=RiskLevel.MEDIUM,
                    requires_approval=bool(triage.contradictions),
                    approval_reason="Contradicting constraints require human resolution." if triage.contradictions else "",
                    verification="All gaps and conflicts documented as resolved.",
                    done_criteria="Written confirmation prior to production change.",
                )
            )
            order_num += 1

        for item in ordered:
            checklist.append(self._to_checklist_item(order_num, item, request.environment))
            order_num += 1
        return checklist

    @staticmethod
    def _to_checklist_item(order_num: int, item: TriagedTask, environment: str) -> ChecklistItem:
        safety = " Include pre-change snapshot." if item.irreversible_action else ""
        return ChecklistItem(
            order=order_num,
            id=item.sub_task_id,
            title=item.title,
            action=f"{item.mitigations[0]}{safety}",
            owner=item.recommended_owner,
            priority=item.severity,
            confidence=item.confidence,
            risk_level=item.risk_level,
            requires_approval=item.requires_human_approval,
            approval_reason=item.approval_reason,
            verification=item.verification_plan,
            done_criteria=f"{item.sub_task_id} verified in {environment} and closed.",
        )

    @staticmethod
    def _validate_and_parse(data: dict[str, Any]) -> RefinementResult:
        raw_checklist = data.get("checklist")
        raw_diff = data.get("self_correction_diff")
        if (
            not isinstance(raw_checklist, list)
            or not raw_checklist
            or not isinstance(raw_diff, list)
            or not isinstance(data.get("final_summary"), str)
        ):
            raise LLMAdapterError("Refiner response failed strict schema validation.")

        diffs: list[SelfCorrectionEntry] = []
        for entry in raw_diff:
            if not isinstance(entry, dict) or not isinstance(entry.get("after"), str):
                raise LLMAdapterError("Invalid self_correction_diff entry.")
            diffs.append(
                SelfCorrectionEntry(
                    target=str(entry.get("target", "Plan")),
                    before=str(entry.get("before", "")),
                    after=entry["after"],
                    why=str(entry.get("why", "")),
                )
            )

        checklist: list[ChecklistItem] = []
        for idx, entry in enumerate(raw_checklist, start=1):
            if not isinstance(entry, dict) or not isinstance(entry.get("title"), str):
                raise LLMAdapterError("Invalid checklist entry in refiner schema.")
            try:
                sev = Severity(str(entry.get("priority", "")).upper())
                risk = RiskLevel(str(entry.get("risk_level", "")).lower())
            except ValueError as exc:
                raise LLMAdapterError("Invalid severity/risk_level in refiner schema.") from exc
            checklist.append(
                ChecklistItem(
                    order=int(entry.get("order", idx)),
                    id=str(entry.get("id", f"CHK-{idx}")),
                    title=entry["title"],
                    action=str(entry.get("action", "")),
                    owner=str(entry.get("owner", "engineering")),
                    priority=sev,
                    confidence=round(max(0.0, min(1.0, float(entry.get("confidence", 0.8)))), 2),
                    risk_level=risk,
                    requires_approval=bool(entry.get("requires_approval", False)),
                    approval_reason=str(entry.get("approval_reason", "")),
                    verification=str(entry.get("verification", "Tests pass.")),
                    done_criteria=str(entry.get("done_criteria", "Verified.")),
                )
            )

        return RefinementResult(
            audit_findings=tuple(str(x) for x in data.get("audit_findings", []) if str(x).strip()) or ("Audited Stage 2 output.",),
            unverified_assumptions=tuple(str(x) for x in data.get("unverified_assumptions", []) if str(x).strip()),
            self_correction_diff=tuple(diffs),
            final_summary=data["final_summary"].strip(),
            checklist=tuple(checklist),
        )
