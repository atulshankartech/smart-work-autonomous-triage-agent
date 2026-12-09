"""Zero-trust HTTP server for the Smart Task & Bug Triage Agent."""

from __future__ import annotations

from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import time
from typing import Any

from src.agent.constants import CHALLENGE_TITLE, MAX_BODY_BYTES
from src.agent.orchestrator import AutonomousTriageOrchestrator
from src.services.llm_adapter import GeminiLLMAdapter
from src.services.logger import log_request, new_request_id
from src.services.rate_limiter import RateLimiter
from src.services.validator import (
    InputValidationError,
    validate_new_information,
    validate_triage_request,
)

UI_DIR = Path(__file__).resolve().parent.parent / "ui"

_STATIC_ROUTES: dict[str, tuple[str, str]] = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
}

SECURITY_HEADERS: dict[str, str] = {
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self'; "
        "img-src 'self' data:; object-src 'none'; base-uri 'self'; frame-ancestors 'none';"
    ),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "geolocation=(), microphone=(), camera=()",
    "Cross-Origin-Opener-Policy": "same-origin",
}

_SHARED_ORCHESTRATOR = AutonomousTriageOrchestrator()
_SHARED_RATE_LIMITER = RateLimiter()


class TriageRequestHandler(BaseHTTPRequestHandler):
    """Serves static UI assets and JSON APIs with strict security headers and rate limits."""

    server_version = "AutonomousTriageAgent/2.0"
    rate_limiter = _SHARED_RATE_LIMITER
    orchestrator = _SHARED_ORCHESTRATOR

    def log_message(self, format: str, *args: Any) -> None:
        return  # Replaced by structured JSON log_request without user text.

    def _write_headers(
        self,
        status: HTTPStatus,
        content_type: str,
        length: int,
        extra: dict[str, str] | None = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        for key, value in SECURITY_HEADERS.items():
            self.send_header(key, value)
        if extra:
            for key, value in extra.items():
                self.send_header(key, value)
        self.end_headers()

    def _send_json(
        self,
        status: HTTPStatus,
        payload: dict[str, Any],
        extra_headers: dict[str, str] | None = None,
    ) -> int:
        body = json.dumps(payload).encode("utf-8")
        self._write_headers(status, "application/json; charset=utf-8", len(body), extra_headers)
        self.wfile.write(body)
        return int(status)

    def _send_static(self, filename: str, content_type: str) -> int:
        target = (UI_DIR / filename).resolve()
        if not str(target).startswith(str(UI_DIR.resolve())) or not target.is_file():
            return self._send_json(HTTPStatus.NOT_FOUND, {"error": "Resource not found."})
        data = target.read_bytes()
        self._write_headers(HTTPStatus.OK, content_type, len(data))
        self.wfile.write(data)
        return int(HTTPStatus.OK)

    def do_GET(self) -> None:
        req_id, start = new_request_id(), time.perf_counter()
        path = self.path.split("?", 1)[0]
        if path in {"/api/health", "/health"}:
            status = self._send_json(
                HTTPStatus.OK,
                {
                    "status": "ok",
                    "challenge": CHALLENGE_TITLE,
                    "engine_label": "Gemini" if GeminiLLMAdapter().is_configured else "Offline",
                    "gemini_configured": GeminiLLMAdapter().is_configured,
                },
            )
        elif path in _STATIC_ROUTES:
            filename, content_type = _STATIC_ROUTES[path]
            status = self._send_static(filename, content_type)
        else:
            status = self._send_json(HTTPStatus.NOT_FOUND, {"error": "Endpoint not found."})
        log_request(req_id, "GET", path, status, max(1, int((time.perf_counter() - start) * 1000)))

    def do_POST(self) -> None:
        req_id, start = new_request_id(), time.perf_counter()
        path = self.path.split("?", 1)[0]
        client_ip = self.client_address[0] if self.client_address else "unknown"
        allowed, retry_after = self.rate_limiter.allow(client_ip)
        if not allowed:
            status = self._send_json(
                HTTPStatus.TOO_MANY_REQUESTS,
                {"error": "Rate limit exceeded. Please retry shortly."},
                extra_headers={"Retry-After": str(retry_after)},
            )
            log_request(req_id, "POST", path, status, max(1, int((time.perf_counter() - start) * 1000)))
            return

        if path == "/api/triage":
            status = self._handle_triage()
        elif path == "/api/replan":
            status = self._handle_replan()
        else:
            status = self._send_json(HTTPStatus.NOT_FOUND, {"error": "Endpoint not found."})
        log_request(req_id, "POST", path, status, max(1, int((time.perf_counter() - start) * 1000)))

    def _handle_triage(self) -> int:
        payload = self._read_json_body()
        if payload is None:
            return int(HTTPStatus.BAD_REQUEST)
        try:
            req = validate_triage_request(
                raw_input=payload.get("raw_input", ""),
                context=payload.get("context", ""),
                environment=payload.get("environment", "production"),
                autonomy_level=payload.get("autonomy_level", "draft_actions"),
                prefer_live_llm=payload.get("prefer_live_llm", True),
            )
            result = self.orchestrator.run(req)
            return self._send_json(HTTPStatus.OK, result.to_dict())
        except InputValidationError as exc:
            return self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        except Exception:
            return self._send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {"error": "Unable to process triage request."},
            )

    def _handle_replan(self) -> int:
        payload = self._read_json_body()
        if payload is None:
            return int(HTTPStatus.BAD_REQUEST)
        try:
            req = validate_triage_request(
                raw_input=payload.get("raw_input", ""),
                context=payload.get("context", ""),
                environment=payload.get("environment", "production"),
                autonomy_level=payload.get("autonomy_level", "draft_actions"),
                prefer_live_llm=payload.get("prefer_live_llm", True),
            )
            new_info = validate_new_information(payload.get("new_information", ""))
            initial = self.orchestrator.run(req)
            replanned = self.orchestrator.replan(initial, new_info)
            return self._send_json(HTTPStatus.OK, replanned.to_dict())
        except InputValidationError as exc:
            return self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        except Exception:
            return self._send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {"error": "Unable to process replan request."},
            )

    def _read_json_body(self) -> dict[str, Any] | None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid Content-Length."})
            return None
        if length <= 0 or length > MAX_BODY_BYTES:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": f"Request body must be 1 to {MAX_BODY_BYTES} bytes."},
            )
            return None
        try:
            parsed = json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Malformed JSON payload."})
            return None
        if not isinstance(parsed, dict):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "JSON payload must be an object."})
            return None
        return parsed


def create_server(
    host: str = "127.0.0.1",
    port: int = 8080,
    rate_limiter: RateLimiter | None = None,
) -> ThreadingHTTPServer:
    """Create a configured ThreadingHTTPServer instance."""
    class BoundHandler(TriageRequestHandler):
        pass

    if rate_limiter is not None:
        BoundHandler.rate_limiter = rate_limiter
    return ThreadingHTTPServer((host, port), BoundHandler)


def main() -> None:
    """Run the web server on HOST:PORT."""
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8080"))
    server = create_server(host=host, port=port)
    print(f"Smart Task & Bug Triage Agent listening on http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
