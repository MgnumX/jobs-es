"""Benchmark de importación con conjunto fijo: ruta old (upsert por fila) vs new (upsert_many).

Uso:
    uv run python benchmarks/import_bench.py [--rows 5000] [--seed 42] [--runs 3]
Escribe benchmarks/results/import_bench_<ts>.json e imprime la tabla.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from benchmarks.fixed_set import build_jobs  # noqa: E402
from jobs_es import db as dbmod  # noqa: E402

TMP_DB = ROOT / "benchmarks" / "_bench_tmp.db"


def _fresh_conn():
    if TMP_DB.exists():
        TMP_DB.unlink()
    dbmod.DB_PATH = TMP_DB
    return dbmod.connect()


def bench_old(rows: list[dict], runs: int) -> dict:
    times, inserted_last, count = [], 0, 0
    for _ in range(runs):
        con = _fresh_conn()
        t0 = time.perf_counter()
        ins = 0
        for r in rows:
            if dbmod.upsert(con, r):
                ins += 1
        con.commit()
        times.append(time.perf_counter() - t0)
        count = con.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
        inserted_last = ins
        con.close()
    return {"mode": "old_per_row_upsert", "median_s": statistics.median(times),
            "all_s": times, "rows_in_db": count, "inserted_first_run": inserted_last}


def bench_new(rows: list[dict], runs: int) -> dict:
    times, inserted_last, count = [], 0, 0
    for _ in range(runs):
        con = _fresh_conn()
        t0 = time.perf_counter()
        ins, _ex = dbmod.upsert_many(con, rows)
        con.commit()
        times.append(time.perf_counter() - t0)
        count = con.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
        inserted_last = ins
        con.close()
    return {"mode": "new_upsert_many", "median_s": statistics.median(times),
            "all_s": times, "rows_in_db": count, "inserted_first_run": inserted_last}


def bench_reimport(rows: list[dict], runs: int) -> dict:
    """Segunda pasada sobre DB ya poblada: ruta 'existing' pura."""
    times = []
    for _ in range(runs):
        con = _fresh_conn()
        dbmod.upsert_many(con, rows)
        con.commit()
        t0 = time.perf_counter()
        ins, ex = dbmod.upsert_many(con, rows)
        con.commit()
        times.append(time.perf_counter() - t0)
        assert ins == 0 and ex == len(rows), f"idempotencia rota: {ins}/{ex}"
        con.close()
    return {"mode": "new_reimport_existing_only", "median_s": statistics.median(times),
            "all_s": times, "rows_in_db": len(rows), "inserted_first_run": 0}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--rows", type=int, default=5000)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--skip-old", action="store_true")
    args = ap.parse_args(argv)

    jobs = build_jobs(args.rows, args.seed)
    rows = [j.row() for j in jobs]
    uniq_ids = {r["id"] for r in rows}
    print(f"conjunto fijo: {len(rows)} filas -> {len(uniq_ids)} ids únicos "
          f"(seed={args.seed}, runs={args.runs})")

    results = {}
    if not args.skip_old:
        results["old"] = bench_old(rows, args.runs)
    results["new"] = bench_new(rows, args.runs)
    results["reimport"] = bench_reimport(rows, args.runs)

    print(f"\n{'modo':<28} {'mediana':>10} {'µs/fila':>9} {'filas_db':>9}")
    for r in results.values():
        per_row = r["median_s"] / max(len(rows), 1) * 1e6
        print(f"{r['mode']:<28} {r['median_s']*1000:>8.1f}ms {per_row:>8.1f} {r['rows_in_db']:>9}")
    if "old" in results:
        speedup = results["old"]["median_s"] / results["new"]["median_s"]
        print(f"\nspeedup old->new: {speedup:.2f}x")

    out_dir = ROOT / "benchmarks" / "results"
    out_dir.mkdir(exist_ok=True)
    out = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "rows": len(rows), "unique_ids": len(uniq_ids), "seed": args.seed,
        "runs": args.runs, "results": results,
    }
    if "old" in results:
        out["speedup_old_to_new"] = results["old"]["median_s"] / results["new"]["median_s"]
    path = out_dir / f"import_bench_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.json"
    path.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print("saved:", path)
    if TMP_DB.exists():
        TMP_DB.unlink()


if __name__ == "__main__":
    main()