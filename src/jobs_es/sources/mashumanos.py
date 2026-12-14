"""Más Humanos: fichas públicas de producción/logística; opt-in por condiciones de uso."""
from datetime import date
from html import unescape
from html.parser import HTMLParser
import re
from urllib.parse import urljoin, urlsplit

from .. import httpclient as hc, register, report
from ..models import Job
from ..normalize import _PRICE_KILL, _num, classify_hiring_channel, classify_text, sector_of

NAME = "mashumanos"
LIST = "https://mashumanos.es/ofertas-empleo/"
_VALUE = r"(?:\d{1,3}(?:[.,]\d{3})+(?:[.,]\d{1,2})?|\d{1,3}(?:\.\d{3})*[.,]\d{1,2}|\d{1,6})"
_RANGE = rf"(?P<low>{_VALUE})(?:\s*(?:[-–—]|a|hasta)\s*(?P<high>{_VALUE}))?"
_UNIT = r"(?:por\s*hora|/\s*(?:h|hora)\b|hora(?:ria)?|(?:por|al|/)\s*mes|mensual(?:es)?|(?:por|al|/)\s*a[ñn]o|anual(?:es)?)"
_GROSS_AFTER = re.compile(rf"{_RANGE}\s*(?:€|EUR)\s*brut[oa]s?\s*(?P<unit>{_UNIT})", re.I)
_GROSS_BEFORE = re.compile(
    rf"brut[oa]s?\s+(?P<unit>{_UNIT})\s*(?:de|:)?\s*{_RANGE}\s*(?:€|EUR)", re.I)
_WEEKLY_HOURS = re.compile(
    r"\b(\d{1,2}(?:[.,]\d+)?)\s*(?:h(?:oras?)?\.?)\s*(?:/\s*(?:sem(?:ana)?)|a\s+la\s+semana|por\s+semana|semanal(?:es)?)\b", re.I)
_DATE = re.compile(r"\b(\d{1,2})\s+de\s+(enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|setiembre|octubre|noviembre|diciembre)\s+de\s+(\d{4})\b", re.I)
_MONTHS = {"enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5,
           "junio": 6, "julio": 7, "agosto": 8, "septiembre": 9,
           "setiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12}
_CLOSED = re.compile(r"vacante\s+cubierta|oferta\s+cerrada|proceso\s+(?:de\s+selecci[oó]n\s+)?finalizado|ya\s+no\s+est[aá]\s+disponible|no\s+se\s+admiten\s+m[aá]s\s+candidaturas", re.I)
_APPLY = re.compile(r"env[ií]e\s+su\s+solicitud|inscr[ií]b", re.I)
_CAPTCHA_ERROR = re.compile(r"recaptcha.{0,80}clave.{0,30}no\s+v[aá]lida", re.I)


class _Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.urls = []

    def handle_starttag(self, tag, attrs):
        if tag != "a":
            return
        href = dict(attrs).get("href", "")
        full = urljoin(LIST, href)
        parts = urlsplit(full)
        if (parts.hostname not in {"mashumanos.es", "www.mashumanos.es"}
                or not re.fullmatch(r"/ofertas-empleo/[^/]+/?", parts.path)):
            return
        link = f"https://mashumanos.es{parts.path.rstrip('/')}"
        if link not in self.urls:
            self.urls.append(link)


def parse_listing(html: str) -> list[str]:
    parser = _Links()
    parser.feed(html)
    return parser.urls


def parse_gross_salary(text: str) -> tuple[float | None, str]:
    """Return the conservative gross €/h equivalent and its published basis."""
    weekly = _WEEKLY_HOURS.search(text[:6000])
    annual_hours = _num(weekly.group(1), dot_decimal=True) * 52 if weekly else None
    for pattern in (_GROSS_AFTER, _GROSS_BEFORE):
        for match in pattern.finditer(text[:6000]):
            before = text[max(0, match.start() - 100):match.start()]
            clause = re.split(r"[.;\n]", before)[-1]
            if _PRICE_KILL.search(clause):
                continue

            amount = _num(match.group("low"))
            unit = match.group("unit").lower()
            salary_text = match.group(0).strip()
            if "hora" in unit or re.search(r"/\s*h\b", unit):
                hourly = amount
            elif "mes" in unit or "mensual" in unit:
                if not annual_hours:
                    continue
                nearby = text[max(0, match.start() - 100):match.end() + 100]
                pays = re.search(r"\b(12|14)\s+pagas?\b", nearby, re.I)
                periods = int(pays.group(1)) if pays else 12
                hourly = amount * periods / annual_hours
                salary_text += f" ({periods} pagas)" if pays else " (sin extras computadas)"
            else:
                if not annual_hours:
                    continue
                hourly = amount / annual_hours

            if hourly >= 4.5:
                return hourly, salary_text
    return None, ""


def _visible_text(html: str) -> str:
    return unescape(hc.strip_tags(html))


def _posted(text: str) -> str:
    match = _DATE.search(text)
    if not match:
        return ""
    return date(int(match.group(3)), _MONTHS[match.group(2).lower()], int(match.group(1))).isoformat()


def parse_detail(url: str, html: str) -> Job | None:
    parts = urlsplit(url)
    if parts.hostname not in {"mashumanos.es", "www.mashumanos.es"}:
        return None
    title_match = re.search(r"<h1\b[^>]*>(.*?)</h1>", html, re.I | re.S)
    title = _visible_text(title_match.group(1)).strip() if title_match else ""
    text = _visible_text(html)
    salary, salary_text = parse_gross_salary(text)
    if not title or salary is None or _CLOSED.search(text) or not _APPLY.search(text):
        return None
    location = re.search(r"(?:ubicaci[oó]n|localidad)\s*:\s*([^.;\n]+)", text, re.I)
    city = location.group(1).strip() if location else ""
    housing, food = classify_text(text)
    s_kind = "published_hourly" if ("hora" in salary_text.lower() or "/h" in salary_text.lower()) else "calculated_verified"
    return Job(
        source=NAME, url=url, title=title[:120], company="Más Humanos ETT",
        city=city, province="", sector=sector_of(title, text),
        salary_text=salary_text, hourly=salary,
        salary_kind=s_kind, gross_status="confirmed_gross",
        salary_basis="mashumanos_gross_parser",
        hiring_channel=classify_hiring_channel(NAME, "Más Humanos ETT", False),
        housing=housing, food=food,
        direct=False, posted_at=_posted(text), text=text[:1500],
    )


@register(NAME, enabled_by_default=False)
def run(con, *, detail_budget: int = 20, budget: int | None = None,
        opts: dict | None = None, **_) -> tuple[list[Job], dict]:
    opts = opts or {}
    detail_budget = max(0, budget if budget is not None else detail_budget)
    info = report.new_info()
    try:
        links = parse_listing(hc.get(LIST, source=NAME).text)
    except Exception:
        info["http_errors"] += 1
        report.add_warning(info, "listing_unavailable")
        return [], info
    info["listed"] = len(links)
    if not links:
        report.add_warning(info, "zero_cards")
        return [], info
    if opts.get("no_detail") or detail_budget == 0:
        report.add_warning(info, "detail_required_for_verification")
        return [], info

    jobs = []
    for url in links[:detail_budget]:
        try:
            html = hc.get(url, source=NAME).text
        except Exception:
            info["http_errors"] += 1
            continue
        info["detail_fetched"] += 1
        text = _visible_text(html)
        if _CAPTCHA_ERROR.search(text):
            report.add_warning(info, "application_form_captcha_invalid")
        job = parse_detail(url, html)
        if job is None:
            info["parse_errors"] += 1
            continue
        jobs.append(job)
    if len(links) > detail_budget:
        report.add_warning(info, "detail_budget_exceeded")
    return jobs, info
