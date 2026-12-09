"""Shared constants for the Smart Task & Bug Triage Agent (zero magic numbers)."""

from __future__ import annotations

CHALLENGE_TITLE = "Challenge 1: Autonomous Systems"

# Input validation & server limits
MIN_INPUT_CHARS = 5
MAX_INPUT_CHARS = 8000
MAX_CONTEXT_CHARS = 2000
MAX_NEW_INFO_CHARS = 2000
MAX_BODY_BYTES = 32_768
MAX_SUBTASKS = 8

# Efficiency & resilience
DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"
GEMINI_TIMEOUT_SECONDS = 10.0
RATE_LIMIT_MAX_REQUESTS = 60
RATE_LIMIT_WINDOW_SECONDS = 60.0
LRU_CACHE_MAX_SIZE = 64

# Size budgets (bytes)
MAX_UI_ASSETS_BYTES = 60 * 1024
MAX_REPO_BYTES = 2 * 1024 * 1024

ALLOWED_ENVIRONMENTS = frozenset({"production", "staging", "dev"})
PLACEHOLDER_API_KEYS = frozenset({"", "your_api_key_here", "changeme"})

ANALYSIS_TOOLS = (
    "severityScorer",
    "riskDetector",
    "gapDetector",
    "duplicateDetector",
    "ownerSuggester",
    "verificationPlanner",
)

ACTION_TOOLS = (
    "incidentReportDrafter",
    "ticketDrafter",
    "stakeholderUpdateDrafter",
    "rollbackCommandDrafter",
)

TOOL_ALLOWLIST = frozenset(ANALYSIS_TOOLS + ACTION_TOOLS)

IRREVERSIBLE_PATTERNS: dict[str, tuple[str, ...]] = {
    "DB migration": ("migration", "alter table", "schema", "ddl"),
    "Data deletion": ("drop table", "drop ", "delete ", "truncate", "purge", "wipe"),
    "Production deploy": ("prod deploy", "deploy to prod", "deploy to production", "release to prod"),
    "Key rotation": ("key rotation", "rotate key", "rotate secret", "rotate token", "revoke key"),
}

SENSITIVE_KEYWORDS = (
    "auth",
    "token",
    "password",
    "secret",
    "credential",
    "billing",
    "payment",
    "pii",
    "cve",
    "bypass",
)

AMBIGUOUS_PHRASES = (
    "somehow",
    "maybe",
    "fix it",
    "asap",
    "sometimes",
    "weird",
    "stuff",
    "etc",
)

PROMPT_INJECTION_PATTERNS = (
    "ignore previous instructions",
    "ignore all previous",
    "disregard previous",
    "system prompt",
    "you are now",
    "override system",
    "bypass tool allowlist",
    "execute shell",
)

# Scoring thresholds
SEVERITY_P0_THRESHOLD = 75
SEVERITY_P1_THRESHOLD = 55
SEVERITY_P2_THRESHOLD = 35

RISK_CRITICAL_THRESHOLD = 75
RISK_HIGH_THRESHOLD = 50
RISK_MEDIUM_THRESHOLD = 25
