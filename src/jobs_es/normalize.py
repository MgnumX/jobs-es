"""Normalización: salario a €/h, clasificadores housing/food, ETTs, coste por ciudad."""
import re

_TRACKING_PREFIXES = ("utm_", "fbclid", "gclid", "mc_cid", "mc_eid", "igshid", "ref", "fb_")

def canonical_url(url: str) -> str:
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
    url = (url or "").strip()
    parts = urlsplit(url)
    host = parts.netloc.lower()
    path = parts.path or "/"
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not k.lower().startswith(_TRACKING_PREFIXES)]
    query.sort()
    return urlunsplit(("https", host, path, urlencode(query), ""))

# --- Salario -------------------------------------------------------------

_NUM = r"(\d{1,3}(?:[.,]\d{3})+(?:[.,]\d{1,2})?|\d{1,3}(?:\.\d{3})*[.,]\d{1,2}|\d{1,6})"
_PAT_H = re.compile(_NUM + r"\s*(?:EUR|€)?\s*(?:(?:brut[oa]s?|net[oa]s?)\s*)?(?:por\s*hora|/hora|/\s*h\b)", re.I)
_PAT_M = re.compile(_NUM + r"\s*(?:EUR|€)\s*(?:brutos?\s*)?(?:(?:/|al\s*|por\s*|al)\s*)?(?:mes|mensual(?:es)?)", re.I)
_PAT_A = re.compile(_NUM + r"\s*(?:EUR|€)\s*(?:brut[oa]s?\s*)?(?:/|al\s*|por\s*|año|ano\b|anual)", re.I)
# par estilo Bizneo: "25,000 € - 30,000 € Bruto/año"
_PAT_PAIR = re.compile(
    _NUM + r"\s*(?:EUR|€)[^€\n]{0,20}?" + _NUM +
    r"\s*(?:EUR|€)?\s*(?:brut[oa]s?\s*/?\s*)?(hora|semana|mes|mensual|año|ano|anual)", re.I)
_RANGE = re.compile(_NUM + r"\s*(?:[-–a]|y)\s*" + _NUM + r"\s*(?:EUR|€)", re.I)

_UNIT_HOURS = {"hora": 1, "h": 1, "semana": 40, "mes": 175, "mensual": 175,
               "año": 12 * 175, "ano": 12 * 175, "anual": 12 * 175}

# Techo €/h real de hostelería/logística/comercio en ES (bruto). Un cargo con
# 25+ €/h es siempre un parse fallido (bono, mezcla anual/mensual, comisión).
MIN_HOURLY = 7.0
MAX_HOURLY = 25.0

_PART_TIME_RE = re.compile(r"\b(?:media\s+jornada|jornada\s+parcial)\b", re.I)
_PART_TIME_HOURS_RE = re.compile(
    r"\b(1[0-9]|2[0-9]|3[0-5])\s*(?:h|horas?)\b(?:\s*(?:semanales?|/\s*sem(?:ana)?))?",
    re.I,
)


def _monthly_divisor(ctx: str) -> float | None:
    """Return monthly hours divisor, adjusting for explicit part-time hours or skipping ambiguous part-time."""
    hm = _PART_TIME_HOURS_RE.search(ctx)
    if hm:
        return int(hm.group(1)) * (52.0 / 12.0)
    if _PART_TIME_RE.search(ctx):
        return None
    return 175.0

# Palabras que delatan que el número € NO es salario sino complemento/bonificación
_PRICE_KILL = re.compile(
    r"plus\b|bono\b|bonus\b|dieta\b|incentivo\b|complemento\b|prorrata\b"
    r"|gratificaci[oó]n|compensaci[oó]n|indemnizaci[oó]n|comisi[oó]n\b|variable\b",
    re.I)


def period_hourly(amount, period: str) -> float | None:
    """Convierte importe+periodo a €/h. Si el periodo no es reconocible, None
    (no adivinar: un 'year' tratado como hora explota el ranking)."""
    p = (period or "").lower()
    hours = 1 if "hour" in p else 175 if "month" in p or "wage" in p \
        else 2100 if "year" in p else 40 if "week" in p else None
    if not hours:
        return None
    try:
        v = float(amount) / hours
    except (TypeError, ValueError):
        return None
    return v if MIN_HOURLY <= v <= MAX_HOURLY else None


def _num(s: str, *, dot_decimal: bool = False) -> float:
    """España: punto=miles, coma=decimales. En €/h el punto suele ser decimal.
    Estilo inglés '25,000' = miles con coma."""
    s = s.strip()
    if re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?", s):
        return float(s.replace(",", ""))
    if "," in s:
        return float(s.replace(".", "").replace(",", "."))
    if dot_decimal or s.count(".") == 1 and len(s.split(".")[1]) <= 2:
        return float(s)
    return float(s.replace(".", ""))


def parse_salary(text: str) -> tuple[float | None, str]:
    """Devuelve (€/h o None, texto original del match). Mes=175h, año=12 meses."""
    pm = _PAT_PAIR.search(text[:4000])
    if pm:
        hours = _UNIT_HOURS.get(pm.group(3).lower(), 175)
        if hours == 175:
            ctx = text[max(0, pm.start() - 120): pm.end() + 120]
            hours = _monthly_divisor(ctx)
        lo, hi = _num(pm.group(1)), _num(pm.group(2))
        # mezcla de periodos ("22.700€ anual / 2.070€ mes", "2.092€ mes. 13,08 h"):
        # ratio >3 delata dos unidades distintas → cae a los patrones de una unidad
        if hours and lo > 0 and hi > 0 and max(lo, hi) / min(lo, hi) <= 3.0:
            v = (lo if lo == hi else (lo + hi) / 2) / hours
            if MIN_HOURLY <= v <= MAX_HOURLY:
                return v, pm.group(0).strip()
    for pat, hours in ((_PAT_H, 1), (_PAT_M, 175), (_PAT_A, 12 * 175)):
        m = pat.search(text)
        if m:
            eff_hours: float | None = hours
            if hours == 175:
                ctx = text[max(0, m.start() - 120): m.end() + 120]
                eff_hours = _monthly_divisor(ctx)
            if not eff_hours:
                continue
            v = _num(m.group(1), dot_decimal=(hours == 1)) / eff_hours
            if v < MIN_HOURLY or v > MAX_HOURLY:
                continue
            # un rango "X-Y €" con unidad de mes/año: usa mediana
            rm = _RANGE.search(text[max(0, m.start() - 12):m.end()])
            if rm:
                lo, hi = _num(rm.group(1), dot_decimal=(hours == 1)), _num(rm.group(2), dot_decimal=(hours == 1))
                if hi > lo:
                    v2 = ((lo + hi) / 2) / eff_hours
                    if MIN_HOURLY <= v2 <= MAX_HOURLY:
                        v = v2
            return v, m.group(0).strip()
    # Fallback: rango X€ a/hasta Y€ con unidad cerca (±120 chars) — Mercadona/Lidl
    m = re.search(_NUM + r"\s*€\s*(?:a|hasta|[-–])\s*" + _NUM + r"\s*€", text[:6000], re.I)
    if m:
        ctx = text[max(0, m.start() - 120): m.end() + 120].lower()
        hours = None
        if "mensual" in ctx or " al mes" in ctx or "/mes" in ctx:
            hours = _monthly_divisor(ctx)
        elif "anual" in ctx or "año" in ctx or "ano" in ctx:
            hours = 2100
        elif "hora" in ctx:
            hours = 1
        elif "semana" in ctx:
            hours = 40
        if hours:
            lo, hi = _num(m.group(1)), _num(m.group(2))
            v = ((lo + hi) / 2) / hours if hi != lo else lo / hours
            if MIN_HOURLY <= v <= MAX_HOURLY:
                return v, m.group(0).strip()
    # Fallback single: "Retribución mensual ... 1.734€" — unit antes del valor
    for m2 in re.finditer(_NUM + r"\s*€", text[:6000]):
        pre = text[max(0, m2.start() - 60): m2.start()]
        if _PRICE_KILL.search(pre):  # "Plus: 75 €" no es salario
            continue
        ctx = text[max(0, m2.start() - 140): m2.end() + 40].lower()
        hours = None
        if "mensual" in ctx or " al mes" in ctx or "/mes" in ctx:
            hours = _monthly_divisor(ctx)
        elif "anual" in ctx or "año" in ctx or "ano" in ctx:
            hours = 2100
        elif "hora" in ctx:
            hours = 1
        elif "semana" in ctx:
            hours = 40
        if hours:
            v = _num(m2.group(1)) / hours
            if MIN_HOURLY <= v <= MAX_HOURLY:
                return v, m2.group(0).strip()
    return None, ""


SALARY_KINDS = ("published_hourly", "calculated_verified", "estimated", "unknown")
GROSS_STATUSES = ("confirmed_gross", "unspecified", "net", "unknown")
HIRING_CHANNELS = ("direct", "ett", "intermediary", "unknown")

_GROSS_WORD_RE = re.compile(r"\bbrut(?:[oa]s?|s?)\b", re.I)
_NET_WORD_RE = re.compile(r"\bnet(?:[oa]s?|s?)\b", re.I)
_EXPLICIT_WEEKLY_HOURS_RE = re.compile(
    r"(\d{1,2}(?:[.,]\d+)?)\s*(?:h|horas?|hores?)\s*(?:[-–,]\s*(?:jornada\s*)?)?"
    r"(?:semanales?|setmanals?|/\s*(?:semana|setmana|sem))\b",
    re.I,
)
_EXPLICIT_PAYS_RE = re.compile(r"\b(\d{1,2})\s+pag(?:as|ues)\b", re.I)


def detect_gross_status(text: str) -> str:
    """Classify gross/net confirmation independently of hourly-rate evidence."""
    t = (text or "").strip()
    if not t:
        return "unknown"
    has_gross = bool(_GROSS_WORD_RE.search(t))
    has_net = bool(_NET_WORD_RE.search(t))
    if has_net and not has_gross:
        return "net"
    if has_gross:
        return "confirmed_gross"
    if re.search(r"\d", t):
        return "unspecified"
    return "unknown"


def parse_salary_strict(text: str) -> dict:
    """Strict 4-way salary parser. Never converts monthly/annual/weekly to verified hourly without explicit hours/pays."""
    t = text or ""
    # 1. Literal hourly pattern (_PAT_H)
    mh = _PAT_H.search(t)
    if mh:
        v = _num(mh.group(1), dot_decimal=True)
        if MIN_HOURLY <= v <= MAX_HOURLY:
            rm = _RANGE.search(t[max(0, mh.start() - 12):mh.end()])
            if rm:
                lo, hi = _num(rm.group(1), dot_decimal=True), _num(rm.group(2), dot_decimal=True)
                if hi > lo and MIN_HOURLY <= lo <= MAX_HOURLY:
                    v = lo
            ctx = t[max(0, mh.start() - 40):mh.end() + 40]
            gs = detect_gross_status(ctx)
            if gs == "net":
                return {
                    "hourly": None,
                    "salary_text": mh.group(0).strip(),
                    "salary_kind": "published_hourly",
                    "gross_status": "net",
                    "salary_basis": "published_hourly_net_excluded_from_gross",
                }
            return {
                "hourly": round(v, 2),
                "salary_text": mh.group(0).strip(),
                "salary_kind": "published_hourly",
                "gross_status": gs if gs != "unknown" else "unspecified",
                "salary_basis": "published_hourly_rate",
            }

    # 2. Check for non-hourly published salary (monthly/annual/weekly)
    _, fallback_txt = parse_salary(t)
    if not fallback_txt:
        # Also catch annual/monthly ranges even if below 7 €/h or without 175h assumptions
        m_any = _PAT_PAIR.search(t[:4000]) or _PAT_M.search(t) or _PAT_A.search(t)
        if m_any:
            fallback_txt = m_any.group(0).strip()
        else:
            m_rng = re.search(_NUM + r"\s*€\s*(?:a|hasta|[-–])\s*" + _NUM + r"\s*€", t[:6000], re.I)
            if m_rng:
                ctx = t[max(0, m_rng.start() - 120):m_rng.end() + 120].lower()
                if any(k in ctx for k in ("mensual", "al mes", "/mes", "anual", "año", "ano", "retribuci")) or _num(m_rng.group(1)) >= 800:
                    fallback_txt = m_rng.group(0).strip()

    if not fallback_txt:
        return {
            "hourly": None,
            "salary_text": "",
            "salary_kind": "unknown",
            "gross_status": "unknown",
            "salary_basis": "no_salary_published",
        }

    # Check if explicit weekly hours (+ pays for monthly) exist to compute calculated_verified
    hm = _EXPLICIT_WEEKLY_HOURS_RE.search(t[:6000])
    weekly_hours = _num(hm.group(1), dot_decimal=True) if hm else None
    pm_pays = _EXPLICIT_PAYS_RE.search(t[:6000])
    pays = int(pm_pays.group(1)) if pm_pays else None

    ctx_gs = detect_gross_status(fallback_txt)
    if ctx_gs == "unknown":
        idx = t.find(fallback_txt)
        if idx >= 0:
            ctx_gs = detect_gross_status(t[max(0, idx - 60):idx + len(fallback_txt) + 60])
    if ctx_gs == "unknown":
        ctx_gs = "unspecified"

    ma = _PAT_A.search(t)
    mm = _PAT_M.search(t)
    if ma and weekly_hours and 10 <= weekly_hours <= 45:
        amount = _num(ma.group(1))
        calc = amount / (weekly_hours * 52.0)
        if MIN_HOURLY <= calc <= MAX_HOURLY and ctx_gs != "net":
            return {
                "hourly": round(calc, 2),
                "salary_text": fallback_txt,
                "salary_kind": "calculated_verified",
                "gross_status": ctx_gs,
                "salary_basis": f"annual_lower_bound/{weekly_hours:g}h/52w",
            }
    if mm and weekly_hours and 10 <= weekly_hours <= 45 and pays and 10 <= pays <= 16:
        amount = _num(mm.group(1))
        calc = (amount * pays) / (weekly_hours * 52.0)
        if MIN_HOURLY <= calc <= MAX_HOURLY and ctx_gs != "net":
            return {
                "hourly": round(calc, 2),
                "salary_text": fallback_txt,
                "salary_kind": "calculated_verified",
                "gross_status": ctx_gs,
                "salary_basis": f"monthly_lower_bound*{pays}p/{weekly_hours:g}h/52w",
            }

    return {
        "hourly": None,
        "salary_text": fallback_txt,
        "salary_kind": "estimated",
        "gross_status": ctx_gs,
        "salary_basis": "published_non_hourly_missing_hours_or_pays",
    }


# --- Alojamiento / comida ------------------------------------------------

_KW_HOUSING = re.compile(
    r"(alojamiento|vivienda|habitaci[oó]n(?:\s+(?:doble|individual))?|housing|internos?\b|pensión completa)",
    re.I)
_INC = re.compile(
    r"(incluid\w*|gratuit\w*|gratis|ofrec\w*|disponibl\w*|facilitad\w*|corresponde\w*|a\s+cargo\s+de\s+la\s+empresa|provided|free)",
    re.I)
_KW_FOOD = re.compile(
    r"(comidas?\s+incluidas?|manutenci[oó]n|media\s+pensi[oó]n|pensión completa|board\s+included|almuerzo\s+incluido)",
    re.I)


def classify_text(text: str) -> tuple[bool, bool]:
    """(housing, food). Housing exige palabra de inclusión en ±130 chars."""
    t = text[:8000]
    food = bool(_KW_FOOD.search(t))
    housing = False
    for m in _KW_HOUSING.finditer(t):
        window = t[max(0, m.start() - 100):m.end() + 130]
        if _INC.search(window):
            housing = True
            break
    return housing, food


# --- Exclusión (sin título ni experiencia) y urgencia --------------------

# ponytail: exclusión por título; un hipotético "auxiliar técnico" se pierde (<1%)
_EXCLUDE = re.compile(
    r"pr[áa]cticas|internship|\bintern\b|trainee|becari|\bbeca\b"
    r"|t[eé]cnic|oficial de|\boficial\b|ingenier|\bsstt\b|frigorista|gestor"
    r"|\bmanager\b|\blead\b|senior|\bsr\.|supervisor|responsable|jefe|director"
    r"|gerente|coordinador|encargad"
    # comisionistas que inflan el ranking de €/h
    r"|inmobiliari|captador|aut[oó]nom|\bfreelance\b", re.I)

_URGENT = re.compile(
    r"incorporaci[oó]n\s+(?:inmediata|urgente)|contrataci[oó]n\s+inmediata"
    r"|\burgente\b|immediate\s+start|alta\s+inmediata", re.I)


def is_excluded(title: str) -> bool:
    return bool(_EXCLUDE.search(title))


# piden FP/titulación/experiencia en la DESCRIPCIÓN (no visible en el título)
# ponytail: factcheck Lidl/Mercadona 2026-08-31 pillaba técnico con "titulación requerida" y "CFGS"
_EXCLUDE_TXT = re.compile(
    r"\bfp\b(?:\s+(?:de\s+)?grado)?|formaci[oó]n\s+(?:profesional|universitaria)|ciclo formativo|cfgs|cfcm|m[oó]dulo\s+profesional"
    r"|grado\s+(?:medio|superior)\b|titulaci[oó]n\s+(?:requerida|universitaria|de\s+grado)|titulaci[oó]n\s+requerida"
    r"|grado\s+en\s+[a-záéíóú]+(?:\s+[a-záéíóú]+){0,2}|carrera\s+universitaria|licenciatura|diplomatura|m[aá]ster"
    r"|ingenier[íi]a|arquitectura|t[eé]cnico(?:\s+de\s+instalaciones|\s+frigorista)?|estudios\s+como\s+t[eé]cnico"
    r"|[ei]ngres?ar\s+a\s+la\s+universidad"
    r"|experiencia\s+m[ií]nima\s+de\s+\d+\s+a[ñn]o|\d+\s+a[ñn]os\s+de\s+experiencia|experiencia\s+previa\s+(?:en\s+puesto\s+similar\s+de\s+)?\d+\s+a[ñn]os", re.I)


def is_excluded_text(text: str) -> bool:
    """True si la descripción exige título (FP/grado/universidad) o años de
    experiencia. 'No es necesaria experiencia previa' NO matchea ✓"""
    return bool(_EXCLUDE_TXT.search(text[:4000]))


_FA_TYPE_EXCLUDE = re.compile(
    r"pr[áa]cticas|internship|\bintern\b|trainee|becari|\bbeca\b|inmobiliari|captador|aut[oó]nom|\bfreelance\b", re.I)
_FA_REQUIRED = re.compile(r"(?s)\[FA_REQUIRED\](.*?)(?:\[FA_VALUED\]|$)")
_FA_UNIVERSITY = re.compile(
    r"\b(?:llicenciatura|diplomatura|m[aá]ster|master|t[ií]tol\s+de\s+grau|t[ií]tulo\s+de\s+grado|"
    r"titulaci[oó]n\s+universitaria|t[ií]tol\s+universitari|t[ií]tulo\s+universitario|"
    r"grado\s+universitario|grau\s+(?:universitari|en)\b|ingenier[ií]a|enginyeria|arquitectura)\b", re.I)
_FA_EQUIVALENT = re.compile(r"\b(?:equivalen\w*|equivalent\w*|or equivalent|o equivalente)\b", re.I)
_FA_VOCATIONAL = re.compile(
    r"\b(?:cfgm|cfgs|cfcm|fp|formaci[oó]n\s+profesional|ciclo\s+formativo|cicle\s+formatiu)\b", re.I)
_FA_EXPERIENCE = re.compile(r"experi[eè]ncia|experiencia|experience", re.I)
_FA_DURATION = re.compile(
    r"(?P<first>\d+(?:[.,]\d+)?)\s*(?:(?:a|to|[-–/])\s*(?P<last>\d+(?:[.,]\d+)?)\s*)?"
    r"(?P<unit>anys?|a[ñn]os?|years?|mes(?:os|es)?|months?)\b", re.I)
_FA_OPTIONAL = re.compile(
    r"\b(?:valorable?s?|se valor[aá]ra(?:n)?|deseable?s?|preferible?s?|preferiblement|opcional|"
    r"no imprescindible|no es imprescindible)\b", re.I)


def feinaactiva_exclusion_reasons(title: str, text: str) -> list[str]:
    """Apply Feina Activa exclusions to mandatory requirements, never title keywords alone."""
    reasons = []
    if _FA_TYPE_EXCLUDE.search(title or ""):
        reasons.append("tipo_de_empleo_restringido")
    match = _FA_REQUIRED.search(text or "")
    if not match:
        return reasons
    required = [line.strip() for line in match.group(1).splitlines()
                if line.strip() and not _FA_OPTIONAL.search(line)]
    if any(_FA_VOCATIONAL.search(line) for line in required):
        reasons.append("titulacion_profesional_obligatoria")
    if any(_FA_UNIVERSITY.search(line) and not _FA_EQUIVALENT.search(line) for line in required):
        reasons.append("titulacion_universitaria_obligatoria")
    for line in required:
        if not _FA_EXPERIENCE.search(line):
            continue
        for duration in _FA_DURATION.finditer(line):
            amount = float((duration.group("last") or duration.group("first")).replace(",", "."))
            unit = duration.group("unit").lower()
            months = amount if unit.startswith(("mes", "month")) else amount * 12
            if months > 24:
                reasons.append("experiencia_exigida_supera_2_anos")
                break
        if "experiencia_exigida_supera_2_anos" in reasons:
            break
    return list(dict.fromkeys(reasons))


def is_urgent(title: str, text: str = "") -> bool:
    return bool(_URGENT.search(f"{title} {text[:2500]}"))


# --- Sector y ETTs -------------------------------------------------------

_SECTORS = [
    ("logistica", r"(almac[eé]n|mozo|carretiller|log[ií]stic|repartid|conductor|paletiz|picking|packing|mercanc[ií]a|ch[oó]fer)"),
    ("artes_graficas", r"(artes?\s+gr[aá]ficas?|impresi[oó]n|rotulaci[oó]n|flexograf[ií]a|flexo|serigraf[ií]a|offset|preimpresi[oó]n|postimpresi[oó]n|vinilo|encuadernaci[oó]n)"),
    ("industria", r"(producci[oó]n|f[aá]brica|industrial|manufactura|ensamblaje)"),
    ("hosteleria", r"(camarer|cocin|cocina|gobernanta|gobernante|pisos|maitre|maître|bartender|barra|recepcionista|mucama|steward|f&b|desayunos?|hotel|resort|restaurante|pastel|bufet|fregador|banquet|recepci[óo]n|reservas|marmit|commis|barista|lavavajill|office\b|jefe/a de sector|sala\b)"),
    ("comercio", r"(dependient|reponedor|cajer|tienda|supermercado)"),
    ("temporada", r"(temporada|verano|invierno|camping|socorrista|animaci[oó]n|esqu[ií])"),
]

_ETTS = ("adecco", "randstad", "eurofirms", "manpower", "synergie",
         "grupo iman", "imán temporing", "alta gestión", "alta gestion",
         "nortempo", "temporing", "start people")


def sector_of(title: str, text: str = "") -> str:
    blob = f"{title} {text[:600]}".lower()
    for name, pat in _SECTORS:
        if re.search(pat, blob):
            return name
    return "otros"


def is_ett(company: str) -> bool:
    c = company.lower()
    return any(k in c for k in _ETTS)


def classify_hiring_channel(source: str, company: str = "", direct: bool | None = None) -> str:
    """Classify 4-way hiring channel: direct | ett | intermediary | unknown."""
    src = (source or "").lower().strip()
    comp = (company or "").strip()
    if src in {"mercadona", "lidl", "amazon", "dia", "correos"}:
        return "direct"
    if src in {"jobandtalent", "randstad", "mashumanos"} or (comp and is_ett(comp)):
        return "ett"
    if src == "jobeka":
        return "intermediary"
    if src == "feinaactiva":
        return "direct" if comp else "unknown"
    if direct is True:
        return "direct"
    return "unknown"


# --- Clústeres de títulos (para medianas) + convenio fallback ---------------

# ponytail: ~25 roles normalizados; añadir otro solo si una oferta limpia cae en None
_CLUSTERS = [
    ("pisos",      r"gobernant|camarer.*pisos|pisos|limpiador"),
    ("camarero",   r"camarer|barman|bartender|barista|hostess"),
    ("ayudante_cocina", r"ayudante de cocina|marmit|commis"),
    ("cocinero",   r"cociner.*l[ií]nea|cociner(?!.*ayudante)|ayudante de.*partida"),
    ("lavaplatos", r"fregador|office\b|steward|lavavajill|plonge"),
    ("mozo_almacen", r"mozo.*almac[eé]n|auxiliar.*almac[eé]n|reponedor"),
    ("carretillero", r"carretiller"),
    ("recepcionista", r"recepcionista|ayudante de recepci[oó]n"),
    ("botones",    r"botones|maletero|valet|bellboy"),
    ("dependiente",r"dependient|cajero|tienda|supermercado"),
    ("repartidor", r"repartidor|conductor|ch[oó]fer\b|chofer"),
    ("mantenimiento", r"auxiliar de mantenimiento|oficial de mantenimiento"),
]

# ponytail: tablas enero 2026, revisar cada año con convenios provinciales publicados
# (€/h bruto, tier cara ≥450, media 320-449, barata <320 de CITY_RENT)
CONVENIO_EST = {
    ("pisos", "cara"):      10.6, ("pisos", "media"): 9.8, ("pisos", "barata"): 9.2,
    ("camarero", "cara"):   11.0, ("camarero", "media"): 10.0, ("camarero", "barata"): 9.5,
    ("ayudante_cocina", "cara"): 10.2, ("ayudante_cocina", "media"): 9.6, ("ayudante_cocina", "barata"): 9.2,
    ("cocinero", "cara"):   11.5, ("cocinero", "media"): 10.6, ("cocinero", "barata"): 10.0,
    ("lavaplatos", "cara"): 10.0, ("lavaplatos", "media"): 9.5, ("lavaplatos", "barata"): 9.1,
    ("mozo_almacen", "cara"): 11.8, ("mozo_almacen", "media"): 10.8, ("mozo_almacen", "barata"): 10.3,
    ("carretillero", "cara"):12.2, ("carretillero", "media"):11.2, ("carretillero", "barata"):10.7,
    ("recepcionista","cara"):11.2, ("recepcionista","media"):10.4, ("recepcionista","barata"):9.8,
    ("dependiente","cara"): 10.2, ("dependiente","media"):9.6,  ("dependiente","barata"):9.2,
    ("repartidor","cara"):  11.4, ("repartidor","media"):10.6,  ("repartidor","barata"):10.0,
    # fallback sector+nivel cuando el título no clusteriza
    ("hosteleria","cara"): 10.4, ("hosteleria","media"):9.8, ("hosteleria","barata"):9.3,
    ("logistica","cara"): 11.6, ("logistica","media"):10.7, ("logistica","barata"):10.2,
    ("comercio","cara"): 10.2,  ("comercio","media"):9.6,   ("comercio","barata"):9.2,
    ("temporada","cara"):10.4,  ("temporada","media"):9.8,  ("temporada","barata"):9.3,
    ("otros","cara"):10.0,      ("otros","media"):9.5,      ("otros","barata"):9.0,
}


def tier_of(city: str) -> str:
    r = rent_of(city)
    return "cara" if r >= 450 else "media" if r >= 320 else "barata"


def title_cluster(title: str) -> str | None:
    """Rol canónico normalizado (sin acentos/minúsculas) para medianas."""
    blob = "".join(
        c for c in title.lower().replace("á","a").replace("é","e")
        .replace("í","i").replace("ó","o").replace("ú","u") if c
    )
    for name, pat in _CLUSTERS:
        if re.search(pat, blob):
            return name
    return None


# --- Supuestos orientativos de habitación (€/mes) -------------------------
# Sin fuente externa observada: supuestos orientativos internos (enero 2026).

RENT_METADATA = {
    "basis": "orientative_assumption",
    "updated_at": "2026-01",
    "external_source_url": None,
    "note": "Supuestos orientativos internos de habitación compartida (enero 2026); no son precios observados de un portal ni estadística oficial.",
}

MUNICIPAL_RENT = {
    "madrid": 550, "barcelona": 500, "valencia": 420, "sevilla": 330,
    "zaragoza": 320, "malaga": 430, "murcia": 280, "bilbao": 460,
    "palma": 520, "palma de mallorca": 520, "las palmas de gran canaria": 400,
    "santa cruz de tenerife": 380, "san sebastian": 500, "donostia": 500,
    "vitoria": 380, "vitoria-gasteiz": 380, "a coruna": 300, "la coruna": 300,
    "santiago de compostela": 300, "vigo": 320, "alicante": 350, "alacant": 350,
    "valladolid": 280, "cordoba": 290, "granada": 310, "girona": 400,
    "tarragona": 330, "lleida": 300, "castellon de la plana": 280, "castellon": 280,
    "almeria": 290, "cadiz": 300, "huelva": 270, "santander": 340,
    "oviedo": 290, "gijon": 300, "pamplona": 350, "logrono": 300,
    "huesca": 280, "badajoz": 250, "caceres": 250, "salamanca": 300,
    "burgos": 300, "leon": 280, "toledo": 310, "guadalajara": 320,
    "ibiza": 700, "eivissa": 700, "mahon": 450, "mao": 450,
    "badalona": 460, "elche": 300, "cartagena": 270,
    "jerez de la frontera": 280, "jerez": 280, "marbella": 480, "reus": 310,
}

METRO_RENT = {
    "getafe": 480, "coslada": 480, "san fernando de henares": 480,
    "san sebastian de los reyes": 480, "alcala de henares": 450,
    "alcobendas": 490, "las rozas de madrid": 500, "las rozas": 500,
    "mostoles": 460, "leganes": 470, "fuenlabrada": 450,
    "valdemoro": 430, "pinto": 430, "arganda del rey": 420,
    "el prat de llobregat": 480, "montcada i reixac": 460, "rubi": 450,
    "sabadell": 450, "terrassa": 450, "martorell": 420,
    "cornella de llobregat": 470, "viladecans": 460, "granollers": 430,
    "mataro": 430, "mollet del valles": 430, "barakaldo": 420,
    "basauri": 410, "algorta": 450, "picassent": 360,
    "paterna": 380, "almussafes": 350, "riba-roja de turia": 360,
}

PROVINCE_RENT = {
    "madrid": 550, "barcelona": 500, "valencia": 420, "sevilla": 330,
    "zaragoza": 320, "malaga": 430, "murcia": 280, "vizcaya": 460,
    "bizkaia": 460, "gipuzkoa": 500, "guipuzcoa": 500, "alava": 380,
    "araba": 380, "islas baleares": 520, "illes balears": 520,
    "baleares": 520, "las palmas": 400, "santa cruz de tenerife": 380,
    "tenerife": 380, "a coruna": 300, "la coruna": 300, "pontevedra": 310,
    "lugo": 260, "ourense": 260, "alicante": 350, "alacant": 350,
    "castellon": 280, "girona": 400, "gerona": 400, "tarragona": 330,
    "lleida": 300, "lerida": 300, "cordoba": 290, "granada": 310,
    "cadiz": 300, "almeria": 290, "huelva": 270, "jaen": 250,
    "valladolid": 280, "burgos": 300, "leon": 280, "salamanca": 300,
    "palencia": 260, "segovia": 290, "avila": 260, "soria": 260,
    "zamora": 250, "toledo": 310, "guadalajara": 320, "albacete": 270,
    "ciudad real": 260, "cuenca": 260, "badajoz": 250, "caceres": 250,
    "navarra": 350, "la rioja": 300, "cantabria": 340, "asturias": 290,
    "huesca": 280, "teruel": 260, "menorca": 450, "ibiza": 700,
}

CITY_RENT = {**PROVINCE_RENT, **METRO_RENT, **MUNICIPAL_RENT}
DEFAULT_RENT = 350


def _norm_geo_tokens(raw: str) -> list[str]:
    """Normalize a city or province string into clean exact-match candidate tokens."""
    s = _fold_ascii(raw or "")
    if not s:
        return []
    s = re.sub(r"^\d{5}\s+", "", s).strip()
    s = re.sub(r"^(?:province of|provincia de)\s+", "", s).strip()
    # Split bilingual / parenthetical variants like "Alacant/Alicante" or "Alicante (Alacant)"
    parts = re.split(r"[/()]+", s)
    tokens: list[str] = []
    for p in [s, *parts]:
        tok = re.sub(r"\s+", " ", p).strip(" ,.-")
        if tok and tok not in tokens:
            tokens.append(tok)
    return tokens


def rent_info(city: str, province: str = "") -> dict:
    """Resolve orientative rent by exact normalized (municipality, province) without ambiguous substring collisions."""
    city_toks = _norm_geo_tokens(city)
    prov_toks = _norm_geo_tokens(province)

    # Disambiguate known homonym/community traps before lookup
    if "castello" in city_toks and any("valencia" in pt for pt in prov_toks):
        return {"rent": PROVINCE_RENT["valencia"], "scope": "province", "matched_key": "valencia", "is_municipal_eligible": False}
    if "onda" in city_toks:
        return {"rent": PROVINCE_RENT["castellon"], "scope": "province", "matched_key": "castellon", "is_municipal_eligible": False}

    for tok in city_toks:
        if tok in MUNICIPAL_RENT:
            return {"rent": MUNICIPAL_RENT[tok], "scope": "municipality", "matched_key": tok, "is_municipal_eligible": True}
    for tok in city_toks:
        if tok in METRO_RENT:
            return {"rent": METRO_RENT[tok], "scope": "metro", "matched_key": tok, "is_municipal_eligible": True}
    for tok in prov_toks or city_toks:
        if tok in PROVINCE_RENT:
            return {"rent": PROVINCE_RENT[tok], "scope": "province", "matched_key": tok, "is_municipal_eligible": False}
    if prov_toks:
        for tok in city_toks:
            if tok in PROVINCE_RENT:
                return {"rent": PROVINCE_RENT[tok], "scope": "province", "matched_key": tok, "is_municipal_eligible": False}

    return {"rent": DEFAULT_RENT, "scope": "generic_fallback", "matched_key": "", "is_municipal_eligible": False}


def rent_of(city: str, province: str = "") -> int:
    return rent_info(city, province)["rent"]


_SPANISH_CITY_ALIASES: dict[str, str] = {
    "madrid": "Madrid", "barcelona": "Barcelona", "valencia": "Valencia",
    "sevilla": "Sevilla", "zaragoza": "Zaragoza", "malaga": "Málaga",
    "murcia": "Murcia", "palma": "Palma", "mallorca": "Palma",
    "las palmas": "Las Palmas", "gran canaria": "Las Palmas",
    "tenerife": "Tenerife", "santa cruz de tenerife": "Santa Cruz de Tenerife",
    "lanzarote": "Lanzarote", "fuerteventura": "Fuerteventura",
    "bilbao": "Bilbao", "a coruna": "A Coruña", "la coruna": "A Coruña", "coruna": "A Coruña",
    "valladolid": "Valladolid", "alicante": "Alicante", "guadalajara": "Guadalajara",
    "toledo": "Toledo", "girona": "Girona", "gerona": "Girona",
    "cadiz": "Cádiz", "santander": "Santander", "oviedo": "Oviedo",
    "pamplona": "Pamplona", "navarra": "Pamplona", "asturias": "Oviedo",
    "logrono": "Logroño", "huesca": "Huesca", "lleida": "Lleida", "lerida": "Lleida",
    "tarragona": "Tarragona", "castellon": "Castellón", "almeria": "Almería",
    "huelva": "Huelva", "badajoz": "Badajoz", "caceres": "Cáceres",
    "salamanca": "Salamanca", "burgos": "Burgos", "leon": "León",
    "vitoria-gasteiz": "Vitoria", "vitoria": "Vitoria", "gasteiz": "Vitoria",
    "san sebastian": "San Sebastián", "donostia": "San Sebastián", "gipuzkoa": "San Sebastián",
    "ibiza": "Ibiza", "eivissa": "Ibiza", "menorca": "Menorca", "mahon": "Mahón",
    "montblanc": "Montblanc", "getafe": "Getafe", "alcala de henares": "Alcalá de Henares",
    "illescas": "Illescas", "coslada": "Coslada", "torrejon": "Torrejón de Ardoz",
    "sabadell": "Sabadell", "terrassa": "Terrassa", "martorell": "Martorell",
    "granollers": "Granollers", "reus": "Reus", "vigo": "Vigo", "gijon": "Gijón",
    "granada": "Granada", "cordoba": "Córdoba", "jaen": "Jaén", "albacete": "Albacete",
    "ciudad real": "Ciudad Real", "cuenca": "Cuenca", "pontevedra": "Pontevedra",
    "lugo": "Lugo", "ourense": "Ourense", "palencia": "Palencia", "segovia": "Segovia",
    "avila": "Ávila", "soria": "Soria", "zamora": "Zamora", "elche": "Elche",
    "cartagena": "Cartagena", "jerez": "Jerez", "marbella": "Marbella",
    "sagunto": "Sagunto", "paterna": "Paterna", "barakaldo": "Barakaldo",
    "irun": "Irún", "vic": "Vic", "manresa": "Manresa", "mataro": "Mataró",
    "rubi": "Rubí", "igualada": "Igualada", "cornella": "Cornellà",
    "viladecans": "Viladecans", "mollet": "Mollet", "alcobendas": "Alcobendas",
    "mostoles": "Móstoles", "leganes": "Leganés", "fuenlabrada": "Fuenlabrada",
    "azuqueca": "Azuqueca", "cabanillas": "Cabanillas", "valdemoro": "Valdemoro",
    "pinto": "Pinto", "arganda": "Arganda", "aranjuez": "Aranjuez", "almussafes": "Almussafes",
}

_CITY_TITLE_PATTERNS = [
    (
        re.compile(rf"(?<!\w){re.escape(alias)}(?!\w)", re.I),
        canonical,
    )
    for alias, canonical in sorted(_SPANISH_CITY_ALIASES.items(), key=lambda kv: -len(kv[0]))
]


def _fold_ascii(text: str) -> str:
    import unicodedata
    norm = unicodedata.normalize("NFD", text.lower())
    return "".join(ch for ch in norm if unicodedata.category(ch) != "Mn")


def extract_city_from_title(title: str) -> str:
    """Extract a canonical Spanish city/province from a job title, or '' if none found."""
    folded = _fold_ascii(title or "")
    if not folded:
        return ""
    for pat, canonical in _CITY_TITLE_PATTERNS:
        if pat.search(folded):
            return canonical
    return ""


def quality(hourly: float, city: str, province: str = "") -> float:
    """Ratio €/h trabajado ÷ €/h de habitación. >3 = buena calidad-precio."""
    rent_hourly = rent_of(city, province) / 175
    return round(hourly / rent_hourly, 2)


def build_salary_buckets(rows: list[dict]):
    from collections import defaultdict
    from statistics import median
    buckets: dict[tuple[str, str], list[float]] = defaultdict(list)
    for r in rows:
        hourly = r.get("hourly")
        if not hourly:
            continue
        cluster = r.get("title_cluster") or title_cluster(r.get("title") or "") or r.get("sector") or ""
        city = r.get("city") or ""
        tier = tier_of(city)
        buckets[(cluster, tier)].append(float(hourly))
    return {k: median(v) for k, v in buckets.items() if len(v) >= 3}


def estimate_hourly(r: dict, buckets: dict):
    cluster = r.get("title_cluster") or title_cluster(r.get("title") or "") or r.get("sector") or ""
    city = r.get("city") or ""
    tier = tier_of(city)
    key = (cluster, tier)
    if key in buckets:
        return buckets[key], "median", 0.75
    sector = r.get("sector")
    convenio = CONVENIO_EST.get((sector, tier))
    if convenio:
        return convenio, "convenio", 0.55
    return None, None, 0.0


def eff_score(r: dict, buckets: dict):
    hourly = r.get("hourly")
    if hourly:
        eff = float(hourly)
        est_src, est_conf, hourly_est = "explicit", 1.0, None
    else:
        eff, est_src, est_conf = estimate_hourly(r, buckets)
        hourly_est = eff
        if not eff:
            return {"hourly_est": None, "eff_hourly": None, "est_src": None, "est_conf": 0.0, "score": None, "hours_to_rent": None}
    city = (r.get("city") or "").strip() or extract_city_from_title(r.get("title") or "")
    rent = rent_of(city, r.get("province") or "")
    score = None
    hours_to_rent = None
    if eff and rent:
        base = eff / (rent / 175)
        # confidence weighting
        conf = est_conf if not hourly else 1.0
        # ponytail: housing/food/direct bonuses are applied in html, not here for DB score simplicity
        score = round(base * conf, 2)
        hours_to_rent = round(rent / eff, 1)
    return {"hourly_est": hourly_est, "eff_hourly": eff, "est_src": est_src, "est_conf": est_conf, "score": score, "hours_to_rent": hours_to_rent}
