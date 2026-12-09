"""Structured JSON logger with request IDs and zero user-text or secret logging."""

from __future__ import annotations

import json
import os
import sys
import uuid


def new_request_id() -> str:
    """Generate a short correlation request ID."""
    return uuid.uuid4().hex[:12]


def log_request(
    request_id: str,
    method: str,
    path: str,
    status: int,
    duration_ms: int,
) -> None:
    """Emit a structured JSON log entry containing zero user text or secrets."""
    if os.environ.get("TRIAGE_QUIET_LOGS", "").lower() in {"1", "true"}:
        return
    record = {
        "request_id": request_id,
        "method": method,
        "path": path,
        "status": status,
        "duration_ms": duration_ms,
    }
    sys.stdout.write(json.dumps(record) + "\n")
    sys.stdout.flush()
