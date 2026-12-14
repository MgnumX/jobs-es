"""Reproducible statistical snapshot and shareable transparency chart (stdlib only)."""
from collections import Counter, defaultdict
from datetime import datetime, timezone
from html import escape
import json
from pathlib import Path
import re
import statistics
import subprocess

from .normalize import RENT_METADATA

ROOT = Path(__file__).resolve().parents[2]
HTML_PATH = ROOT / "jobs_es.html"
REPORT_PATH = ROOT / "data" / "report.json"
SNAPSHOT_OUT = ROOT / "data" / "analysis_snapshot.json"
SVG_OUT = ROOT / "assets" / "salary-snapshot.svg"


def _git_sha(root: Path = ROOT) -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], cwd=root, text=True
        ).strip()
    except Exception:
        return "unknown"


def load_jobs_from_html(html_path: Path = HTML_PATH) -> list[dict]:
    txt = html_path.read_text(encoding="utf-8")
    m = re.search(r"const JOBS=(\[.*?\]);const STATUS=", txt)
    if not m:
        raise ValueError("Could not locate embedded JOBS JSON in HTML")
    return json.loads(m.group(1).replace("<\\/", "/").replace("\\/", "/"))


def _summary_stats(values: list[float]) -> dict:
    if not values:
        return {"n": 0, "median": None, "min": None, "max": None}
    s = sorted(values)
    return {
        "n": len(s),
        "median": round(statistics.median(s), 2),
        "min": round(s[0], 2),
        "max": round(s[-1], 2),
    }


def build_snapshot(jobs: list[dict], report: dict | None = None, *, git_sha: str | None = None) -> dict:
    """Build a strictly reconciled statistical snapshot from active HTML jobs + report.json."""
    report = report or {}
    n_active = len(jobs)

    by_kind = Counter(j.get("salary_kind") or "unknown" for j in jobs)
    by_state = Counter(j.get("salary_state") or "no_salary_extracted" for j in jobs)
    by_gross = Counter(j.get("gross_status") or "unknown" for j in jobs)
    by_channel = Counter(j.get("hiring_channel") or "unknown" for j in jobs)
    by_source = Counter(j.get("source") or "unknown" for j in jobs)
    by_sector = Counter(j.get("sector") or "otros" for j in jobs)
    by_rent_scope = Counter(j.get("rent_scope") or "generic_fallback" for j in jobs)

    # Strict arithmetic reconciliation (Amendment 7)
    for label, counts in (
        ("salary_kind", by_kind),
        ("salary_state", by_state),
        ("gross_status", by_gross),
        ("hiring_channel", by_channel),
        ("source", by_source),
        ("sector", by_sector),
        ("rent_scope", by_rent_scope),
    ):
        if sum(counts.values()) != n_active:
            raise AssertionError(f"Reconciliation failed for {label}: {sum(counts.values())} != {n_active}")

    verified = [
        j for j in jobs
        if j.get("salary_kind") in {"published_hourly", "calculated_verified"}
        and j.get("hourly") is not None
        and j.get("gross_status") != "net"
    ]
    confirmed_gross = [j for j in verified if j.get("gross_status") == "confirmed_gross"]
    unspecified_gross = [j for j in verified if j.get("gross_status") == "unspecified"]
    net_hourly = [j for j in jobs if j.get("salary_kind") == "published_hourly" and j.get("gross_status") == "net"]

    if len(confirmed_gross) + len(unspecified_gross) != len(verified):
        raise AssertionError("Verified gross/unspecified partition does not reconcile")

    # Coverage by source & channel
    src_breakdown = {}
    for src in sorted(by_source):
        sub = [j for j in jobs if j.get("source") == src]
        ver = [j for j in sub if j in verified]
        cg = [j for j in ver if j.get("gross_status") == "confirmed_gross"]
        ug = [j for j in ver if j.get("gross_status") == "unspecified"]
        src_breakdown[src] = {
            "n_active": len(sub),
            "n_verified_hourly": len(ver),
            "coverage_pct": round(len(ver) / len(sub) * 100, 1) if sub else 0.0,
            "confirmed_gross": _summary_stats([float(j["hourly"]) for j in cg]),
            "unspecified_gross": _summary_stats([float(j["hourly"]) for j in ug]),
        }

    channel_breakdown = {}
    for ch in sorted(by_channel):
        sub = [j for j in jobs if j.get("hiring_channel") == ch]
        ver = [j for j in sub if j in verified]
        cg = [j for j in ver if j.get("gross_status") == "confirmed_gross"]
        ug = [j for j in ver if j.get("gross_status") == "unspecified"]
        channel_breakdown[ch] = {
            "n_active": len(sub),
            "n_verified_hourly": len(ver),
            "coverage_pct": round(len(ver) / len(sub) * 100, 1) if sub else 0.0,
            "confirmed_gross": _summary_stats([float(j["hourly"]) for j in cg]),
            "unspecified_gross": _summary_stats([float(j["hourly"]) for j in ug]),
        }

    # Municipal rent-ratio rankings: exclude province & generic_fallback (Amendment 3)
    muni_groups: dict[str, list[dict]] = defaultdict(list)
    for j in verified:
        if j.get("rent_municipal_eligible") and (j.get("city") or "").strip():
            muni_groups[j["city"].strip()].append(j)

    municipal_rankings = []
    for city, rows in muni_groups.items():
        if len(rows) < 5:
            continue
        cg = [j for j in rows if j.get("gross_status") == "confirmed_gross"]
        ug = [j for j in rows if j.get("gross_status") == "unspecified"]
        rent_eur = rows[0].get("rent_eur")
        municipal_rankings.append({
            "city": city,
            "rent_scope": rows[0].get("rent_scope"),
            "orientative_rent_eur": rent_eur,
            "n_verified": len(rows),
            "confirmed_gross": _summary_stats([float(j["hourly"]) for j in cg]),
            "unspecified_gross": _summary_stats([float(j["hourly"]) for j in ug]),
            "median_ratio_all_verified_non_net": round(statistics.median(float(j["score"]) for j in rows if j.get("score") is not None), 2),
        })
    municipal_rankings.sort(key=lambda x: (-x["median_ratio_all_verified_non_net"], -x["n_verified"]))

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "git_sha": git_sha or _git_sha(),
        "active_window_days": report.get("active_window_days", 14),
        "sources": {
            "registered": report.get("sources_registered", []),
            "executed": report.get("sources_executed", []),
            "with_last_run_results": report.get("sources_with_last_run_results", []),
            "in_active_db": dict(sorted(by_source.items())),
        },
        "reconciliation": {
            "n_active": n_active,
            "by_salary_kind": dict(sorted(by_kind.items())),
            "by_salary_state": dict(sorted(by_state.items())),
            "pending_revalidation_count": by_state.get("pending_revalidation", 0),
            "no_salary_text_count": sum(1 for j in jobs if not (j.get("salary_text") or "").strip()),
            "by_gross_status": dict(sorted(by_gross.items())),
            "by_hiring_channel": dict(sorted(by_channel.items())),
            "by_sector": dict(sorted(by_sector.items())),
            "by_rent_scope": dict(sorted(by_rent_scope.items())),
        },
        "verified_hourly_summary": {
            "n_verified_non_net": len(verified),
            "coverage_pct": round(len(verified) / n_active * 100, 1) if n_active else 0.0,
            "confirmed_gross": _summary_stats([float(j["hourly"]) for j in confirmed_gross]),
            "unspecified_gross": _summary_stats([float(j["hourly"]) for j in unspecified_gross]),
            "net_excluded_count": len(net_hourly),
        },
        "by_source": src_breakdown,
        "by_hiring_channel": channel_breakdown,
        "municipal_rent_rankings_n5": municipal_rankings,
        "rent_metadata": RENT_METADATA,
        "caveats": [
            "Cobertura salarial desigual por fuente; no extrapolar como media del mercado laboral español.",
            "Las diferencias entre canales (directa vs ETT vs intermediario) son descriptivas, no causales.",
            "Los importes 'unspecified' no confirman literalmente si son brutos o netos.",
            "Los alquileres son supuestos orientativos internos (enero 2026); fallbacks provinciales y genéricos excluidos del ranking municipal.",
        ],
    }


def render_transparency_svg(snapshot: dict) -> str:
    """Render a Slate & Brass horizontal bar chart of verified hourly salary transparency by source."""
    rows = []
    for src, info in snapshot["by_source"].items():
        rows.append((src, info["n_active"], info["n_verified_hourly"], info["coverage_pct"]))
    rows.sort(key=lambda r: (-r[3], -r[1], r[0]))

    w, h = 920, 170 + len(rows) * 54
    bar_x, bar_w = 220, 490
    pending_n = snapshot["reconciliation"].get("pending_revalidation_count", 0)
    ver_n = snapshot["verified_hourly_summary"]["n_verified_non_net"]
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
        '<rect width="100%" height="100%" fill="#0E1318" rx="14"/>',
        '<text x="40" y="48" fill="#F2EFE9" font-family="Georgia,serif" font-size="25">Cobertura salarial horaria verificable en nuestra muestra (jobs-es)</text>',
        f'<text x="40" y="76" fill="#93A0AE" font-family="sans-serif" font-size="14">Verificadas: {ver_n}/{snapshot["reconciliation"]["n_active"]} · Pendientes de revalidación: {pending_n} · SHA {escape(snapshot["git_sha"])}</text>',
        '<line x1="40" y1="96" x2="880" y2="96" stroke="#26313D" stroke-width="1"/>',
    ]
    for i, (src, n_tot, n_ver, pct) in enumerate(rows):
        y = 130 + i * 54
        fill_w = max(4, round(bar_w * (pct / 100.0))) if n_ver > 0 else 0
        color = "#47B881" if pct >= 50 else "#D4AF6A" if pct > 0 else "#677483"
        lines.append(f'<text x="40" y="{y + 18}" fill="#F2EFE9" font-family="sans-serif" font-size="15" font-weight="600">{escape(src)}</text>')
        lines.append(f'<rect x="{bar_x}" y="{y}" width="{bar_w}" height="24" rx="6" fill="#141B22" stroke="#2A3642"/>')
        if fill_w:
            lines.append(f'<rect x="{bar_x}" y="{y}" width="{fill_w}" height="24" rx="6" fill="{color}"/>')
        lines.append(f'<text x="{bar_x + bar_w + 16}" y="{y + 17}" fill="#F2EFE9" font-family="sans-serif" font-size="14">{pct:.1f}% ({n_ver}/{n_tot})</text>')
    lines.append(f'<text x="40" y="{h - 24}" fill="#677483" font-family="sans-serif" font-size="12">Fuente: https://mgnumx.github.io/jobs-es/ · Sin backend · Datos descriptivos, no causales</text>')
    lines.append("</svg>")
    return "\n".join(lines)


def main() -> None:
    jobs = load_jobs_from_html()
    report = json.loads(REPORT_PATH.read_text(encoding="utf-8")) if REPORT_PATH.exists() else {}
    snap = build_snapshot(jobs, report)
    SNAPSHOT_OUT.write_text(json.dumps(snap, indent=2, ensure_ascii=False), encoding="utf-8")
    SVG_OUT.parent.mkdir(parents=True, exist_ok=True)
    SVG_OUT.write_text(render_transparency_svg(snap), encoding="utf-8")
    print(f"Snapshot written: {SNAPSHOT_OUT} (n_active={snap['reconciliation']['n_active']}, verified={snap['verified_hourly_summary']['n_verified_non_net']})")


if __name__ == "__main__":
    main()
