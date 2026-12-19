# Changelog

## Unreleased

- **Instant freshness (phase 1):** hourly scrape cron (`17 * * * *`, was daily); each run commits a lightweight live index `data/jobs.json` (id+url of active offers, ~30-90 KB) and Pages publishes it next to the report; the page fetches it with a cache-buster and shows a freshness badge: data age, "N nuevas desde tu última visita" (localStorage), and a clickable update notice when the index is newer than the embedded data. Deliberately NO auto-reload (visitor filters/scroll preserved until they choose). Wording updated: "Actualización horaria, sin registro." New `jobs_index_payload()` + `id` embedded per job + `EMBEDDED_AT`; 5 new tests (`tests/test_freshness.py`), suite 134 passed. Phase 2 (on-demand refresh button via Cloudflare Worker) is a separate follow-up.

- **F1 fix from blind adversarial review (HIGH):** `upsert_many` merged repeats of an existing id against one pre-loop snapshot; on re-import with intra-batch duplicates + conflicting salary evidence, a `salary_text` cleared by the evidence rule was never refilled (per-row path refills — it re-SELECTs per occurrence). Fix: ids updated earlier in the batch are re-read before merging further occurrences (extra select only for duplicates; common path untouched). Found by a fresh-session reviewer given the diff + invariants only (no case study/tests); reproducers re-run post-fix report 0 diffs. Regression test written red-first (`test_reimport_duplicate_evidence_clear_matches_per_row`); suite 129 passed; golden parity re-verified (1,912 rows identical). Two NUANCEs documented in the case study (mid-batch failure atomicity; batch-tied `first_seen` ordering).
- **Definitive benchmark (fair harness):** alternating A-B order, 7 runs, dispersion: 75.5 ms → 46.6 ms (**1.62x**; ratio band 1.55–1.86x across sessions, absolute ms machine-state-bound). URL-dedup saving corrected to a **measured isolated 26.0 ms** per 5,052-row import (the earlier ~32.5 ms was an arithmetic estimate). Case study v2 with review verdicts per attack.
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
