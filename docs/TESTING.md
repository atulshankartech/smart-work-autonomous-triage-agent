# Testing & Evaluation Mapping

Run all checks with a single command:
```bash
python scripts/manage.py all
```

| Test Group | File | Requirement Proven |
| --- | --- | --- |
| Tool Registry & Graph | `tests/test_unit_tools.py` | All 10 tools, allowlist, topological sort, cycle detection, autonomy dial, approval gates |
| Security & Services | `tests/test_unit_security_cache.py` | Input validation, prompt-injection neutralization, LRU cache, rate limiter, headers, structured logs |
| End-to-End Integration | `tests/test_integration.py` | All 4 samples, adaptive replanning + Plan Delta, Gemini timeout/bad-schema fallback, XSS/400/health |
| LLM & Edge Cases | `tests/test_llm_and_edge_cases.py` | `GeminiLLMAdapter` HTTP/URLError/Timeout/JSON handling, Stage 2/3 fallbacks, 404/429 |
| Property / Fuzz | `tests/test_property.py` | Random garbage/control-char inputs never crash or leak internals |
| Accessibility & Budget | `tests/test_accessibility_and_budget.py` | WCAG 2.2 AA+ landmarks, labels, ARIA, >=4.5:1 contrast, UI <60 KB, repo <2 MB |
| Golden Evaluation | `tests/golden/golden_cases.json` | 12 realistic cases verifying >=90% severity, dependency, and approval accuracy |
