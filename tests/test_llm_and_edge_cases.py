"""Comprehensive tests for GeminiLLMAdapter, live schema validation, cache hits, and HTTP edges."""

from __future__ import annotations

import io
import json
import os
import threading
import unittest
import urllib.error
import urllib.request
from unittest.mock import patch

from src.agent.models import AutonomyLevel
from src.agent.orchestrator import AutonomousTriageOrchestrator
from src.services.llm_adapter import GeminiLLMAdapter, LLMAdapterError
from src.services.rate_limiter import RateLimiter
from src.services.server import TriageRequestHandler, create_server
from api.index import app as vercel_wsgi_app
from src.services.validator import (
    InputValidationError,
    validate_new_information,
    validate_triage_request,
)


class _SequencedLLM:
    """Stub returning valid or stage-specific invalid schemas."""

    def __init__(self, responses: list[object]) -> None:
        self._responses = list(responses)

    @property
    def is_configured(self) -> bool:
        return True

    def generate_json(self, system_prompt: str, user_prompt: str) -> dict:
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item  # type: ignore[return-value]


class _FakeHTTPResponse:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload

    def read(self) -> bytes:
        return self._payload

    def __enter__(self) -> _FakeHTTPResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None


class LLMAdapterAndEdgeTests(unittest.TestCase):
    def test_llm_adapter_success_and_error_paths(self) -> None:
        unconfigured = GeminiLLMAdapter(api_key="")
        with self.assertRaises(LLMAdapterError):
            unconfigured.generate_json("sys", "usr")

        adapter = GeminiLLMAdapter(api_key="test-key-value", model="gemini-2.5-flash")
        self.assertEqual(adapter.model, "gemini-2.5-flash")
        self.assertTrue(adapter.is_configured)

        good_body = json.dumps(
            {"candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}}]}
        ).encode("utf-8")
        with patch("urllib.request.urlopen", return_value=_FakeHTTPResponse(good_body)):
            self.assertEqual(adapter.generate_json("sys", "usr"), {"ok": True})

        with patch("urllib.request.urlopen", side_effect=urllib.error.HTTPError("u", 503, "err", {}, None)):  # type: ignore[arg-type]
            with self.assertRaises(LLMAdapterError):
                adapter.generate_json("sys", "usr")

        with patch("urllib.request.urlopen", side_effect=urllib.error.URLError("down")):
            with self.assertRaises(LLMAdapterError):
                adapter.generate_json("sys", "usr")

        with patch("urllib.request.urlopen", side_effect=TimeoutError()):
            with self.assertRaises(LLMAdapterError):
                adapter.generate_json("sys", "usr")

        bad_json = json.dumps({"candidates": [{"content": {"parts": [{"text": "[]"}]}}]}).encode("utf-8")
        with patch("urllib.request.urlopen", return_value=_FakeHTTPResponse(bad_json)):
            with self.assertRaises(LLMAdapterError):
                adapter.generate_json("sys", "usr")

    def test_live_gemini_full_pipeline_and_stage_fallbacks(self) -> None:
        valid_planner = {
            "detected_input_type": "bug_report",
            "reasoning": "Decomposed via Gemini.",
            "sub_tasks": [
                {
                    "id": "T-1",
                    "title": "Fix checkout 503",
                    "category": "incident",
                    "description": "Production checkout timeout",
                    "dependencies": [],
                    "assigned_tools": ["severityScorer", "evilUnknownTool", "ticketDrafter"],
                }
            ],
        }
        valid_triage = {
            "items": [
                {
                    "sub_task_id": "T-1",
                    "title": "Fix checkout 503",
                    "category": "incident",
                    "severity": "P0",
                    "priority_score": 90,
                    "confidence": 0.92,
                    "why_priority": "Prod outage",
                    "risk_level": "high",
                    "risk_factors": ["Production"],
                    "mitigations": ["Canary"],
                    "missing_info": [],
                    "ambiguities": [],
                    "assumptions": ["Staging parity"],
                    "undetermined": [],
                    "dependencies": [],
                    "recommended_owner": "oncall-sre",
                    "verification_plan": "5xx < 0.1%",
                    "irreversible_action": False,
                    "requires_human_approval": True,
                    "approval_reason": "High prod risk",
                }
            ],
            "contradictions": [],
            "duplicates": [],
            "overall_risk": "high",
            "flagged_gaps": [],
            "undetermined_items": [],
            "summary": "Triaged via Gemini.",
        }
        valid_refiner = {
            "audit_findings": ["Verified rollback"],
            "unverified_assumptions": ["Traffic steady"],
            "self_correction_diff": [
                {"target": "T-1", "before": "No canary", "after": "Canary added", "why": "Safer"}
            ],
            "final_summary": "Refined via Gemini.",
            "checklist": [
                {
                    "order": 1,
                    "id": "T-1",
                    "title": "Fix checkout 503",
                    "action": "Deploy canary fix",
                    "owner": "oncall-sre",
                    "priority": "P0",
                    "confidence": 0.92,
                    "risk_level": "high",
                    "requires_approval": True,
                    "approval_reason": "Prod outage",
                    "verification": "5xx < 0.1%",
                    "done_criteria": "Closed",
                }
            ],
        }

        orch = AutonomousTriageOrchestrator(
            llm_adapter=_SequencedLLM([valid_planner, valid_triage, valid_refiner])  # type: ignore[arg-type]
        )
        req = validate_triage_request("Checkout 503 outage in production", prefer_live_llm=True)
        res = orch.run(req)
        self.assertEqual(res.engine_label, "Gemini")
        self.assertEqual(res.execution_mode, "live_gemini")
        self.assertEqual(res.planner.to_dict()["detected_input_type"], "bug_report")
        self.assertEqual(res.triage.to_dict()["overall_risk"], "high")
        self.assertEqual(res.refiner.to_dict()["final_summary"], "Refined via Gemini.")

        # Stage 2 invalid schema fallback & Stage 3 invalid schema fallback
        orch_s2_fail = AutonomousTriageOrchestrator(
            llm_adapter=_SequencedLLM([valid_planner, {"items": "bad"}])  # type: ignore[arg-type]
        )
        res_s2 = orch_s2_fail.run(req)
        self.assertEqual(res_s2.engine_label, "Offline")
        self.assertIn("Stage 2", res_s2.fallback_reason or "")

        orch_s3_fail = AutonomousTriageOrchestrator(
            llm_adapter=_SequencedLLM([valid_planner, valid_triage, {"checklist": []}])  # type: ignore[arg-type]
        )
        res_s3 = orch_s3_fail.run(req)
        self.assertEqual(res_s3.engine_label, "Offline")
        self.assertIn("Stage 3", res_s3.fallback_reason or "")

    def test_cache_hit_and_validator_all_type_errors(self) -> None:
        orch = AutonomousTriageOrchestrator(llm_adapter=GeminiLLMAdapter(api_key=""))
        req = validate_triage_request("Fix typo in docs", context=None, environment="dev", prefer_live_llm=False)
        first = orch.run(req)
        second = orch.run(req)
        self.assertIs(first, second)

        bad_calls = [
            {"raw_input": 123},
            {"raw_input": "Valid bug", "context": 456},
            {"raw_input": "Valid bug", "context": "x" * 2001},
            {"raw_input": "Valid bug", "environment": 789},
            {"raw_input": "Valid bug", "autonomy_level": 999},
            {"raw_input": "Valid bug", "prefer_live_llm": "yes"},
        ]
        for kwargs in bad_calls:
            with self.assertRaises(InputValidationError):
                validate_triage_request(**kwargs)  # type: ignore[arg-type]

        with self.assertRaises(InputValidationError):
            validate_new_information(123)
        with self.assertRaises(InputValidationError):
            validate_new_information("x" * 2001)

    def test_http_static_404_429_and_malformed_requests(self) -> None:
        captured: list[tuple[str, list[tuple[str, str]]]] = []

        def _start(status: str, headers: list[tuple[str, str]]) -> None:
            captured.append((status, headers))

        body = b"".join(vercel_wsgi_app({"REQUEST_METHOD": "GET", "PATH_INFO": "/api/health"}, _start))
        self.assertEqual(captured[0][0], "200 OK")
        self.assertEqual(json.loads(body.decode("utf-8"))["status"], "ok")
        triage_raw = json.dumps({"raw_input": "Checkout API 503 outage", "prefer_live_llm": False}).encode("utf-8")
        triage_body = b"".join(
            vercel_wsgi_app(
                {
                    "REQUEST_METHOD": "POST",
                    "PATH_INFO": "/api/triage",
                    "CONTENT_LENGTH": str(len(triage_raw)),
                    "wsgi.input": io.BytesIO(triage_raw),
                    "REMOTE_ADDR": "127.0.0.1",
                },
                _start,
            )
        )
        self.assertEqual(captured[1][0], "200 OK")
        self.assertIn("refiner", json.loads(triage_body.decode("utf-8")))
        os.environ["TRIAGE_QUIET_LOGS"] = "1"
        server = create_server(
            host="127.0.0.1",
            port=0,
            rate_limiter=RateLimiter(max_requests=3, window_seconds=60.0),
        )
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            for route in ("/styles.css", "/app.js"):
                with urllib.request.urlopen(f"http://127.0.0.1:{port}{route}") as resp:
                    self.assertEqual(resp.status, 200)

            with self.assertRaises(urllib.error.HTTPError) as e404:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/nonexistent")
            self.assertEqual(e404.exception.code, 404)

            # 1: Malformed JSON -> 400
            r1 = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/triage",
                data=b"{bad",
                method="POST",
                headers={"Content-Type": "application/json"},
            )
            with self.assertRaises(urllib.error.HTTPError) as e1:
                urllib.request.urlopen(r1)
            self.assertEqual(e1.exception.code, 400)

            # 2: Empty body -> 400
            r2 = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/triage",
                data=b"",
                method="POST",
                headers={"Content-Type": "application/json", "Content-Length": "0"},
            )
            with self.assertRaises(urllib.error.HTTPError) as e2:
                urllib.request.urlopen(r2)
            self.assertEqual(e2.exception.code, 400)

            # 3: Unknown POST endpoint -> 404
            r3 = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/unknown",
                data=b"{}",
                method="POST",
                headers={"Content-Type": "application/json"},
            )
            with self.assertRaises(urllib.error.HTTPError) as e3:
                urllib.request.urlopen(r3)
            self.assertEqual(e3.exception.code, 404)

            # 4: Rate limit exceeded -> 429
            r4 = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/triage",
                data=json.dumps({"raw_input": "Valid test input"}).encode("utf-8"),
                method="POST",
                headers={"Content-Type": "application/json"},
            )
            with self.assertRaises(urllib.error.HTTPError) as e4:
                urllib.request.urlopen(r4)
            self.assertEqual(e4.exception.code, 429)
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
