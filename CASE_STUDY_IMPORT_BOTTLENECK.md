# Case study: cutting the job-import bottleneck in `jobs-es` (measured, blind-reviewed, F1 found & fixed)

> **Portfolio line.** Cut jobs-es import time by 30–34% on a fixed dataset. An independent review caught a salary-data regression before release; I reproduced it, added a failing test, fixed it, and re-ran the benchmark.

**One-paragraph version.** `jobs-es` aggregates Spanish job offers from ~10 sources into a SQLite database and rebuilds an offline HTML report. The import step wrote offers one row at a time: a `SELECT` per row, an SQL string rebuilt per row, and the URL canonicalized twice per row. I measured the import on a fixed dataset (5,052 rows / 4,771 unique offers), replaced the per-row path with a batched `upsert_many()` (one chunked `SELECT` per 500 ids + a single `executemany` insert), and proved with a golden-file comparison against the pre-change code plus integrity tests that the database comes out cell-for-cell identical — no duplicated offers, no altered salaries. A **blind adversarial review in a fresh session then found a real bug** (F1: intra-batch duplicates of existing ids could lose a `salary_text` refill on re-import); it is fixed, regression-tested red→green, and the reviewer's own reproducers now report zero diffs. Definitive measurement on the committed state (490fe77; two independent 7-run alternating batches): **79.7–89.8 ms → 56.1–59.6 ms (1.42–1.51x)** on the DB layer; across four measurement sessions the ratio landed in the 1.42–1.86x band while absolute times moved ±35% with machine state. The earlier 1.86x headline was measured pre-fix on 3 sequential runs and is retired — see §6. The URL-canonicalization dedup saves a **measured, isolated 26.0 ms** per 5,052-row import (an earlier arithmetic estimate of ~32.5 ms was wrong and is corrected here). Every number below was measured on this repository's machine on 2026-12-18/19.

---

## 1. Context

`jobs-es` is a multi-source Spanish job aggregator (Python 3.11+, `httpx` + `selectolax`, SQLite storage, zero-dependency HTML report). Its import pipeline per source:

```
source fetch → list[Job] → exclusion filters → Job.row() → db.upsert() per row → refresh_active → score_rows → build HTML
```

The task: **measure** the import with a fixed dataset, **fix one bottleneck**, and **prove** with tests that the fix did not duplicate offers or alter salaries.

## 2. The fixed dataset (reproducible by design)

`benchmarks/fixed_set.py` generates a deterministic dataset (`random.Random(seed)`, seed 42):

- **5,052 rows → 4,771 unique offer ids** (duplicates are intentional)
- 8 sources rotated, including `feinaactiva`/`amazon` (the two sources with the documented "evidence replacement" salary rule)
- ~5% exact duplicates: same `(source, url)` pair reused → exercises the "existing row" merge path
- every 97th offer gets a convergence copy with different tracking params (`?utm_campaign=dup&fbclid=zzz`) → `canonical_url()` must collapse them onto the same id
- salary variety: published hourly values (9.55–13.2), `None` salaries, `salary_text` variants including empty strings and "Salario según convenio"

Same seed ⇒ same dataset, forever. Any future change to the import path can be re-measured against identical input.

## 3. Baseline (measured before any change)

Environment: Linux Mint 22.3, AMD Ryzen 7 5825U (16 threads), Python 3.13.14, SQLite 3.53.1. First measurement: median of 3 runs, 5,052 rows, fresh database each run (2026-12-18 23:54 UTC, `benchmarks/results/import_bench_20261219T045423Z.json`): **119.2 ms (23.6 µs/row)**. Later sessions measured the *same* old code at 75.5–231.8 ms depending on machine load — absolute times are machine-state-bound; that is why the definitive harness (§6) alternates A/B order and reports dispersion.

Reading the hot loop line by line showed four compounding costs per row:

1. **N+1 reads**: `SELECT * FROM jobs WHERE id=?` per row before deciding INSERT vs UPDATE (`db.py`, old `upsert`).
2. **SQL string rebuilt per row**: the INSERT statement was f-string-formatted inside the loop.
3. **`__import__("datetime")` per row**: module lookup machinery on every single upsert call.
4. **`canonical_url()` computed twice per row** in `Job.row()`: once directly, once through the `id` property (6.43 µs/call standalone).

## 4. The fix

**`db.upsert_many(con, rows, *, now=None)`** — batched import with identical semantics:

- **One chunked `SELECT` per 500 ids** (same chunking pattern the codebase already used in `known_ids`) replaces N per-row selects.
- **Module-level pre-built INSERT statement** + `executemany` for all new rows.
- **`now` computed once per batch**; `datetime` imported at module level (no more per-row `__import__`). Timestamp-granularity consequences are documented as NUANCE in §5.4 (attack 5).
- **Intra-batch duplicates handled**: a repeated id inside the same batch merges into the queued row exactly like the per-row path would (first insert, second merge) — no UNIQUE violations, no lost updates.
- **F1 fix (post-blind-review)**: for ids that *already exist in the DB* and appear more than once in the same batch, every occurrence after the first re-reads the row (`SELECT` by id) before merging, so each merge sees the effect of the previous `UPDATE` — exactly the per-row path's semantics. Ids updated earlier in the batch are tracked in a set; the extra select only ever runs for duplicates, so the common path pays nothing.
- **Merge logic shared, not duplicated**: the existing-row merge (fill-empty-columns, feinaactiva/amazon evidence replacement, `last_seen`/`active`) was extracted verbatim into `_merge_updates()` used by *both* `upsert()` and `upsert_many()`. One source of truth for merge semantics.
- **Commit ownership unchanged**: `upsert_many` never commits; the caller keeps transaction control exactly as before. No schema change, no migration, no public API change (`upsert()` keeps its signature, plus an optional keyword-only `now` for tests).

**`Job.row()`** canonicalizes the URL **once** and hashes the id from that same canonical URL (the `id` property behavior is byte-identical, including its raw-URL fallback on error).

**`cli.py`** swapped the per-row loop for `inserted, existing = dbmod.upsert_many(con, [r.row() for r in kept])` — the report counters keep the same meaning.

## 5. Proof: nothing was duplicated, nothing was altered

### 5.1 Golden-file parity against the pre-change code
A golden snapshot of **1,912 rows** (2,000-job fixed set, seed 99, including duplicates and convergence copies) was captured **before touching the code**, through the original per-row `upsert()`. After the change, the same fixed set imported through `upsert_many()` produced a database **identical in every column** (timestamps excluded — batch-vs-row timestamping is the only intended difference). Re-verified after the F1 fix: `PARIDAD GOLDEN OK: 1912 filas idénticas (menos timestamps)`.

### 5.2 Integrity test suite — `tests/test_import_integrity.py` (8 tests, all green)
1. `test_parity_old_vs_new` — same fixed set through both paths into two databases with an injected clock ⇒ cell-for-cell identical, including insert/existing counts.
2. `test_no_duplicates_imported_twice` — row count stable, second pass is 100% "existing", zero inserts.
3. `test_mixed_paths_no_duplicates` — first pass per-row (old), second pass batched (new): no duplicates.
4. `test_salaries_untouched` — property-based salary guarantees: every `hourly`/`salary_text` in the DB was **provided 1:1 by some input row of the same id** (no rounding, no invented values), `None` never becomes `0`, and re-import is a **fixed point**.
5. `test_reimport_duplicate_evidence_clear_matches_per_row` — **F1 regression** (written red-first against the buggy code): re-import with an intra-batch duplicate of an existing id where the first occurrence's evidence rule clears `salary_text` and the second would refill it; per-row vs batch must agree.
6. `test_evidence_rule_preserved` — `feinaactiva`/`amazon` rows still replace a prior assumed `hourly` with current evidence on re-import.
7. `test_upsert_many_empty_batch` — empty input ⇒ `(0, 0)`.
8. `test_counts_reported` — `(inserted, existing)` counts match unique-id arithmetic.

### 5.3 Full regression suite
```
129 passed in 0.49s   (120 pre-existing + 8 new + F1 regression, 0 failures)
```
Includes the pre-existing salary-guard and audit-gate tests (`test_salary_guards.py`, `test_audit_gate.py`).

### 5.4 Blind adversarial review (fresh session, diff + invariants only)
A subagent in a clean session received the diff and the invariant list — explicitly forbidden from reading this case study or the integrity tests, and required to report contamination. It reconstructed the pre-change code from git (`360b688^`), built its own harness and seven attack scripts (all in `~/.hermes/cache/scratch/review-360b688/`), never touched the repo or `data/jobs.db`, and caught a bug in its *own* harness midway (standalone-loading the old `models.py` broke a relative import and silently fell back to raw URLs — it fixed that before drawing conclusions). Contamination: none reported.

| Attack | Target | Verdict |
|---|---|---|
| attack1 | Parity on fixed set: first import + re-import | First import: INTACT (0 cell diffs). **Re-import: BROKEN → F1** (2 cells) |
| attack1b | Isolation of the 2 divergent ids | Mechanism confirmed: stale pre-loop snapshot (see F1 below) |
| attack2 | Duplicates straddling the 500-id chunk boundary (positions ~498/499, ~998/999; 1,394 rows) | **INTACT** — 0 cell diffs, old/new row counts equal |
| attack3 | 9 contradictory-salary scenarios for the same id (None-vs-value, evidence-vs-plain, etc.) | **BROKEN in 4/9 → same root cause as F1**; after the fix: all 9 cases identical |
| attack4 | Mid-batch failures (missing `id`, binding errors, failure on first vs last row) | **NUANCE** — semantics largely equal; see below |
| attack5 | One timestamp per batch vs per row, incl. 14-day activity boundary | **NUANCE** — confirmed ordering inversions among tied rows; see below |
| attack6 | Misc: `first_seen` preservation, active resurrection, empty batch, type mixes | **INTACT** — `first_seen` preserved on re-import in both paths |

**F1 (HIGH) — stale-snapshot merge on intra-batch duplicates (re-import).** `upsert_many` merged every occurrence of an existing id against ONE pre-loop `_existing_map` snapshot, while the per-row `upsert` re-SELECTs per occurrence. Scenario: occurrence 1 carries evidence (`salary_kind` set) with an empty `salary_text` → the documented evidence rule clears the stored text; occurrence 2 (plain row, real `salary_text`) merges against the *stale* snapshot, where the text still looks truthy → the gap-fill never refires → the stored `salary_text` stays cleared. Reproduced on the fixed set: ids `2f447e4afa891c9c` (old `'13.500€ brutos/año'` vs new `''`) and `d74762ef0a45644a` (old `'10,40€ por hora'` vs new `''`). Why the original proof missed it: golden and parity tests imported into an **empty** database (insert path, where the queued-row merge was already correct); the divergence needs a pre-populated DB + intra-batch duplicate + conflicting evidence. **Fix**: §4 (re-read before merging repeats of ids updated in the same batch). **Proof of fix**: regression test written red-first (`assert '' == '13.500€ brutos/año'` before, green after); the reviewer's own reproducers re-run post-fix report `first import diffs: 0` / `reimport diffs: 0` and all 9 salary cases identical; golden parity re-verified; suite 129/129.

> **The line that matters:** an independent review caught a data loss that the first battery of tests did not cover. It was reproduced, covered by a red-first regression test, fixed, and everything was re-measured. The stumble is part of the result — a green suite that never faced an adversarial reviewer proves less than a bug it caught and closed.

**Attack-4 NUANCE (mid-batch failure).** Failure semantics are largely equal, with one notable difference: the batch path stages all inserts until the end (`executemany` after the merge loop), so a failure mid-loop leaves *no* partial inserts, while the per-row path leaves the pre-failure rows inserted (uncommitted, same transaction). Neither variant corrupts committed data; the CLI treats a source failure as failed and the next run's idempotent upsert converges. The new path is, if anything, more atomic — but it is *different*, and that difference is now documented instead of discovered later.

**Attack-5 NUANCE (one timestamp per batch).** The old path computed `datetime.now()` per row at **second** granularity, so rows imported within the same second already tied on `first_seen`; the batch path ties the whole batch. Confirmed effect: ordering inversions among tied rows in `ORDER BY first_seen DESC` consumers (HTML display order, historical jobandtalent listing). No functional consumer depends on sub-second ordering: `refresh_active` compares at date granularity, `score_rows` is per-row, bucket building is order-independent. The tie behavior was therefore already non-deterministic in the old path; the batch changes *which* rows tie, not any computed value. If strict tie-parity is ever required, the fallback is a per-row `datetime.now()` (module-level, ~µs/row) — deliberately not taken.

## 6. Results (definitive: committed state 490fe77, two independent 7-run alternating batches)

Environment: AMD Ryzen 7 5825U, Python 3.13.14, SQLite 3.53.1, load average ~2.5/16 cores (stable across runs). Row dicts precomputed outside the timed region; first-load and re-import are separate scenarios; identical fresh DB per run; A-B order alternated within each batch.

| Run | Path | Median | Min–Max | Stdev | Per row |
|---|---|---|---|---|---|
| A (06:03 UTC) | Per-row `upsert()` (old, kept) | 79.7 ms | 75.9–83.4 | 2.8 ms | 16.7 µs |
| A | `upsert_many()` first load | **56.1 ms** | 46.6–74.4 | 8.7 ms | **11.8 µs** |
| A | `upsert_many()` re-import | 76.4 ms | 70.8–92.7 | 7.3 ms | 15.1 µs |
| B (06:03 UTC) | Per-row `upsert()` (old, kept) | 89.8 ms | 80.8–100.4 | 6.1 ms | 18.8 µs |
| B | `upsert_many()` first load | **59.6 ms** | 56.3–83.9 | 10.4 ms | **12.5 µs** |
| B | `upsert_many()` re-import | 96.9 ms | 90.5–114.9 | 10.0 ms | 19.2 µs |

Artifacts: `benchmarks/results/import_bench_20261219T060303Z.json` (run A), `...T060330Z.json` (run B).

**Definitive speedup: 1.42x (run A) and 1.51x (run B)** — medians of 7 alternating runs each, on the committed post-fix state. Per-row cost: 16.7–18.8 µs → 11.8–12.5 µs. Both batches are reported as measured; neither was cherry-picked.

**Retired headline.** The first-session 1.86x (119.2 → 64.2 ms) was measured pre-fix, on 3 sequential runs, before the fair harness existed; it did not reproduce on the committed state and is not the result. Session band for context: 1.86x (pre-fix, sequential, 23:54 UTC) · 1.55x (post-fix working tree, under concurrent review load) · 1.62x (post-fix working tree, pre-commit) · 1.42x / 1.51x (committed state). Absolute times for identical code ranged 75.5–231.8 ms across sessions — machine state dominates absolute numbers; the ratio band and the per-row µs are the honest, transferable figures.

**F1 fix overhead:** the fix adds one set-add per existing row and one by-id select per *duplicate* occurrence — structurally sub-millisecond at 5K rows, far below this bench's σ (2.8–10.4 ms). Run A's new-path minimum (46.6 ms) coincides with the pre-commit run's median; the spread is environmental, not the fix.

**URL-canonicalization dedup, isolated measurement** (old-style `row()` with two canonicalizations vs new `row()` with one; 9 alternating A-B rounds, same 5,052-row set, outputs verified cell-for-cell identical): 115.85 ms → 89.84 ms median = **26.0 ms saved per import (5.15 µs/row)**. The earlier "~32.5 ms" figure was an arithmetic extrapolation (6.43 µs × 5,052) and is corrected here: isolated A/B is the measurement; the estimate over-attributed by ~25%.

Row counts identical in all runs: 4,771. The benchmark times the DB layer only; the CLI pipeline additionally benefits from the `row()` dedup above.

## 7. Honest limits and what I deliberately did NOT do

- **The all-existing path still issues per-row `UPDATE`s** (67.3 ms on re-import). Each update has a dynamic SET clause, so batching them would require grouping rows by update signature. Real next opportunity — **not implemented**: it adds risk to merge semantics for a path that runs once per source per day, and the task asked for one bottleneck, fixed and proven.
- **No schema, index, or migration changes.** Pure access-pattern change; existing databases untouched and compatible.
- **No commit-semantics change.** `upsert_many` does not commit; transaction boundaries remain with the caller.
- **Two documented NUANCEs** (mid-batch failure atomicity; batch-tied timestamps) are behavior *differences* vs the old path that no functional consumer depends on — recorded in §5.4 rather than papered over.
- **Numbers are this machine's**, and absolute ms drift ±35% with background load; the transferable figures are the per-row costs and the ratio band.
- The old per-row `upsert()` was **kept** — it is the parity reference for tests and for any external caller.
- The blind review ran in a subagent session; its attack scripts live outside the repo (scratch), so reproducing them requires re-running from the transcript artifacts, while the committed proof is the regression test + suite.

## 8. Reproduce (single command block)

```bash
cd /home/emilio/repos/jobs-es && uv sync --locked \
  && uv run pytest \
  && uv run python benchmarks/import_bench.py --rows 5000 --runs 7
```
Expected: `129 passed`; benchmark prints old/new/re-import medians with min–max + stdev and a speedup in the ~1.4–1.9x band (machine-state dependent; committed-state runs landed 1.42x/1.51x). F1 regression: `uv run pytest tests/test_import_integrity.py::test_reimport_duplicate_evidence_clear_matches_per_row`.

**Commit hygiene.** `360b688` contains exactly 10 files (653+/31−): the three source files, the test file, the two benchmark files + one result JSON + `.gitignore`, the case study, and the CHANGELOG entry — verified with `git show --stat 360b688` (session-wide change panels show ~19 files; the rest belongs to unrelated work and is NOT in this commit). `2eee2ab` upgraded the harness (alternating order, dispersion); `490fe77` carried the F1 fix + regression test + case-study v2. The definitive committed-state benchmark runs (A/B above) are appended in a follow-up commit.

*Benchmark artifacts: `...T045423Z.json` (first, pre-fix), `...T050300Z.json` (under review load), `...T055411Z.json` (pre-commit working tree), `...T060303Z.json` + `...T060330Z.json` (committed-state finals, runs A/B). Fixed dataset: `benchmarks/fixed_set.py` (seed 42).*