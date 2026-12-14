# Security Policy & Cloudflare Security Audit Summary

## Supported Versions

| Version | Supported |
| ------- | --------- |
| `1.0.x` | Yes |
| `< 1.0` | No |

## Cloudflare Security Audit (`cloudflare/security-audit-skill`)

An architectural and trust-boundary security audit was conducted using the official Cloudflare `security-audit` skill (`advise.cjs` + source-first unit review across all 4 units / 36 files).

### Remediated Findings

1. **DOM XSS via unvalidated scraped job URLs (`src/jobs_es/html.py`)**
   - **Risk:** Scraped `j.url` values were interpolated into `<a href="...">` inside both the client-side template literal and Python-side `history_rows` rendering without scheme validation, allowing `javascript:` or `data:` payloads if an upstream feed returned a malicious link.
   - **Fix:** Added `safe_http_url()` (Python) and `safeUrl()` (JS) enforcing `http:` / `https:` schemes with `#` fallback, added `noreferrer` on `target="_blank"` links, escaped `j.est_src`, `status_line`, `sec_opts`, `prov_opts`, and `chips`, and escaped `</` in embedded JSON (`status_json` and `jobs`).

2. **XML Entity Expansion / XXE / Oversized Feed (`src/jobs_es/sources/feinaactiva.py`)**
   - **Risk:** `xml.etree.ElementTree.fromstring()` parsed the remote SOC Feina Activa XML feed without size limits or `<!DOCTYPE` / `<!ENTITY` rejection.
   - **Fix:** Enforced a 10 MiB feed cap (`_MAX_XML_BYTES`) and explicitly rejected `<!DOCTYPE` and `<!ENTITY` declarations before parsing.

3. **HTTP Client Scheme, Redirect, Body Size & Log Injection (`src/jobs_es/httpclient.py`)**
   - **Risk:** `get()` / `post_json()` followed redirects without re-validating target schemes, buffered unbounded response bodies, and wrote unsanitized control characters into `fetch_log.jsonl`.
   - **Fix:** Added `_validate_url()` restricting requests and final redirect URLs to `http`/`https`, enforced `MAX_BODY_BYTES = 10 MiB`, and stripped ASCII control characters (`\x00-\x1f`, `\x7f`) in `_sanitize_log()`.

## Reporting a Vulnerability

Please open a private GitHub Security Advisory on `MgnumX/jobs-es` or contact the maintainer directly. Do not open public issues for unpatched vulnerabilities.
