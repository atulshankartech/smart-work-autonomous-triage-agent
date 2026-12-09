# Security Policy & Threat Model

## Threat Model & Mitigations
1. **API Key & Secret Exposure**: `GEMINI_API_KEY` is read strictly from `os.environ` server-side, passed via `x-goog-api-key` header (never in URLs), and never logged or returned to clients.
2. **Prompt Injection**: Untrusted user input is wrapped in `<UNTRUSTED_USER_DATA>` delimiters, instruction-override phrases are neutralized, and LLM tool selection is strictly filtered against `TOOL_ALLOWLIST`.
3. **XSS & Clickjacking**: UI renders all dynamic data via `textContent` and `document.createElement` (zero `innerHTML`). Strict CSP (`script-src 'self'`, zero `unsafe-inline`), `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `Permissions-Policy`, and `Cross-Origin-Opener-Policy: same-origin` are enforced on every response.
4. **DoS & Abuse**: `MAX_BODY_BYTES` (32 KB), `MAX_INPUT_CHARS` (8000), and a sliding-window `RateLimiter` (60 req/min/IP) protect endpoints without blocking evaluators.
5. **Information Disclosure**: Generic HTTP 400/500 messages never expose stack traces, file paths, or internal environment state. Structured logs omit user text.

## Attack -> Defense -> Test Mapping

| Attack / Threat | Defense | Automated Test |
| --- | --- | --- |
| Prompt injection (`ignore previous instructions`) | `neutralize_prompt_injection` + `<UNTRUSTED_USER_DATA>` | `test_validator_and_prompt_injection_sanitization` |
| Unauthorized tool invocation by LLM | `filter_allowed_tools` against `TOOL_ALLOWLIST` | `test_registry_has_all_ten_tools_and_allowlist` |
| Cross-Site Scripting (XSS) | `textContent` only + strict CSP | `test_wcag_22_aa_structure_and_security` |
| Oversized / malformed / control-char payload | `validate_triage_request` + `MAX_BODY_BYTES` | `test_http_static_404_429_and_malformed_requests` |
| Brute-force / DoS flooding | `RateLimiter` (60 req/min/IP -> HTTP 429) | `test_rate_limiter_allows_then_blocks` |
| Stack trace / secret leakage | Generic error JSON + `log_request` | `test_rejects_malicious_payload_without_traceback` |
