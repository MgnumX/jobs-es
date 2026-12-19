"""Benchmark de importación con conjunto fijo: old (upsert por fila) vs new (upsert_many).

Harness con las puertas de revisión (skill parity-proven-optimization):
- corridas ALTERNADAS A-B-A-B (el orden se invierte en cada par para cancelar
  drift térmico/caché/sys), >=5 corridas (default 7);
- cada variante corre sobre una BD temporal FRESCA e IDÉNTICA (mismo conjunto fijo);
- mediana + dispersión (min-max, stdev), nunca una mediana sola;
- primera carga y reimportación (all-existing) son escenarios SEPARADOS;
- inputs precomputados fuera del timed region.

Uso:
    uv run python benchmarks/import_bench.py [--rows 5000] [--seed 42] [--runs 7]
    uv run python benchmarks/import_bench.py --skip-old   # solo new + reimport
Escribe benchmarks/results/import_bench_<ts>.json e imprime la tabla.
"""
from __future__ import annotations

import argparse
import json
import platform
import sqlite3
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
    """BD temporal frescada: cada corrida parte de estado idéntico (vacío)."""
    if TMP_DB.exists():
        TMP_DB.unlink()
    dbmod.DB_PATH = TMP_DB
    return dbmod.connect()


def _stats(times: list[float], n_rows: int) -> dict:
    return {
        "median_s": statistics.median(times),
        "min_s": min(times),
        "max_s": max(times),
        "stdev_s": statistics.stdev(times) if len(times) > 1 else 0.0,
        "all_s": [round(t, 6) for t in times],
        "median_ms_per_row": statistics.median(times) / n_rows * 1e3,
        "median_us_per_row": statistics.median(times) / n_rows * 1e6,
    }


def _run_old(rows, con):
    t0 = time.perf_counter()
    for r in rows:
        dbmod.upsert(con, r)
    con.commit()
    return time.perf_counter() - t0


def _run_new(rows, con):
    t0 = time.perf_counter()
    ins, ex = dbmod.upsert_many(con, rows)
    con.commit()
    return time.perf_counter() - t0


def _run_reimport(rows, con):
    """Segunda pasada sobre BD ya poblada: ruta 'existing' pura."""
    t0 = time.perf_counter()
    ins, ex = dbmod.upsert_many(con, rows)
    dt = time.perf_counter() - t0
    assert ins == 0 and ex == len(rows), f"idempotencia rota: {ins}/{ex}"
    return dt


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--rows", type=int, default=5000)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--runs", type=int, default=7)
    ap.add_argument("--skip-old", action="store_true")
    args = ap.parse_args(argv)
    if args.runs < 5:
        print("aviso: <5 corridas; la mediana sola no es evidencia (use --runs 7)")

    jobs = build_jobs(args.rows, args.seed)
    rows = [j.row() for j in jobs]  # inputs precomputados FUERA del timed region
    uniq = len({r["id"] for r in rows})
    print(f"conjunto fijo: {len(rows)} filas -> {uniq} ids únicos "
          f"(seed={args.seed}, runs={args.runs}, BD fresca idéntica por corrida)")

    old_times, new_times, re_times = [], [], []
    counts = None
    for i in range(args.runs):
        # orden alternado: par=old primero, impar=new primero (cancela deriva)
        order = ("old", "new") if i % 2 == 0 else ("new", "old")
        for mode in order:
            if mode == "old" and args.skip_old:
                continue
            con = _fresh_conn()
            dt = _run_old(rows, con) if mode == "old" else _run_new(rows, con)
            counts = con.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
            con.close()
            (old_times if mode == "old" else new_times).append(dt)
        # escenario separado: reimportación (población fuera del timed region)
        con = _fresh_conn()
        dbmod.upsert_many(con, rows)
        con.commit()
        re_times.append(_run_reimport(rows, con))
        con.close()

    cpu = "CPU?"
    try:
        cpu = next(l.split(":", 1)[1].strip() for l in open("/proc/cpuinfo") if l.startswith("model name"))
    except Exception:
        cpu = platform.processor() or platform.machine()
    env = f"{cpu} | python {sys.version.split()[0]} | sqlite {sqlite3.sqlite_version}"
    print(f"\nentorno: {env} | medido {datetime.now(timezone.utc).isoformat(timespec='seconds')}")
    print(f"\n{'modo':<30} {'mediana':>10} {'min':>9} {'max':>9} {'stdev':>9} {'µs/fila':>8}")
    results = {}
    for name, times, nrows in (
            ("old_per_row_upsert", old_times, uniq),
            ("new_upsert_many_first_load", new_times, uniq),
            ("new_reimport_existing_only", re_times, len(rows))):
        if not times:
            continue
        s = _stats(times, nrows)
        results[name] = s
        print(f"{name:<30} {s['median_s']*1e3:>8.1f}ms {s['min_s']*1e3:>7.1f}ms "
              f"{s['max_s']*1e3:>7.1f}ms {s['stdev_s']*1e3:>7.1f}ms {s['median_us_per_row']:>8.1f}")
    if old_times and new_times:
        speedup = statistics.median(old_times) / statistics.median(new_times)
        print(f"\nspeedup old->new (medianas): {speedup:.2f}x")
        results["speedup_old_to_new"] = speedup
    print(f"filas en DB: {counts} (esperado {uniq})")
    assert counts == uniq, f"conteo inesperado: {counts} != {uniq}"

    out_dir = ROOT / "benchmarks" / "results"
    out_dir.mkdir(exist_ok=True)
    out = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "rows": len(rows), "unique_ids": uniq, "seed": args.seed, "runs": args.runs,
        "env": env, "identical_fresh_db_per_run": True, "alternating_order": True,
        "timed_region": "DB import only; row dicts precomputed outside",
        "results": results,
    }
    path = out_dir / f"import_bench_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.json"
    path.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print("saved:", path)
    if TMP_DB.exists():
        TMP_DB.unlink()


if __name__ == "__main__":
    main()