"""Unit tests for all 10 tools, dependency graph, cycle detection, refiner, and autonomy dial."""

from __future__ import annotations

import unittest

from src.agent.graph import resolve_execution_order
from src.agent.models import (
    AutonomyLevel,
    ItemCategory,
    RiskLevel,
    Severity,
    SubTask,
    TriageRequest,
)
from src.agent.orchestrator import AutonomousTriageOrchestrator
from src.agent.tool_registry import (
    build_tool_registry,
    filter_allowed_tools,
    run_duplicate_detector,
    run_gap_detector,
    run_incident_report_drafter,
    run_owner_suggester,
    run_risk_detector,
    run_rollback_command_drafter,
    run_severity_scorer,
    run_stakeholder_update_drafter,
    run_ticket_drafter,
    run_verification_planner,
)
from src.services.llm_adapter import GeminiLLMAdapter
from src.services.validator import validate_triage_request


class ToolRegistryAndGraphTests(unittest.TestCase):
    def test_registry_has_all_ten_tools_and_allowlist(self) -> None:
        registry = build_tool_registry()
        self.assertEqual(len(registry), 10)
        filtered = filter_allowed_tools(["severityScorer", "evilShellTool", "ticketDrafter"])
        self.assertEqual(filtered, ("severityScorer", "ticketDrafter"))

    def test_dependency_graph_sorting_and_cycle_detection(self) -> None:
        tasks = (
            SubTask("T-1", "Step 1", ItemCategory.BUG, "First", dependencies=("T-2",)),
            SubTask("T-2", "Step 2", ItemCategory.BUG, "Second", dependencies=("T-1",)),
            SubTask("T-3", "Step 3", ItemCategory.DOCS, "Third", dependencies=()),
        )
        order, cycles = resolve_execution_order(tasks)
        self.assertEqual(set(order), {"T-1", "T-2", "T-3"})
        self.assertTrue(len(cycles) >= 1)

    def test_all_analysis_and_dry_run_action_tools(self) -> None:
        req = TriageRequest("Auth token bypass in prod", "Need fix ASAP", "production")
        task = SubTask(
            "T-1",
            "Auth token bypass vulnerability",
            ItemCategory.SECURITY,
            "Auth token bypass in production DB migration",
        )

        sev = run_severity_scorer(task, req)
        self.assertEqual(sev["severity"], Severity.P0)
        self.assertGreaterEqual(sev["confidence"], 0.6)

        risk = run_risk_detector(task, req)
        self.assertEqual(risk["risk_level"], RiskLevel.CRITICAL)
        self.assertTrue(risk["irreversible_action"])
        self.assertTrue(risk["requires_human_approval"])

        gaps = run_gap_detector(task, req)
        self.assertTrue(len(gaps["missing_info"]) >= 1)
        self.assertTrue(len(gaps["undetermined"]) >= 1)

        dups = run_duplicate_detector(
            (
                task,
                SubTask("T-2", "Auth token bypass vulnerability duplicate", ItemCategory.SECURITY, "Same"),
            )
        )
        self.assertEqual(len(dups), 1)
        self.assertEqual(run_owner_suggester(task), "security-identity-team")
        self.assertIn("production", run_verification_planner(task, req))

        a1 = run_incident_report_drafter(task, Severity.P0)
        a2 = run_ticket_drafter(task, "security-identity-team", Severity.P0)
        a3 = run_stakeholder_update_drafter(task, Severity.P0)
        a4 = run_rollback_command_drafter(task, req)
        for art in (a1, a2, a3, a4):
            self.assertTrue(art.dry_run)
            self.assertIn("DRY-RUN", art.content)

    def test_autonomy_dial_and_irreversible_approval_gate(self) -> None:
        orch = AutonomousTriageOrchestrator(llm_adapter=GeminiLLMAdapter(api_key=""))

        suggest_req = validate_triage_request(
            raw_input="Run billing database schema migration in production",
            autonomy_level="suggest_only",
            prefer_live_llm=False,
        )
        suggest_res = orch.run(suggest_req)
        self.assertEqual(suggest_res.autonomy_level, AutonomyLevel.SUGGEST_ONLY)
        self.assertEqual(len(suggest_res.triage.items[0].artifacts), 0)
        self.assertTrue(suggest_res.triage.items[0].requires_human_approval)

        auto_req = validate_triage_request(
            raw_input="Run billing database schema migration in production",
            autonomy_level="auto_run_safe",
            prefer_live_llm=False,
        )
        auto_res = orch.run(auto_req)
        self.assertTrue(len(auto_res.triage.items[0].artifacts) >= 1)
        # Even in auto_run_safe, irreversible DB migration MUST require human approval
        self.assertTrue(auto_res.triage.items[0].requires_human_approval)
        self.assertIn("DB migration", auto_res.triage.items[0].approval_reason)
        self.assertTrue(len(auto_res.refiner.self_correction_diff) >= 1)


if __name__ == "__main__":
    unittest.main()
