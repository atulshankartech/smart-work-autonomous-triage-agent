"""Vercel Python entrypoint delegating all UI and API routes to TriageRequestHandler."""

from __future__ import annotations

from src.services.server import TriageRequestHandler


class handler(TriageRequestHandler):  # noqa: N801 - Vercel requires lowercase 'handler'
    """Vercel serverless HTTP handler."""
