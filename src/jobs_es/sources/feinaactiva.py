"""Feina Activa (SOC): official XML feed; opt-in and detail-verified."""
import datetime as dt
from html import unescape
import re
import unicodedata
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET

from selectolax.lexbor import LexborHTMLParser

from .. import httpclient as hc, register, report
from ..models import Job
from ..normalize import _num, classify_hiring_channel, classify_text, is_ett, sector_of

NAME = "feinaactiva"
FEED = "https://feinaactiva.gencat.cat/api/offers/offers-xml"
_ROOT = "feinaactiva.gencat.cat"
_SECTORS = {"industria", "logistica", "artes_graficas"}
_MAX_DETAILS = 20
_MAX_XML_BYTES = 10 * 1024 * 1024
_UNSAFE_XML = re.compile(r"<!(?:DOCTYPE|ENTITY)\b", re.I)
_AMOUNT = r"(?:\d{1,3}(?:[.,]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?)"
_WEEKLY = re.compile(
    r"(\d{1,2}(?:[.,]\d+)?)\s*(?:hores?|horas?|h)\s*(?:[-–,]\s*(?:jornada\s*)?)?"
    r"(?:setmanals?|semanales|/\s*(?:setmana|semana|sem))", re.I)
_DATE = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b")
_DETAIL_DATE = re.compile(r"(?:data publicaci[oó]|fecha de publicaci[oó]n)\s*:\s*(\d{1,2}/\d{1,2}/\d{4})", re.I)
_SALARY_STATEMENT = re.compile(
    rf"(?P<label>(?:salari|salario)\s+(?:(?P<period_a>mensual|anual|per\s+hora|por\s+hora|hora)\s+(?P<condition_a>brut(?:[oa]s?)?|net(?:[oa]s?)?)|"
    rf"(?P<condition_b>brut(?:[oa]s?)?|net(?:[oa]s?)?)\s+(?P<period_b>mensual|anual|per\s+hora|por\s+hora|hora)|"
    rf"(?P<period_c>mensual|anual|per\s+hora|por\s+hora|hora)))\s*:?[ \t]*(?:(?:des\s+de|desde|from)\s*)?['’\"]?"
    rf"(?P<low>{_AMOUNT})['’\"]?(?:\s*€)?(?:\s*(?:fins\s+a|hasta|to|[-–])\s*['’\"]?(?P<high>{_AMOUNT})['’\"]?\s*€?)?", re.I)
_MONTHLY_GROSS_VARIANT = re.compile(
    rf"(?:remuneraci[oó]n?|retribuci[oó]n?)\s+brut(?:a|o)\s+(?:de\s+)?"
    rf"(?P<amount>{_AMOUNT})\s*€?\s*(?:al\s+mes|mensual)", re.I)
_HOURLY_GROSS = re.compile(
    rf"(?P<amount>{_AMOUNT})\s*(?P<condition>brut(?:[oa]s?)?|b)\s*/\s*h(?:ora)?\b", re.I)
_PAYS = re.compile(r"\b(\d{1,2})\s+pag(?:as|ues)\b", re.I)
_REQUIREMENTS = re.compile(r"(?:requisits|requisitos)\s+(.+?)\s+(?:condicions del lloc de treball|condiciones del puesto de trabajo)", re.I)
_APPLY = re.compile(r"inscriure\s*['’]?m\b|inscribirme|inscribirme", re.I)
_OPTIONAL_REQUIREMENT = re.compile(
    r"\b(?:valorable?s?|se valorara(?:n)?|deseable?s?|preferible?s?|preferiblemente|"
    r"a valorar|opcional|no imprescindible|no es imprescindible|nice to have)\b", re.I)
_CATALAN_SECTORS = (
    ("artes_graficas", re.compile(r"arts? grafiques?|impressio|impremta|preimpressio|postimpressio|serigrafia|offset|flexografia|enquadernacio|rotulacio")),
    ("logistica", re.compile(r"magatzem|carreto elevador|carretilla|repartiment|repartidor|transport|camio|conductor|logistica|mozo|almacen|paletitzacio|picking|expedicio|distribucio")),
    ("industria", re.compile(r"produccio|fabricacio|industrial|industria|manufactura|manteniment|mecanitzat|soldadura|envasament|embalatge|operari|muntatge|ensamblatge")),
)
_CATALAN_HOSPITALITY = re.compile(r"cambrer|cuiner|cuina|hotel|restaurant|menjador|recepcio|neteja")


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFD", text.lower())
    return re.sub(r"\s+", " ", "".join(c for c in text if unicodedata.category(c) != "Mn")).strip()


def _sector(title: str) -> str:
    title_sector = sector_of(title)
    if title_sector != "otros":
        return title_sector
    text = _fold(title)
    if _CATALAN_HOSPITALITY.search(text):
        return "hosteleria"
    return next((name for name, pattern in _CATALAN_SECTORS if pattern.search(text)), "otros")


def _hours(working_hours: str) -> float | None:
    match = _WEEKLY.search(working_hours or "")
    return _num(match.group(1), dot_decimal=True) if match else None


def _date(value: str) -> dt.date | None:
    match = _DATE.fullmatch(value.strip())
    if not match:
        return None
    try:
        return dt.date(int(match.group(3)), int(match.group(2)), int(match.group(1)))
    except ValueError:
        return None


def _amount(value: str) -> float | None:
    value = (value or "").strip()
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", value):
        return float(value.replace(".", ""))
    try:
        return _num(value)
    except (TypeError, ValueError):
        return None


def _section_items(page: str, *names: str) -> list[str]:
    wanted = {_fold(name) for name in names}
    tree = LexborHTMLParser(page)
    for heading in tree.css("h2, h3, h4"):
        if _fold(heading.text(separator=" ", strip=True, skip_empty=True)) not in wanted:
            continue
        section = heading.parent
        items = [
            re.sub(r"\s+", " ", item.text(separator=" ", strip=True, skip_empty=True)).strip()
            for item in section.css("li")
        ]
        items = [item for item in items if item]
        if items:
            return items
        raw = re.sub(r"\s+", " ", section.text(separator=" ", strip=True, skip_empty=True)).strip()
        heading_text = heading.text(separator=" ", strip=True, skip_empty=True)
        content = raw[len(heading_text):].strip() if raw.lower().startswith(heading_text.lower()) else raw
        return [content] if content else []
    return []


def _classify_requirements(items: list[str]) -> tuple[list[str], list[str]]:
    required, valued = [], []
    for item in items:
        clauses = re.split(r"\s*(?:[;\n•]+)\s*|(?<=[.!?])\s+", item)
        for clause in clauses:
            clause = clause.strip(" \t-•")
            if not clause:
                continue
            target = valued if _OPTIONAL_REQUIREMENT.search(_fold(clause)) else required
            target.append(clause)
    return list(dict.fromkeys(required)), list(dict.fromkeys(valued))


def _salary_evidence(text: str, candidate: dict) -> dict:
    statements = []
    for match in _SALARY_STATEMENT.finditer(text):
        period_raw = match.group("period_a") or match.group("period_b") or match.group("period_c") or ""
        period = "hour" if "hora" in period_raw else "annual" if "anual" in period_raw else "monthly"
        condition = match.group("condition_a") or match.group("condition_b") or ""
        if not condition:
            nearby = text[match.end():match.end() + 35]
            condition_match = re.search(r"\b(brut(?:[oa]s?)?|net(?:[oa]s?)?)\b", nearby, re.I)
            condition = condition_match.group(1) if condition_match else "unknown"
        low = _amount(match.group("low"))
        high = _amount(match.group("high")) if match.group("high") else low
        if low is None:
            continue
        statements.append({
            "amount_min": low, "amount_max": high,
            "amount_min_raw": match.group("low"),
            "amount_max_raw": match.group("high") or match.group("low"),
            "period": period, "condition": "gross" if "brut" in condition.lower() else "net" if "net" in condition.lower() else "unknown",
            "source_text": match.group(0).strip(),
        })
    for match in _MONTHLY_GROSS_VARIANT.finditer(text):
        amount = _amount(match.group("amount"))
        if amount is not None:
            statements.append({
                "amount_min": amount, "amount_max": amount,
                "amount_min_raw": match.group("amount"),
                "amount_max_raw": match.group("amount"),
                "period": "monthly", "condition": "gross",
                "source_text": match.group(0).strip(),
            })
    for match in _HOURLY_GROSS.finditer(text):
        amount = _amount(match.group("amount"))
        if amount is not None:
            statements.append({
                "amount_min": amount, "amount_max": amount,
                "amount_min_raw": match.group("amount"),
                "amount_max_raw": match.group("amount"),
                "period": "hour", "condition": "gross",
                "source_text": match.group(0).strip(),
            })

    pays_match = _PAYS.search(text)
    pays = int(pays_match.group(1)) if pays_match else None
    detail_hours = _hours(text)
    feed_hours = candidate.get("weekly_hours")
    hours_conflict = bool(detail_hours and feed_hours and detail_hours != feed_hours)
    weekly_hours = None if hours_conflict else detail_hours or feed_hours

    selected = next((s for s in statements if s["period"] == "hour" and s["condition"] == "gross"), None)
    selected = selected or next((s for s in statements
                     if s["period"] == "monthly" and s["amount_min"] == candidate.get("salary_min")), None)
    selected = selected or next((s for s in statements if s["amount_min"] == candidate.get("salary_min")), None)
    if selected is None and statements:
        selected = statements[0]
    if selected and selected["period"] == "monthly" and not pays:
        selected = next((s for s in statements
                         if s["period"] == "annual" and s["condition"] == "gross"), selected)

    hourly = None
    basis = None
    if selected and selected["condition"] == "gross":
        if selected["period"] == "hour":
            hourly, basis = selected["amount_min"], "tarifa bruta por hora publicada"
        elif selected["period"] == "annual" and weekly_hours:
            hourly = selected["amount_min"] / (weekly_hours * 52)
            basis = f"importe bruto anual inferior / {weekly_hours:g} h semanales / 52 semanas"
        elif selected["period"] == "monthly" and pays and weekly_hours:
            hourly = selected["amount_min"] * pays / (weekly_hours * 52)
            basis = f"importe bruto mensual inferior × {pays} pagas / {weekly_hours:g} h semanales / 52 semanas"

    reasons = []
    if not selected:
        reasons.append("salario de la ficha no identificable")
    elif selected["condition"] != "gross":
        reasons.append("salario neto o condición bruto/neto no confirmada")
    elif selected["period"] == "monthly" and not pays:
        reasons.append("número de pagas no indicado")
    if selected and selected["period"] in {"monthly", "annual"} and not weekly_hours:
        reasons.append("horas semanales exactas no indicadas")
    if hours_conflict:
        reasons.append("horas semanales feed/ficha en conflicto")
    if (selected and selected["period"] != "hour" and candidate.get("salary_min") is not None
            and not any(s["amount_min"] == candidate["salary_min"] for s in statements)):
        reasons.append("importe mínimo de feed y ficha no coincide")
        hourly = None
        basis = None
    monthly_gross_minima = {
        s["amount_min"] for s in statements
        if s["period"] == "monthly" and s["condition"] == "gross"
    }
    if len(monthly_gross_minima) > 1:
        reasons.append("importes brutos mensuales en conflicto")
        hourly = None
        basis = None

    display = []
    for statement in statements:
        amount = statement["amount_min_raw"]
        if statement["amount_max_raw"] != amount:
            amount += f"–{statement['amount_max_raw']}"
        unit = {"monthly": "€/mes", "annual": "€/año", "hour": "€/hora"}[statement["period"]]
        condition = {"gross": "brutos", "net": "netos", "unknown": "condición no indicada"}[statement["condition"]]
        display.append(f"{amount} {unit} {condition} [{statement['source_text']}]")
    if not display and candidate.get("salary_min_raw"):
        display.append(f"{candidate['salary_min_raw']} (feed; período y condición no confirmados)")
    display.extend([
        f"{pays} pagas" if pays else "pagas no indicadas",
        f"{weekly_hours:g} horas/semana" if weekly_hours else "horas semanales no indicadas",
    ])
    display.append(
        f"equivalencia bruta verificable: {hourly:.2f} €/h ({basis})"
        if hourly is not None else "equivalencia €/h no verificable: " + "; ".join(dict.fromkeys(reasons))
    )
    return {
        "statements": statements, "selected": selected, "pays": pays,
        "weekly_hours": weekly_hours, "hours_conflict": hours_conflict,
        "hourly": hourly, "hourly_basis": basis,
        "unverifiable_reasons": list(dict.fromkeys(reasons)),
        "salary_text": "; ".join(display),
    }


def _detail_url(url: str) -> bool:
    parts = urlsplit(url)
    return (parts.scheme == "https" and parts.hostname == _ROOT
            and bool(re.fullmatch(r"/(?:ca/)?search/offers/detail/[A-Za-z0-9_-]+/?", parts.path)))


def parse_feed(xml: str, *, today: dt.date | None = None) -> tuple[list[dict], dict]:
    if len(xml.encode("utf-8", errors="ignore")) > _MAX_XML_BYTES:
        raise ValueError("XML feed exceeds maximum size")
    if _UNSAFE_XML.search(xml):
        raise ValueError("XML DOCTYPE/ENTITY declarations are forbidden")
    today = today or dt.date.today()
    root = ET.fromstring(xml)
    ads = root.findall(".//ad")
    candidates = []
    seen = set()
    duplicates = discarded = 0
    for ad in ads:
        get = lambda name: (ad.findtext(name) or "").strip()
        posted = _date(get("date"))
        title, content = get("title"), get("content")
        company, url = get("company"), get("url")
        salary_min, salary_max = _amount(get("salaryMin")), _amount(get("salaryMax"))
        weekly_hours = _hours(get("workingHours"))
        sector = _sector(title)
        if (get("status") != "PUBLISHED" or not posted or not 0 <= (today - posted).days <= 14
                or sector not in _SECTORS or not get("id") or not _detail_url(url)
                or urlsplit(url).path.rstrip("/").split("/")[-1] != get("id")
                or not salary_min or salary_min <= 0):
            discarded += 1
            continue
        key = (get("id"), urlsplit(url)._replace(query="", fragment="").geturl())
        if key in seen:
            duplicates += 1
            continue
        seen.add(key)
        candidates.append({
            "id": get("id"), "url": url, "title": title, "company": company,
            "city": get("city"), "province": get("region"), "sector": sector,
            "posted_at": posted.isoformat(), "salary_min": salary_min,
            "salary_max": salary_max, "salary_min_raw": get("salaryMin"),
            "salary_max_raw": get("salaryMax"), "weekly_hours": weekly_hours,
            "feed_requirements": [get("experience"), get("requirements")],
            "text": " ".join(filter(None, (content, get("experience"), get("requirements"), get("contract")))),
        })
    return candidates, {"listed": len(ads), "found": len(candidates) + duplicates,
                        "discarded": discarded, "duplicates": duplicates}


def _parse_detail(candidate: dict, page: str) -> tuple[Job | None, dict]:
    text = unescape(hc.strip_tags(page))
    folded = _fold(text)
    if candidate["id"].lower() not in folded or _fold(candidate["title"]) not in folded:
        return None, {"reason": "referencia_o_titulo_no_coincide"}
    date_match = _DETAIL_DATE.search(text)
    detail_date = _date(date_match.group(1)) if date_match else None
    if not detail_date or detail_date.isoformat() != candidate["posted_at"]:
        return None, {"reason": "fecha_de_publicacion_no_coincide"}
    requirements = _section_items(page, "Requisits", "Requisitos")
    if not requirements:
        match = _REQUIREMENTS.search(text)
        requirements = [match.group(1).strip()] if match else []
    if not requirements:
        return None, {"reason": "seccion_de_requisitos_ausente"}
    if not _APPLY.search(folded):
        return None, {"reason": "oferta_sin_inscripcion_abierta"}

    feed_required, feed_valued = _classify_requirements(candidate.get("feed_requirements", []))
    detail_required, detail_valued = _classify_requirements(requirements)
    required = list(dict.fromkeys(feed_required + detail_required))
    valued = list(dict.fromkeys(feed_valued + detail_valued))
    salary = _salary_evidence(text, candidate)
    requirements_text = (
        candidate["text"]
        + "\n[FA_REQUIRED]\n" + "\n".join(required)
        + "\n[FA_VALUED]\n" + "\n".join(valued)
    )
    housing, food = classify_text(candidate["text"])
    sel = salary.get("selected") or {}
    if salary["hourly"] is not None:
        s_kind = "published_hourly" if salary["hourly_basis"] == "tarifa bruta por hora publicada" else "calculated_verified"
        g_status = "confirmed_gross"
    elif salary["statements"]:
        s_kind = "estimated"
        cond = sel.get("condition")
        g_status = "confirmed_gross" if cond == "gross" else "net" if cond == "net" else "unspecified"
    else:
        s_kind = "unknown"
        g_status = "unknown"
    is_direct = not is_ett(candidate["company"])
    job = Job(
        source=NAME, url=candidate["url"], title=candidate["title"][:120],
        company=candidate["company"], city=candidate["city"], province=candidate["province"],
        sector=candidate["sector"], salary_text=salary["salary_text"],
        hourly=salary["hourly"], salary_kind=s_kind, gross_status=g_status,
        salary_basis=salary["hourly_basis"] or "unverifiable_or_missing",
        hiring_channel=classify_hiring_channel(NAME, candidate["company"], is_direct),
        housing=housing, food=food,
        direct=is_direct, posted_at=candidate["posted_at"],
        text=requirements_text[:8000],
    )
    return job, {
        "reason": None,
        "requirements": {"required": required, "valued": valued},
        "salary": {
            "statements": salary["statements"], "pays": salary["pays"],
            "weekly_hours": salary["weekly_hours"],
            "hourly_basis": salary["hourly_basis"],
            "unverifiable_reasons": salary["unverifiable_reasons"],
            "hourly": round(salary["hourly"], 2) if salary["hourly"] is not None else None,
        },
    }


def parse_detail(candidate: dict, page: str) -> Job | None:
    return _parse_detail(candidate, page)[0]


@register(NAME, enabled_by_default=False)
def run(con, *, detail_budget: int = 20, budget: int | None = None,
        opts: dict | None = None, today: dt.date | None = None, **_) -> tuple[list[Job], dict]:
    opts = opts or {}
    limit = min(_MAX_DETAILS, max(0, budget if budget is not None else detail_budget))
    info = report.new_info()
    info["feed_checked_at"] = (today or dt.date.today()).isoformat()
    info["attribution"] = "Generalitat de Catalunya, Departament d'Empresa i Treball — SOC, Feina Activa"
    info["verified_offers"] = []
    info["rejected_offers"] = []
    info["error_offers"] = []
    try:
        response = hc.get(FEED, source=NAME, retries=0)
    except Exception:
        info["http_errors"] += 1
        info["errors"] = 1
        report.add_warning(info, "feed_unavailable")
        return [], info
    try:
        candidates, counts = parse_feed(response.text, today=today)
    except (ET.ParseError, ValueError):
        info["parse_errors"] += 1
        info["errors"] = 1
        report.add_warning(info, "invalid_feed")
        return [], info
    info.update(counts)
    info["not_checked"] = max(0, len(candidates) - limit)
    info["verified"] = 0
    info["rejected"] = 0
    info["candidates"] = [{
        "id": c["id"], "title": c["title"], "url": c["url"],
        "posted_at": c["posted_at"], "salary_min": c["salary_min_raw"],
        "salary_max": c["salary_max_raw"], "feed_weekly_hours": c["weekly_hours"],
    } for c in candidates]
    if opts.get("no_detail") or limit == 0:
        if candidates:
            report.add_warning(info, "detail_required_for_verification")
        return [], info
    if info["not_checked"]:
        report.add_warning(info, "detail_budget_exceeded")

    jobs = []
    for candidate in candidates[:limit]:
        try:
            page = hc.get(candidate["url"], source=NAME, retries=0).text
        except Exception as exc:
            info["http_errors"] += 1
            info["error_offers"].append({
                "id": candidate["id"], "title": candidate["title"],
                "url": candidate["url"], "error": str(exc),
            })
            continue
        info["detail_fetched"] += 1
        job, evidence = _parse_detail(candidate, page)
        if job is None:
            info["rejected"] += 1
            info["parse_errors"] += 1
            info["rejected_offers"].append({
                "id": candidate["id"], "title": candidate["title"],
                "url": candidate["url"], "reason": evidence["reason"],
            })
            continue
        info["verified"] += 1
        jobs.append(job)
        info["verified_offers"].append({
            "id": candidate["id"], "title": job.title, "url": job.url,
            "posted_at": job.posted_at,
            "hourly": round(job.hourly, 2) if job.hourly is not None else None,
            "salary_text": job.salary_text, "sector": job.sector,
            "salary": evidence["salary"],
            "requirements": evidence["requirements"],
        })
    info["errors"] = info["http_errors"] + info["parse_errors"]
    return jobs, info
