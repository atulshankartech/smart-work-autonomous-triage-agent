"""Zero-trust input validation, control-character sanitization, and prompt-injection defense."""

from __future__ import annotations

import re

from src.agent.constants import (
    ALLOWED_ENVIRONMENTS,
    MAX_CONTEXT_CHARS,
    MAX_INPUT_CHARS,
    MAX_NEW_INFO_CHARS,
    MIN_INPUT_CHARS,
    PROMPT_INJECTION_PATTERNS,
)
from src.agent.models import AutonomyLevel, TriageRequest

_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class InputValidationError(ValueError):
    """Raised when user input violates validation or sanitization rules."""


def sanitize_text(value: str) -> str:
    """Strip ASCII control characters (preserving tab/newline) and trim whitespace."""
    return _CONTROL_CHAR_RE.sub("", value).strip()


def neutralize_prompt_injection(value: str) -> tuple[str, tuple[str, ...]]:
    """Strip instruction-override phrases from untrusted user text."""
    flagged: list[str] = []
    sanitized = value
    for pattern in PROMPT_INJECTION_PATTERNS:
        regex = re.compile(re.escape(pattern), re.IGNORECASE)
        if regex.search(sanitized):
            flagged.append(pattern)
            sanitized = regex.sub("[sanitized-instruction]", sanitized)
    return sanitized.strip(), tuple(flagged)


def validate_triage_request(
    raw_input: object,
    context: object = "",
    environment: object = "production",
    autonomy_level: object = "draft_actions",
    prefer_live_llm: object = True,
) -> TriageRequest:
    """Validate types, character bounds, and sanitize input & prompt-injection strings."""
    if not isinstance(raw_input, str):
        raise InputValidationError("raw_input must be a string.")
    cleaned_input = sanitize_text(raw_input)
    if len(cleaned_input) < MIN_INPUT_CHARS:
        raise InputValidationError(
            f"Input must contain at least {MIN_INPUT_CHARS} non-whitespace characters."
        )
    if len(cleaned_input) > MAX_INPUT_CHARS:
        raise InputValidationError(
            f"Input exceeds maximum length of {MAX_INPUT_CHARS} characters."
        )

    cleaned_input, inj_input = neutralize_prompt_injection(cleaned_input)

    if context is None:
        context = ""
    if not isinstance(context, str):
        raise InputValidationError("context must be a string.")
    cleaned_context = sanitize_text(context)
    if len(cleaned_context) > MAX_CONTEXT_CHARS:
        raise InputValidationError(
            f"Context exceeds maximum length of {MAX_CONTEXT_CHARS} characters."
        )
    cleaned_context, inj_ctx = neutralize_prompt_injection(cleaned_context)

    if not isinstance(environment, str):
        raise InputValidationError("environment must be a string.")
    env_normalized = sanitize_text(environment).lower() or "production"
    if env_normalized not in ALLOWED_ENVIRONMENTS:
        raise InputValidationError("environment must be one of: production, staging, dev.")

    if not isinstance(autonomy_level, str):
        raise InputValidationError("autonomy_level must be a string.")
    try:
        autonomy_enum = AutonomyLevel(sanitize_text(autonomy_level).lower() or "draft_actions")
    except ValueError as exc:
        raise InputValidationError(
            "autonomy_level must be one of: suggest_only, draft_actions, auto_run_safe."
        ) from exc

    if not isinstance(prefer_live_llm, bool):
        raise InputValidationError("prefer_live_llm must be a boolean.")

    return TriageRequest(
        raw_input=cleaned_input,
        context=cleaned_context,
        environment=env_normalized,
        autonomy_level=autonomy_enum,
        prefer_live_llm=prefer_live_llm,
        sanitized_injections=inj_input + inj_ctx,
    )


def validate_new_information(new_info: object) -> str:
    """Validate and sanitize adaptive replanning update text."""
    if not isinstance(new_info, str):
        raise InputValidationError("new_information must be a string.")
    cleaned = sanitize_text(new_info)
    if len(cleaned) < MIN_INPUT_CHARS:
        raise InputValidationError(
            f"new_information must contain at least {MIN_INPUT_CHARS} characters."
        )
    if len(cleaned) > MAX_NEW_INFO_CHARS:
        raise InputValidationError(
            f"new_information exceeds maximum length of {MAX_NEW_INFO_CHARS} characters."
        )
    neutralized, _ = neutralize_prompt_injection(cleaned)
    return neutralized
