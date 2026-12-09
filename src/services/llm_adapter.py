"""Stage 4: Dual Execution Engine LLM Adapter (Gemini REST with 10s timeout + Offline fallback)."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any

from src.agent.constants import (
    DEFAULT_GEMINI_MODEL,
    GEMINI_TIMEOUT_SECONDS,
    PLACEHOLDER_API_KEYS,
)

_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"


class LLMAdapterError(RuntimeError):
    """Raised when a live Gemini request fails without exposing credentials."""


class GeminiLLMAdapter:
    """Reads GEMINI_API_KEY and GEMINI_MODEL strictly from environment variables."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        timeout_seconds: float = GEMINI_TIMEOUT_SECONDS,
    ) -> None:
        raw_key = api_key if api_key is not None else os.environ.get("GEMINI_API_KEY", "")
        self._api_key = raw_key.strip()
        raw_model = model if model is not None else os.environ.get("GEMINI_MODEL", DEFAULT_GEMINI_MODEL)
        self._model = raw_model.strip() or DEFAULT_GEMINI_MODEL
        self._timeout = timeout_seconds

    @property
    def is_configured(self) -> bool:
        """Return True only when a non-placeholder API key is set."""
        return bool(self._api_key) and self._api_key.lower() not in PLACEHOLDER_API_KEYS

    @property
    def model(self) -> str:
        return self._model

    def generate_json(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        """Call Gemini generateContent endpoint and enforce a JSON object response."""
        if not self.is_configured:
            raise LLMAdapterError("GEMINI_API_KEY is not configured.")

        request = self._build_request(system_prompt, user_prompt)
        raw_bytes = self._send_request(request)
        return self._parse_response(raw_bytes)

    def _build_request(self, system_prompt: str, user_prompt: str) -> urllib.request.Request:
        url = f"{_API_BASE}/{self._model}:generateContent"
        payload = {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"},
        }
        return urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": self._api_key,
            },
        )

    def _send_request(self, request: urllib.request.Request) -> bytes:
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            raise LLMAdapterError(f"Gemini API returned HTTP {exc.code}.") from None
        except urllib.error.URLError:
            raise LLMAdapterError("Unable to reach Gemini API endpoint.") from None
        except TimeoutError:
            raise LLMAdapterError("Gemini API request timed out.") from None

    @staticmethod
    def _parse_response(raw_bytes: bytes) -> dict[str, Any]:
        try:
            envelope = json.loads(raw_bytes.decode("utf-8"))
            text = envelope["candidates"][0]["content"]["parts"][0]["text"]
            parsed = json.loads(text)
            if not isinstance(parsed, dict):
                raise LLMAdapterError("Gemini response JSON was not an object.")
            return parsed
        except (KeyError, IndexError, TypeError, json.JSONDecodeError):
            raise LLMAdapterError("Gemini API returned an unexpected payload.") from None
