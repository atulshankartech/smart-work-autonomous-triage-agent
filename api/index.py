"""Vercel Python WSGI entrypoint serving UI assets and autonomous triage APIs."""

from __future__ import annotations

import json
from typing import Any, Callable, Iterable

from src.agent.constants import CHALLENGE_TITLE, MAX_BODY_BYTES
from src.agent.orchestrator import AutonomousTriageOrchestrator
from src.services.llm_adapter import GeminiLLMAdapter
from src.services.rate_limiter import RateLimiter
from src.services.server import SECURITY_HEADERS, UI_DIR
from src.services.validator import (
    InputValidationError,
    validate_new_information,
    validate_triage_request,
)

_STATIC_ROUTES: dict[str, tuple[str, str]] = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
}

_ORCHESTRATOR = AutonomousTriageOrchestrator()
_RATE_LIMITER = RateLimiter()


def _respond(
    start_response: Callable[..., Any],
    status: str,
    content_type: str,
    body: bytes,
    extra_headers: dict[str, str] | None = None,
) -> list[bytes]:
    headers = [
        ("Content-Type", content_type),
        ("Content-Length", str(len(body))),
        *SECURITY_HEADERS.items(),
    ]
    if extra_headers:
        headers.extend(extra_headers.items())
    start_response(status, headers)
    return [body]


def _json_response(
    start_response: Callable[..., Any],
    status: str,
    payload: dict[str, Any],
    extra_headers: dict[str, str] | None = None,
) -> list[bytes]:
    body = json.dumps(payload).encode("utf-8")
    return _respond(start_response, status, "application/json; charset=utf-8", body, extra_headers)


def _read_json_body(environ: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    try:
        length = int(environ.get("CONTENT_LENGTH") or "0")
    except ValueError:
        return None, "Invalid Content-Length."
    if length <= 0 or length > MAX_BODY_BYTES:
        return None, f"Request body must be 1 to {MAX_BODY_BYTES} bytes."
    try:
        raw = environ["wsgi.input"].read(length)
        parsed = json.loads(raw.decode("utf-8"))
    except (KeyError, UnicodeDecodeError, json.JSONDecodeError):
        return None, "Malformed JSON payload."
    if not isinstance(parsed, dict):
        return None, "JSON payload must be an object."
    return parsed, None


def app(environ: dict[str, Any], start_response: Callable[..., Any]) -> Iterable[bytes]:
    """WSGI application entrypoint for Vercel Python runtime."""
    method = str(environ.get("REQUEST_METHOD", "GET")).upper()
    path = (str(environ.get("PATH_INFO", "/")) or "/").split("?", 1)[0]

    if method == "GET":
        if path in {"/api/health", "/health"}:
            return _json_response(
                start_response,
                "200 OK",
                {
                    "status": "ok",
                    "challenge": CHALLENGE_TITLE,
                    "engine_label": "Gemini" if GeminiLLMAdapter().is_configured else "Offline",
                    "gemini_configured": GeminiLLMAdapter().is_configured,
                },
            )
        if path in _STATIC_ROUTES:
            filename, content_type = _STATIC_ROUTES[path]
            target = (UI_DIR / filename).resolve()
            if str(target).startswith(str(UI_DIR.resolve())) and target.is_file():
                return _respond(start_response, "200 OK", content_type, target.read_bytes())
        return _json_response(start_response, "404 Not Found", {"error": "Endpoint not found."})

    if method == "POST":
        if path not in {"/api/triage", "/api/replan"}:
            return _json_response(start_response, "404 Not Found", {"error": "Endpoint not found."})
        forwarded = str(environ.get("HTTP_X_FORWARDED_FOR", "")).split(",")[0].strip()
        client_ip = forwarded or str(environ.get("REMOTE_ADDR", "unknown"))
        allowed, retry_after = _RATE_LIMITER.allow(client_ip)
        if not allowed:
            return _json_response(
                start_response,
                "429 Too Many Requests",
                {"error": "Rate limit exceeded. Please retry shortly."},
                {"Retry-After": str(retry_after)},
            )
        payload, err = _read_json_body(environ)
        if err is not None or payload is None:
            return _json_response(start_response, "400 Bad Request", {"error": err or "Invalid body."})
        try:
            req = validate_triage_request(
                raw_input=payload.get("raw_input", ""),
                context=payload.get("context", ""),
                environment=payload.get("environment", "production"),
                autonomy_level=payload.get("autonomy_level", "draft_actions"),
                prefer_live_llm=payload.get("prefer_live_llm", True),
            )
            if path == "/api/triage":
                return _json_response(start_response, "200 OK", _ORCHESTRATOR.run(req).to_dict())
            if path == "/api/replan":
                new_info = validate_new_information(payload.get("new_information", ""))
                initial = _ORCHESTRATOR.run(req)
                return _json_response(start_response, "200 OK", _ORCHESTRATOR.replan(initial, new_info).to_dict())
            return _json_response(start_response, "404 Not Found", {"error": "Endpoint not found."})
        except InputValidationError as exc:
            return _json_response(start_response, "400 Bad Request", {"error": str(exc)})
        except Exception:
            return _json_response(start_response, "500 Internal Server Error", {"error": "Unable to process request."})

    return _json_response(start_response, "405 Method Not Allowed", {"error": "Method not allowed."})
