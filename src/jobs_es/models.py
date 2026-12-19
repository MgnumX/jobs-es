import hashlib
from dataclasses import dataclass, asdict


def _canonical_or_raw(url: str) -> str:
    """canonical_url con el mismo fallback que tenía el property id: si falla, url cruda."""
    try:
        from .normalize import canonical_url
        return canonical_url(url)
    except Exception:
        return url


def _hash_id(source: str, canonical_or_raw_url: str) -> str:
    return hashlib.sha1(f"{source}|{canonical_or_raw_url}".encode()).hexdigest()[:16]


@dataclass
class Job:
    source: str          # turijobs | jobandtalent | amazon | adecco
    url: str
    title: str
    company: str = ""
    city: str = ""
    province: str = ""
    sector: str = ""     # hosteleria | logistica | industria | artes_graficas | comercio | temporada | otros
    salary_text: str = ""
    hourly: float | None = None   # €/h normalizado (None si desconocido)
    salary_kind: str = ""         # published_hourly | calculated_verified | estimated | unknown
    gross_status: str = ""        # confirmed_gross | unspecified | net | unknown
    salary_basis: str = ""        # trazabilidad del cálculo o motivo de exclusión
    hiring_channel: str = ""      # direct | ett | intermediary | unknown
    housing: bool = False         # alojamiento incluido
    food: bool = False            # comida incluida
    direct: bool = False          # True = aplica directo al empleador (sin ETT)
    urgent: bool = False          # incorporación inmediata / urgente
    posted_at: str = ""           # ISO o texto original
    text: str = ""                # snippet descripción para clasificar/auditar

    @property
    def id(self) -> str:
        return _hash_id(self.source, _canonical_or_raw(self.url))

    def row(self) -> dict:
        d = asdict(self)
        # canonical_url se computa UNA vez por fila (antes: dos — una directa y
        # otra vía self.id); el id se hashea sobre la misma url canónica.
        cu = _canonical_or_raw(self.url)
        d["canonical_url"] = cu
        d["url"] = cu
        d["id"] = _hash_id(self.source, cu)
        d.pop("text", None)  # no persistir el snippet completo
        return d

    def to_json(self) -> dict:
        return {
            "title": self.title.strip(),
            "url": self.url,
            "company": self.company,
            "city": self.city,
            "province": self.province,
            "sector": self.sector or "otros",
            "salary": self.salary_text or "",
            "hourly": round(self.hourly, 2) if self.hourly else None,
            "housing": int(self.housing),
            "food": int(self.food),
            "direct": int(self.direct),
            "source": self.source,
            "posted": self.posted_at[:10] if self.posted_at else "",
        }
