# Case study: cutting the job-import bottleneck in `jobs-es` (measured, proven, 1.86x)

**One-paragraph version.** `jobs-es` aggregates Spanish job offers from ~10 sources into a SQLite database and rebuilds an offline HTML report. The import step wrote offers one row at a time: a `SELECT` per row, an SQL string rebuilt per row, and the URL canonicalized twice per row. I measured the import on a fixed dataset (5,052 rows / 4,771 unique offers), replaced the per-row path with a batched `upsert_many()` (one chunked `SELECT` per 500 ids + a single `executemany` insert), and proved with a golden-file comparison against the pre-change code plus 7 new integrity tests that the database comes out **cell-for-cell identical** — no duplicated offers, no altered salaries. Result: **119.2 ms → 64.2 ms (1.86x)** on the DB layer, plus ~32.5 ms saved per import from URL-canonicalization dedup. Every number below was measured on this repository's machine on 2026-12-18/19.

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

Environment: Linux Mint 22.3, AMD Ryzen 7 5825U (16 threads), Python 3.13.14, SQLite 3.53.1. Median of 3 runs, 5,052 rows, fresh database each run. Measured 2026-12-18 23:54 UTC (`benchmarks/results/import_bench_20261219T045423Z.json`).

| Path | Median | Per row |
|---|---|---|
| Per-row `upsert()` (baseline) | **119.2 ms** | 23.6 µs |

Profiling the code (not a sampler — direct reading of `db.upsert` + `models.Job.row`) showed four compounding costs per row:

1. **N+1 reads**: `SELECT * FROM jobs WHERE id=?` per row before deciding INSERT vs UPDATE (`db.py`, old `upsert`).
2. **SQL string rebuilt per row**: the INSERT statement was f-string-formatted inside the loop (`','.join(_COLS)` on every insert).
3. **`__import__("datetime")` per row**: module lookup machinery on every single upsert call.
4. **`canonical_url()` computed twice per row** in `Job.row()`: once directly, once through the `id` property (measured at 6.43 µs/call → ~32.5 ms wasted per 5,052-row import).

## 4. The fix

**`db.upsert_many(con, rows, *, now=None)`** — batched import with identical semantics:

- **One chunked `SELECT` per 500 ids** (same chunking pattern the codebase already used in `known_ids`) replaces N per-row selects.
- **Module-level pre-built INSERT statement** + `executemany` for all new rows (one prepared statement, one call).
- **`now` computed once per batch** (was once per row); `datetime` imported at module level (no more per-row `__import__`).
- **Intra-batch duplicates handled**: a repeated id inside the same batch merges into the queued row exactly like the per-row path would (first insert, second merge) — no UNIQUE violations, no lost updates.
- **Merge logic shared, not duplicated**: the existing-row merge (fill-empty-columns, feinaactiva/amazon evidence replacement, `last_seen`/`active`) was extracted verbatim into `_merge_updates()` and is used by *both* `upsert()` and `upsert_many()`. There is one source of truth for merge semantics.
- **Commit ownership unchanged**: `upsert_many` never commits; the caller keeps transaction control exactly as before. No schema change, no migration, no public API change (`upsert()` keeps its signature, plus an optional keyword-only `now` for tests).

**`Job.row()`** now canonicalizes the URL **once** and hashes the id from that same canonical URL (the `id` property behavior is byte-identical, including its raw-URL fallback on error).

**`cli.py`** swapped the per-row loop for `inserted, existing = dbmod.upsert_many(con, [r.row() for r in kept])` — the report counters keep the same meaning.

## 5. Proof: nothing was duplicated, nothing was altered

Three independent layers of evidence:

### 5.1 Golden-file parity against the pre-change code
A golden snapshot of **1,912 rows** (2,000-job fixed set, seed 99, including duplicates and convergence copies) was captured **before touching the code**, through the original per-row `upsert()`. After the change, the same fixed set imported through `upsert_many()` produced a database **identical in every column** (timestamps excluded, since batch-vs-row timestamping is the only intended difference):

```
PARIDAD GOLDEN OK: 1912 filas idénticas (menos timestamps)
```

### 5.2 New integrity test suite — `tests/test_import_integrity.py` (7 tests, all green)
1. `test_parity_old_vs_new` — same fixed set through both paths into two databases with an injected clock ⇒ **cell-for-cell identical**, including insert/existing counts.
2. `test_no_duplicates_imported_twice` — importing the same fixed set twice: row count stable, second pass is 100% "existing", zero inserts.
3. `test_mixed_paths_no_duplicates` — first pass per-row (old), second pass batched (new): no duplicates.
4. `test_salaries_untouched` — property-based salary guarantees: every `hourly`/`salary_text` in the DB was **provided 1:1 by some input row of the same id** (no rounding, no invented values), `None` never becomes `0`, and re-import is a **fixed point** (the DB does not drift between passes).
5. `test_evidence_rule_preserved` — the documented rule still works: `feinaactiva`/`amazon` rows replace a prior assumed `hourly` with current evidence on re-import.
6. `test_upsert_many_empty_batch` — empty input ⇒ `(0, 0)`.
7. `test_counts_reported` — `(inserted, existing)` counts match unique-id arithmetic.

### 5.3 Full regression suite
```
128 passed in 0.46s   (121 pre-existing + 7 new, 0 failures)
```
Includes the pre-existing salary-guard and audit-gate tests (`test_salary_guards.py`, `test_audit_gate.py`) — the salary parsing and audit semantics were already covered and still pass.

## 6. Results (measured after the change, same machine, same dataset, median of 3)

| Path | Median | Per row | vs baseline |
|---|---|---|---|
| Per-row `upsert()` (old path, kept) | 119.2 ms | 23.6 µs | — |
| `upsert_many()` (new, fresh DB) | **64.2 ms** | **12.7 µs** | **1.86x faster** |
| `upsert_many()` re-import (all-existing) | 96.8 ms | 19.2 µs | (was SELECT+UPDATE per row; now UPDATE-only) |
| `row()` canonicalization dedup | — | — | ~32.5 ms saved per 5,052-row import (6.43 µs × 5,052) |

Row counts identical in all runs: 4,771. The benchmark times the DB layer only (row dicts precomputed); the CLI pipeline additionally benefits from the `row()` dedup above.

## 7. Honest limits and what I deliberately did NOT do

- **The all-existing path still issues per-row `UPDATE`s** (96.8 ms on re-import). Each update has a dynamic SET clause (merge fills different columns per row), so batching them would require grouping rows by update signature. That is a real next opportunity — **not implemented here**: it adds risk to merge semantics for a path that runs once per source per day, and the task asked for one bottleneck, fixed and proven.
- **No schema, index, or migration changes.** The fix is pure access-pattern change; existing databases are untouched and compatible.
- **No commit-semantics change.** `upsert_many` does not commit; transaction boundaries remain with the caller exactly as before.
- **Numbers are this machine's** (Ryzen 7 5825U, SQLite 3.53.1), median of 3 runs on a 5K-row set. Production imports are per-source (hundreds of rows); the per-row cost (23.6 → 12.7 µs) is the transferable figure.
- The old per-row `upsert()` was **kept** (not deleted) — it is the reference implementation for parity tests and still used by any external caller.

## 8. Reproduce

```bash
uv sync --locked
# benchmark (old vs new vs re-import, median of 3):
uv run python benchmarks/import_bench.py --rows 5000 --runs 3
# integrity + regression suite:
uv run pytest            # 128 passed
# golden parity capture tool lives outside the repo; the committed proof is
# tests/test_import_integrity.py (parity, duplicates, salaries, evidence rule).
```

*Benchmark artifacts: `benchmarks/results/import_bench_20261219T045423Z.json`. Fixed dataset: `benchmarks/fixed_set.py` (seed 42).*