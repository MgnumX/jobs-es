"""CLI: uv run jobs-es [--only a,b] [--pages N] [--budget N] [--build-only]"""
import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from . import DEFAULT_SOURCES, SOURCES, report
from . import db as dbmod
from .config import PROFILES, load_config
from .db import all_rows, connect, upsert
from .html import build, jobs_index_payload
from . import normalize
from . import sources as _sources  # noqa: F401 — registra las fuentes


def main(argv=None):
    ap = argparse.ArgumentParser(prog="jobs-es")
    ap.add_argument("--only", help="fuentes separadas por coma")
    ap.add_argument("--profile", choices=sorted(PROFILES), default="general",
                    help="perfil preconfigurado de búsqueda")
    ap.add_argument("--config", help="ruta a archivo TOML de configuración")
    ap.add_argument("--list-sources", action="store_true",
                    help="lista fuentes registradas y perfiles disponibles")
    ap.add_argument("--pages", type=int, default=None, help="páginas Turijobs")
    ap.add_argument("--budget", type=int, default=None,
                    help="máx detalles nuevos por fuente y corrida")
    ap.add_argument("--build-only", action="store_true",
                    help="regenerar HTML sin scrapear")
    ap.add_argument("--no-detail", action="store_true", help="No pedir detalles")
    ap.add_argument("--no-cache", action="store_true", help="No usar cache de detalles")
    ap.add_argument("--save-fixtures", action="store_true", help="Guarda HTML/JSON para tests")
    ap.add_argument("--debug-html", action="store_true", help="Guarda HTML cuando parseo vacío")
    ap.add_argument("--limit", type=int, default=0, help="Limita nuevas por fuente para pruebas")

    args = ap.parse_args(argv)

    if args.list_sources:
        default_set = set(DEFAULT_SOURCES)
        print("Sources:")
        for name in sorted(SOURCES):
            tag = "default" if name in default_set else "opt-in"
            print(f"  - {name} ({tag})")
        print("Profiles:")
        for pname, pdata in PROFILES.items():
            print(f"  - {pname}: {pdata['description']}")
        return

    cfg = load_config(args.config, profile=args.profile)
    pages = args.pages if args.pages is not None else cfg.pages
    budget = args.budget if args.budget is not None else cfg.budget

    opts = {
        "no_detail": args.no_detail,
        "use_cache": not args.no_cache,
        "save_fixtures": args.save_fixtures,
        "debug_html": args.debug_html,
        "limit": args.limit,
    }

    con = connect()
    run_report = {
        "started_at": datetime.now(timezone.utc).isoformat(),
        "sources": {},
    }
    if args.build_only:
        try:
            prev = json.loads(Path("data/report.json").read_text(encoding="utf-8"))
            run_report["sources"] = prev.get("sources", {})
            # keep original started_at if exists
            if prev.get("started_at"):
                run_report["started_at"] = prev["started_at"]
        except Exception:
            pass

    if not args.build_only:
        if args.only:
            names = args.only.split(",")
        elif cfg.sources == "ALL":
            names = list(SOURCES)
        elif cfg.sources is not None:
            names = list(cfg.sources)
        else:
            names = list(DEFAULT_SOURCES)
        unknown = set(names) - set(SOURCES)
        if unknown:
            sys.exit(f"fuentes desconocidas: {unknown}; válidas: {list(SOURCES)}")
        for name in names:
            started = time.monotonic()
            try:
                fn = SOURCES[name]
                try:
                    jobs, raw_info = fn(con, pages=pages, detail_budget=budget, budget=budget, opts=opts)
                except TypeError:
                    try:
                        jobs, raw_info = fn(con, pages=pages, budget=budget, opts=opts)
                    except TypeError:
                        jobs, raw_info = fn(con, pages=pages, budget=budget)

                if args.limit and len(jobs) > args.limit:
                    jobs = jobs[:args.limit]

                kept = []
                discarded = 0
                inserted = 0
                existing = 0
                policy_decisions = []
                for row in jobs:
                    if row.source == "feinaactiva":
                        reasons = normalize.feinaactiva_exclusion_reasons(row.title, row.text)
                        excluded = bool(reasons)
                    else:
                        reasons = []
                        excluded = (normalize.is_excluded(row.title)
                                    or row.sector in cfg.exclude_sectors
                                    or (cfg.min_hourly > 0 and row.hourly is not None and row.hourly < cfg.min_hourly)
                                    or (len(row.text or "") > 80 and normalize.is_excluded_text(row.text)))
                    if excluded:
                        discarded += 1
                        if row.source == "feinaactiva":
                            policy_decisions.append({
                                "id": row.url.rstrip("/").rsplit("/", 1)[-1],
                                "title": row.title, "url": row.url,
                                "decision": "excluded", "reasons": reasons,
                            })
                        continue
                    row.urgent = row.urgent or normalize.is_urgent(row.title, row.text)
                    kept.append(row)
                    if row.source == "feinaactiva":
                        policy_decisions.append({
                            "id": row.url.rstrip("/").rsplit("/", 1)[-1],
                            "title": row.title, "url": row.url,
                            "decision": "kept", "reasons": [],
                        })

                inserted, existing = dbmod.upsert_many(con, [r.row() for r in kept])

                info = report.normalize_source_info(name, raw_info, kept=len(kept), discarded=discarded)
                if isinstance(raw_info, dict) and "found" in raw_info:
                    extra = info.setdefault("extra", {})
                    extra["existing_duplicates"] = existing
                    extra["duplicates"] = int(extra.get("duplicates", 0)) + existing
                    extra["policy_discarded"] = discarded
                    extra["accepted"] = len(kept)
                    extra["new_records"] = inserted
                    extra["errors"] = int(raw_info.get("errors", info["http_errors"] + info["parse_errors"]))
                    extra["rejected"] = int(extra.get("rejected", 0)) + discarded
                    if name == "feinaactiva":
                        extra["policy_decisions"] = policy_decisions
                    info["new"] = inserted
                info["elapsed_ms"] = int((time.monotonic() - started) * 1000)
                run_report["sources"][name] = {"ok": True, **info}
                warn_txt = f" warnings={info['warnings']}" if info["warnings"] else ""
                extra = info.get("extra", {})
                audit = (f" found={extra['found']} verified={extra['verified']} rejected={extra['rejected']}"
                         f" duplicates={extra['duplicates']} errors={extra['errors']}"
                         if "found" in extra else "")
                print(f"[ok] {name}: listed={info['listed']} kept={len(kept)} discarded={discarded} detail={info['detail_fetched']} cache={info['cache_hits']} http_err={info['http_errors']} parse_err={info['parse_errors']}{audit}{warn_txt}")
            except Exception as e:
                elapsed_ms = int((time.monotonic() - started) * 1000)
                run_report["sources"][name] = {"ok": False, "error": repr(e), "elapsed_ms": elapsed_ms}
                print(f"[X ] {name}: {e}", file=sys.stderr)
                continue

    if not args.build_only:
        dbmod.refresh_active(con, days=14)
    elif con.execute("SELECT COUNT(*) FROM jobs WHERE active=1").fetchone()[0] == 0:
        dbmod.refresh_active(con, days=14, anchor_to_latest=True)
    dbmod.invalidate_unverified_legacy(con)
    try:
        dbmod.score_rows(con)
    except Exception:
        pass

    rows = all_rows(con, only_active=True)
    # Índice vivo para el badge de novedades de la página (lo commitea el scrape
    # y lo publica Pages como jobs.json; la página lo fetchea con cache-buster).
    Path("data/jobs.json").write_text(
        json.dumps(jobs_index_payload(rows), ensure_ascii=False), encoding="utf-8")
    active_urls = {r["url"] for r in rows}
    historical_jobandtalent = [
        dict(r) for r in con.execute(
            "SELECT * FROM jobs WHERE source='jobandtalent' AND active=0 ORDER BY last_seen DESC"
        )
        if r["url"] not in active_urls
    ]
    total = con.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
    active = con.execute("SELECT COUNT(*) FROM jobs WHERE active=1").fetchone()[0]
    sources_in_active_db = {
        r[0]: r[1] for r in con.execute("SELECT source, COUNT(*) FROM jobs WHERE active=1 GROUP BY source ORDER BY source")
    }
    run_report["finished_at"] = datetime.now(timezone.utc).isoformat()
    run_report["total_jobs"] = total
    run_report["active_jobs"] = active
    run_report["active_window_days"] = 14
    run_report["sources_registered"] = sorted(SOURCES)
    run_report["sources_executed"] = sorted(run_report["sources"].keys())
    run_report["sources_with_last_run_results"] = sorted(
        k for k, v in run_report["sources"].items()
        if v.get("ok") and int(v.get("listed") or 0) > 0
    )
    run_report["sources_in_active_db"] = sources_in_active_db
    # escribir el reporte ANTES de build(): html.build lee report.json para la
    # línea de estado; si se escribe después, el HTML muestra el reporte viejo.
    Path("data/report.json").write_text(json.dumps(run_report, indent=2, ensure_ascii=False), encoding="utf-8")

    out = build(rows, historical_jobandtalent)

    print(f"\nHTML: {out}  ({active}/{total} activas)")
    if any(not v.get("ok") for v in run_report["sources"].values()):
        print(f"Fuentes FAIL: {[k for k,v in run_report['sources'].items() if not v.get('ok')]}", file=sys.stderr)


if __name__ == "__main__":
    main()
