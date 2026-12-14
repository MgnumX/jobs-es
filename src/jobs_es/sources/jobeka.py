"""Jobeka — agregador logística (solo con pago explícito, sector logistica)."""
import re

from .. import httpclient as hc, register, report
from ..models import Job
from ..normalize import classify_hiring_channel, classify_text, extract_city_from_title, parse_salary_strict, sector_of

NAME = "jobeka"
BASE = "https://es.jobeka.com"
LIST = BASE + "/empleos-logistica?page={page}"

_RE_LINK = re.compile(r'href="(https://es\.jobeka\.com/oferta-[^"]+)"', re.I)


def _listing(pages: int = 8) -> dict[str, str]:
    out: dict[str, str] = {}
    fails = 0
    for page in range(1, pages + 1):
        url = LIST.format(page=page)
        try:
            html = hc.get(url, source=NAME).text
        except Exception:
            fails += 1
            if fails >= 2:
                break
            continue
        links = _RE_LINK.findall(html)
        if not links:
            fails += 1
            if fails >= 2:
                break
            continue
        uniq = []
        for l in links:
            # normalize: remove ?source
            base = l.split("?")[0]
            if base not in out:
                uniq.append(base)
        if not uniq:
            fails += 1
            if fails >= 2:
                break
            continue
        for link in uniq:
            # title hint from next <a> text? Use slug as fallback
            # Try to extract title near link
            # Look ahead 2000 chars for <a ...>Title</a>
            # Simpler: use slug
            try:
                # link like https://es.jobeka.com/oferta-528... -> need title from HTML near link
                # Find surrounding <h2> like earlier structure: <a ... oferta-...>Title</a>
                # Use regex for this specific link
                pat = re.compile(re.escape(link) + r'[^>]*>(.*?)</a>', re.S | re.I)
                m = re.search(pat.pattern, html, re.S | re.I)
                # Actually search directly
                m2 = re.search(r'href="' + re.escape(link) + r'"[^>]*>(.*?)</a>', html, re.S | re.I)
                title = hc.strip_tags(m2.group(1)).strip() if m2 else ""
            except Exception:
                title = ""
            if not title or len(title) < 5:
                # fallback slug not useful, use empty and detail will refine
                title = ""
            out[link.split("?")[0]] = title
        fails = 0
        if len(uniq) < 10:
            break
    return out


def _detail(url: str) -> dict:
    html = hc.get(url, source=NAME).text
    text = hc.strip_tags(html)
    # Title from <title> or <h1>
    m = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
    title = hc.strip_tags(m.group(1)).strip() if m else ""
    # Jobeka title often like "Ejecutivo/a Comercial junior- Sector Logística y Transporte Madrid | Jobeka" -> clean
    title = title.split("|")[0].strip()[:80]
    # Remove location suffix " Madrid"
    # Keep as is, sector will be logistica anyway
    sector = sector_of(title, text)
    if sector != "logistica":
        sector = "logistica"
    housing, food = classify_text(text)
    parsed = parse_salary_strict(text)
    city = extract_city_from_title(title)
    return {"title": title, "city": city, "text": text, "sector": sector, "housing": housing, "food": food, **parsed}


@register("jobeka")
def run(con, *, pages: int = 6, detail_budget: int = 80, budget: int | None = None, opts: dict | None = None, **_) -> tuple[list[Job], dict]:
    if budget is not None:
        detail_budget = budget
    opts = opts or {}
    info = report.new_info()
    if opts.get("no_detail"):
        detail_budget = 0
    pages = pages or 6
    if pages == 12 and not opts.get("limit"):
        pages = 6
    try:
        listing = _listing(pages)
    except Exception:
        info["http_errors"] += 1
        return [], info
    info["listed"] = len(listing)
    if not listing:
        report.add_warning(info, "zero_cards")
        return [], info
    jobs: list[Job] = []
    for url, hint in listing.items():
        city = extract_city_from_title(hint)
        jobs.append(Job(source=NAME, url=url, title=hint, company="",
                        city=city, province=city, sector="logistica", direct=False,
                        hiring_channel=classify_hiring_channel(NAME, "", False)))
    from ..db import known_ids, mark_revalidation_checked, pending_revalidation_rows
    seen = known_ids(con, {j.id for j in jobs})
    fresh = [j for j in jobs if j.id not in seen]
    info["new"] = len(fresh)
    to_fetch = fresh[:detail_budget]
    filtered: list[Job] = []
    for job in jobs:
        if job.id in seen:
            # keep seen regardless (already filtered before)
            filtered.append(job)
    fetched_ids: set[str] = set()
    for j in to_fetch:
        try:
            d = _detail(j.url)
        except Exception:
            info["http_errors"] += 1
            continue
        info["detail_fetched"] += 1
        fetched_ids.add(j.id)
        # logistica pura: aunque sin €/h, se guarda para estimar vía convenio (como Turijobs)
        # ponytail: no exigir explicit para Jobeka agregador, si hay hourly se marca REAL si no ESTIMADO
        j.title = d["title"] or j.title or "Operario Logística"
        if not j.city:
            extracted = d.get("city") or extract_city_from_title(j.title)
            if extracted:
                j.city = extracted
                j.province = extracted
        j.sector = "logistica"
        j.housing, j.food = d["housing"], d["food"]
        j.hourly = d["hourly"]
        j.salary_text = d["salary_text"]
        j.salary_kind = d["salary_kind"]
        j.gross_status = d["gross_status"]
        j.salary_basis = d["salary_basis"]
        j.hiring_channel = classify_hiring_channel(NAME, j.company, False)
        j.text = d["text"][:1500]
        filtered.append(j)
    # Revalidate active legacy_invalidated rows not already refreshed in this run
    rem_budget = max(0, max(60, detail_budget) - len(to_fetch))
    for r in pending_revalidation_rows(con, NAME, limit=rem_budget):
        if r["id"] in fetched_ids:
            continue
        try:
            d = _detail(r["url"])
        except Exception:
            info["http_errors"] += 1
            mark_revalidation_checked(con, r["id"], "revalidation_unavailable_or_unverified")
            continue
        info["detail_fetched"] += 1
        rj = Job(
            source=NAME,
            url=r["url"],
            title=d["title"] or r.get("title") or "Operario Logística",
            company=r.get("company") or "",
            city=(r.get("city") or "").strip() or d.get("city") or extract_city_from_title(d["title"] or ""),
            province=(r.get("province") or "").strip() or d.get("city") or "",
            sector="logistica",
            salary_text=d["salary_text"],
            hourly=d["hourly"],
            salary_kind=d["salary_kind"],
            gross_status=d["gross_status"],
            salary_basis=d["salary_basis"] if d["hourly"] is not None else "revalidation_unavailable_or_unverified",
            hiring_channel=classify_hiring_channel(NAME, r.get("company") or "", False),
            housing=d["housing"],
            food=d["food"],
            direct=False,
            posted_at=r.get("posted_at") or "",
            text=d["text"][:1500],
        )
        filtered.append(rj)
    # también incluir los no fetcheados (fuera de budget) como stubs logistica para no perder volumen
    for job in fresh[detail_budget:]:
        if job.id not in {j.id for j in filtered} and job.id not in seen:
            # keep stub as logistica sin salario (estimado luego)
            job.sector = "logistica"
            filtered.append(job)
    return filtered, info
