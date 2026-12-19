# Changelog

## Unreleased

- **Import bottleneck fixed (1.86x, proven identical):** new `db.upsert_many()` batched import path (chunked SELECT per 500 ids + single `executemany` INSERT + one timestamp per batch + intra-batch duplicate merge) used by the CLI; merge semantics extracted verbatim into `_merge_updates()` shared with `upsert()`. `Job.row()` canonicalizes the URL once instead of twice (~32.5 ms saved per 5K-row import). Measured 119.2 ms → 64.2 ms on a fixed 5,052-row dataset (median of 3, Ryzen 7 5825U, 2026-12-18). Golden-file parity vs pre-change code: 1,912 rows identical cell-for-cell. New `tests/test_import_integrity.py` (7 tests: old/new parity, no duplicates on re-import, salary invariants incl. None-never-0 and re-import fixed point, evidence rule preserved); suite 128 passed, 0 regressions. Case study: `CASE_STUDY_IMPORT_BOTTLENECK.md`. Benchmark harness: `benchmarks/import_bench.py` + deterministic `benchmarks/fixed_set.py`.

## v1.0.0 - 2026-12-14

- **New Sources:** Added `feinaactiva` (SOC Generalitat de Catalunya official XML feed, detail-verified) and `mashumanos` (direct employer listings with live verification).
- **Profiles & TOML Config:** Added `--profile` (`general`, `logistics`, `catalunya`, `hospitality`, `all`), `--config <file.toml>`, and `--list-sources` CLI flags (`src/jobs_es/config.py`, `examples/search.example.toml`).
- **Cloudflare Security Audit & Hardening (`SECURITY.md`):**
  - Enforced `http`/`https` URL scheme validation (`safe_http_url()` / JS `safeUrl()`) and `</` JSON escaping in `src/jobs_es/html.py` to prevent DOM XSS.
  - Added 10 MiB XML cap and `<!DOCTYPE`/`<!ENTITY` rejection in `src/jobs_es/sources/feinaactiva.py`.
  - Validated request/redirect URL schemes, 10 MiB max body size, and control-character log sanitization in `src/jobs_es/httpclient.py`.
- **GitHub Pages & Preview:** Deployed the interactive standalone HTML report to GitHub Pages (`https://mgnumx.github.io/jobs-es/`) and added `assets/preview.png`.
- **Tests:** Fixed date-sensitive `feinaactiva` test and expanded offline test suite to 103 passing tests (`tests/test_security_and_config.py`).

## v0.2.0 - 2026-12-14

- Added `.gitattributes` marking `jobs_es.html` and `data/report.json` as generated so repository language stats reflect Python.
- Hardened `tests.yml` workflow with explicit `permissions: contents: read`.
- Linked `README.md` to the documented case study at `mgnumx.github.io/work/jobs-es/`.
