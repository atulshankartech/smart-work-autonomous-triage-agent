"""Allowlisted registry of typed analysis and dry-run action tools."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from src.agent.constants import (
    AMBIGUOUS_PHRASES,
    IRREVERSIBLE_PATTERNS,
    RISK_CRITICAL_THRESHOLD,
    RISK_HIGH_THRESHOLD,
    RISK_MEDIUM_THRESHOLD,
    SENSITIVE_KEYWORDS,
    SEVERITY_P0_THRESHOLD,
    SEVERITY_P1_THRESHOLD,
    SEVERITY_P2_THRESHOLD,
    TOOL_ALLOWLIST,
)
from src.agent.models import (
    DryRunArtifact,
    ItemCategory,
    RiskLevel,
    Severity,
    SubTask,
    TriageRequest,
)


class DisallowedToolError(ValueError):
    """Raised when an unknown or non-allowlisted tool name is requested."""


@dataclass(frozen=True)
class ToolDefinition:
    """Metadata and callable for a registered tool."""

    name: str
    kind: str  # "analysis" | "action_dry_run"
    description: str
    handler: Callable[..., Any]


def run_severity_scorer(task: SubTask, request: TriageRequest) -> dict[str, Any]:
    """Score severity (P0-P3), priority score, confidence, and rationale."""
    text = f"{task.title} {task.description} {request.context}".lower()
    score = 20
    reasons: list[str] = []

    if task.category == ItemCategory.SECURITY:
        score += 45
        reasons.append("security category (+45)")
    elif task.category == ItemCategory.INCIDENT:
        score += 40
        reasons.append("active incident (+40)")
    elif task.category == ItemCategory.BUG:
        score += 20
        reasons.append("defect impact (+20)")

    if request.environment == "production":
        score += 20
        reasons.append("production environment (+20)")
    if any(kw in text for kw in SENSITIVE_KEYWORDS):
        score += 15
        reasons.append("auth/billing/PII surface (+15)")
    if any(kw in text for kw in ("outage", "503", "500", "data loss", "auth bypass")):
        score += 10
        reasons.append("critical failure signal (+10)")

    severity = _score_to_severity(score)
    confidence = _compute_confidence(task, request, text)
    why = f"Assigned {severity.value} ({min(100, score)}/100) due to: {', '.join(reasons) or 'standard priority'}."
    return {
        "severity": severity,
        "priority_score": min(100, score),
        "confidence": confidence,
        "why_priority": why,
    }


def run_risk_detector(task: SubTask, request: TriageRequest) -> dict[str, Any]:
    """Detect operational/security risks, irreversible actions, and mitigations."""
    text = f"{task.title} {task.description} {request.context}".lower()
    risk_score = 10
    factors: list[str] = []
    mitigations: list[str] = []
    irreversible_reasons: list[str] = []

    if request.environment == "production":
        risk_score += 25
        factors.append("Targets production environment.")
        mitigations.append("Validate fix in staging and deploy via canary rollout.")

    if task.category == ItemCategory.SECURITY:
        risk_score += 40
        factors.append("Security vulnerability or credential exposure.")
        mitigations.append("Require security review before publishing patch.")
    elif task.category == ItemCategory.INCIDENT:
        risk_score += 30
        factors.append("Active service degradation.")
        mitigations.append("Prepare traffic shift or immediate rollback.")

    for label, keywords in IRREVERSIBLE_PATTERNS.items():
        if any(kw in text for kw in keywords):
            risk_score += 25
            irreversible_reasons.append(label)
            factors.append(f"Irreversible operation detected: {label}.")
            mitigations.append(f"Require pre-change backup/checkpoint before {label.lower()}.")

    if any(kw in text for kw in SENSITIVE_KEYWORDS):
        risk_score += 15
        factors.append("Touches auth, billing, or PII surface.")
        mitigations.append("Run security & regression suite.")

    risk_level = _score_to_risk(risk_score)
    irreversible = bool(irreversible_reasons)
    requires_approval = irreversible or risk_level in {RiskLevel.HIGH, RiskLevel.CRITICAL}
    approval_reason = (
        f"Irreversible action ({', '.join(irreversible_reasons)})"
        if irreversible
        else (f"{risk_level.value.upper()} operational risk in {request.environment}" if requires_approval else "")
    )
    return {
        "risk_level": risk_level,
        "risk_factors": tuple(factors) or ("Contained scope with low operational blast radius.",),
        "mitigations": tuple(dict.fromkeys(mitigations)) or ("Run automated unit and integration tests.",),
        "irreversible_action": irreversible,
        "requires_human_approval": requires_approval,
        "approval_reason": approval_reason,
    }


def run_gap_detector(task: SubTask, request: TriageRequest) -> dict[str, Any]:
    """Detect missing information, ambiguities, assumptions, and undetermined items."""
    text = f"{task.title} {task.description} {request.context}".lower()
    missing: list[str] = []
    assumptions: list[str] = []
    undetermined: list[str] = []

    if task.category in {ItemCategory.BUG, ItemCategory.INCIDENT} and not any(
        kw in text for kw in ("repro", "steps", "traceback", "stack", "500", "503")
    ):
        missing.append(f"{task.id}: Missing reproduction steps or error logs.")
        undetermined.append(f"{task.id}: Exact root-cause stack trace not provided.")

    if not any(kw in text for kw in ("expected", "should", "criteria", "acceptance")):
        missing.append(f"{task.id}: Expected behavior / acceptance criteria unspecified.")
        assumptions.append(f"{task.id}: Assumed default SLO/success criteria apply.")

    if "owner" not in text and "team" not in text:
        undetermined.append(f"{task.id}: Exact on-call owner not named in raw input.")

    hits = [p for p in AMBIGUOUS_PHRASES if p in text]
    ambiguities = (f"Ambiguous phrasing ({', '.join(hits)}); clarify concrete scope.",) if hits else ()
    return {
        "missing_info": tuple(missing),
        "ambiguities": ambiguities,
        "assumptions": tuple(assumptions) or ("Assumed staging mirrors production configuration.",),
        "undetermined": tuple(undetermined),
    }


def run_duplicate_detector(tasks: tuple[SubTask, ...]) -> tuple[str, ...]:
    """Detect overlapping or duplicate sub-tasks by normalized keyword overlap."""
    duplicates: list[str] = []
    token_sets: list[tuple[str, set[str]]] = []
    for task in tasks:
        tokens = {w for w in task.title.lower().split() if len(w) > 3}
        for prev_id, prev_tokens in token_sets:
            overlap = tokens & prev_tokens
            if len(overlap) >= 3:
                duplicates.append(f"{task.id} overlaps with {prev_id} ({', '.join(sorted(overlap)[:3])}).")
        token_sets.append((task.id, tokens))
    return tuple(duplicates)


def run_owner_suggester(task: SubTask) -> str:
    """Suggest an owning engineering team based on category and keywords."""
    text = f"{task.title} {task.description}".lower()
    if task.category == ItemCategory.SECURITY or "auth" in text:
        return "security-identity-team"
    if "billing" in text or "payment" in text or "checkout" in text:
        return "payments-team"
    if "database" in text or "migration" in text or "schema" in text:
        return "data-platform-team"
    return {
        ItemCategory.INCIDENT: "oncall-sre",
        ItemCategory.BUG: "backend-engineering",
        ItemCategory.FEATURE: "product-engineering",
        ItemCategory.CHORE: "platform-engineering",
        ItemCategory.DOCS: "devrel-team",
    }.get(task.category, "core-engineering")


def run_verification_planner(task: SubTask, request: TriageRequest) -> str:
    """Generate a concrete verification plan tailored to category and environment."""
    if task.category == ItemCategory.SECURITY:
        return f"Verify security regression test passes and audit logs show zero bypass in {request.environment}."
    if task.category == ItemCategory.INCIDENT:
        return f"Confirm HTTP 5xx error rate < 0.1% and latency within SLO in {request.environment}."
    if task.category == ItemCategory.DOCS:
        return "Verify markdown links and CLI examples render cleanly."
    return f"Run unit + integration tests and confirm acceptance criteria in {request.environment}."


def run_incident_report_drafter(task: SubTask, severity: Severity) -> DryRunArtifact:
    """DRY-RUN: Draft a structured incident report template."""
    content = (
        f"[DRY-RUN INCIDENT BRIEF]\n"
        f"ID: {task.id} | Severity: {severity.value}\n"
        f"Summary: {task.title}\n"
        f"Impact: Service degradation reported ({task.description})\n"
        f"Next Step: Confirm telemetry, assign incident commander, verify mitigation."
    )
    return DryRunArtifact("incidentReportDrafter", task.id, f"Incident Brief ({task.id})", content)


def run_ticket_drafter(task: SubTask, owner: str, severity: Severity) -> DryRunArtifact:
    """DRY-RUN: Draft an engineering issue ticket."""
    content = (
        f"[DRY-RUN TICKET DRAFT]\n"
        f"Title: [{severity.value}] {task.title}\n"
        f"Assignee Team: {owner}\n"
        f"Category: {task.category.value}\n"
        f"Description: {task.description}"
    )
    return DryRunArtifact("ticketDrafter", task.id, f"Ticket Draft ({task.id})", content)


def run_stakeholder_update_drafter(task: SubTask, severity: Severity) -> DryRunArtifact:
    """DRY-RUN: Draft a concise stakeholder status update."""
    content = (
        f"[DRY-RUN STAKEHOLDER UPDATE]\n"
        f"Status: Investigating {severity.value} item {task.id} — {task.title}.\n"
        f"Customer Impact: Monitoring mitigation; next update in 30 minutes."
    )
    return DryRunArtifact("stakeholderUpdateDrafter", task.id, f"Status Update ({task.id})", content)


def run_rollback_command_drafter(task: SubTask, request: TriageRequest) -> DryRunArtifact:
    """DRY-RUN: Draft a safe, non-executed rollback plan template."""
    content = (
        f"[DRY-RUN ROLLBACK PLAN — DO NOT AUTO-EXECUTE]\n"
        f"Target: {task.id} ({request.environment})\n"
        f"1. Verify snapshot/release tag prior to change.\n"
        f"2. Run: # gcloud run services update-traffic <service> --to-revisions=PREVIOUS=100\n"
        f"3. Confirm health check /api/health returns 200 OK."
    )
    return DryRunArtifact("rollbackCommandDrafter", task.id, f"Rollback Runbook ({task.id})", content)


def build_tool_registry() -> dict[str, ToolDefinition]:
    """Return the strictly allowlisted registry of analysis and dry-run action tools."""
    defs = [
        ToolDefinition("severityScorer", "analysis", "Scores P0-P3 severity and confidence.", run_severity_scorer),
        ToolDefinition("riskDetector", "analysis", "Detects operational/irreversible risks.", run_risk_detector),
        ToolDefinition("gapDetector", "analysis", "Flags missing info, assumptions, undetermined items.", run_gap_detector),
        ToolDefinition("duplicateDetector", "analysis", "Finds overlapping sub-tasks.", run_duplicate_detector),
        ToolDefinition("ownerSuggester", "analysis", "Routes task to owning team.", run_owner_suggester),
        ToolDefinition("verificationPlanner", "analysis", "Plans concrete verification criteria.", run_verification_planner),
        ToolDefinition("incidentReportDrafter", "action_dry_run", "Drafts incident brief (dry-run).", run_incident_report_drafter),
        ToolDefinition("ticketDrafter", "action_dry_run", "Drafts issue ticket (dry-run).", run_ticket_drafter),
        ToolDefinition("stakeholderUpdateDrafter", "action_dry_run", "Drafts stakeholder update (dry-run).", run_stakeholder_update_drafter),
        ToolDefinition("rollbackCommandDrafter", "action_dry_run", "Drafts rollback runbook (dry-run).", run_rollback_command_drafter),
    ]
    return {tool.name: tool for tool in defs if tool.name in TOOL_ALLOWLIST}


def filter_allowed_tools(tool_names: list[str] | tuple[str, ...]) -> tuple[str, ...]:
    """Filter candidate tool names strictly against TOOL_ALLOWLIST."""
    return tuple(name for name in tool_names if name in TOOL_ALLOWLIST)


def _score_to_severity(score: int) -> Severity:
    if score >= SEVERITY_P0_THRESHOLD:
        return Severity.P0
    if score >= SEVERITY_P1_THRESHOLD:
        return Severity.P1
    if score >= SEVERITY_P2_THRESHOLD:
        return Severity.P2
    return Severity.P3


def _score_to_risk(score: int) -> RiskLevel:
    if score >= RISK_CRITICAL_THRESHOLD:
        return RiskLevel.CRITICAL
    if score >= RISK_HIGH_THRESHOLD:
        return RiskLevel.HIGH
    if score >= RISK_MEDIUM_THRESHOLD:
        return RiskLevel.MEDIUM
    return RiskLevel.LOW


def _compute_confidence(task: SubTask, request: TriageRequest, text: str) -> float:
    conf = 0.62
    if len(task.description) > 25:
        conf += 0.12
    if request.context:
        conf += 0.10
    if any(kw in text for kw in ("500", "503", "repro", "steps", "expected")):
        conf += 0.10
    return round(min(0.97, conf), 2)
