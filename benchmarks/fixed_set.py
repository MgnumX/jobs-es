"""Conjunto fijo determinista para benchmarks y tests de importación.

Mismo seed => mismas ofertas, siempre. Cubre los casos que importan:
- fuentes rotadas (incluye feinaactiva/amazon, que tienen regla de reemplazo de evidencia)
- URLs con tracking y barra final (canonical_url las converge)
- ~5% de URLs duplicadas dentro del mismo conjunto (ruta "existing" de upsert)
- salarios: algunos None, algunos published_hourly, salary_text variety
"""
from __future__ import annotations

import random
from dataclasses import replace

from jobs_es.models import Job

_SOURCES = ["turijobs", "jobandtalent", "amazon", "feinaactiva",
            "randstad", "dia", "lidl", "mercadona"]
_TITLES = ["Repartidor/a a domicilio", "Mozo/a de almacén", "Camarero/a",
           "Preparador/a de pedidos", "Reponedor/a super", "Chofer/a entrega",
           "Auxiliar administrativo/a", "Limpiador/a industrial", "Cocinero/a",
           "Vendedor/a tienda"]
_CITIES = ["Madrid", "Barcelona", "Valencia", "Sevilla", "Zaragoza",
           "Málaga", "Bilbao", "Alicante"]
_PROVINCES = ["Madrid", "Barcelona", "Valencia", "Sevilla", "Zaragoza",
              "Málaga", "Vizcaya", "Alicante"]
_SECTORS = ["logistica", "hosteleria", "comercio", "industria", "otros"]
_SALARY_TEXTS = ["1.500€ brutos/mes", "12,90€/h brutos", "10,40€ por hora",
                 "1.200€ brutos/mes", "", "Salario según convenio",
                 "13.500€ brutos/año", "11,05 €/h"]
_HOURLY = [9.55, 12.9, 10.4, None, 8.75, None, 11.05, 13.2]
_TRACKING = ["utm_source=newsletter&utm_medium=email", "fbclid=abc123",
             "gclid=xyz789", ""]
_COMPANIES = ["Global Logistics SL", "Sur Employment", "Nostra Hospitality",
              "MegaRetail", "Iberia Warehouses", "Fast Delivery Coop"]


def _make_job(i: int, src: str, url: str, rnd: random.Random) -> Job:
    ti = rnd.randrange(len(_TITLES))
    ci = rnd.randrange(len(_CITIES))
    st = _SALARY_TEXTS[rnd.randrange(len(_SALARY_TEXTS))]
    hourly = _HOURLY[i % len(_HOURLY)]
    return Job(
        source=src,
        url=url,
        title=_TITLES[ti],
        company=_COMPANIES[rnd.randrange(len(_COMPANIES))],
        city=_CITIES[ci],
        province=_PROVINCES[ci],
        sector=_SECTORS[rnd.randrange(len(_SECTORS))],
        salary_text=st,
        hourly=hourly,
        salary_kind="published_hourly" if hourly is not None else "",
        gross_status="confirmed_gross" if hourly is not None else "unspecified",
        salary_basis="fixture" if src in ("feinaactiva", "amazon") else "",
        hiring_channel="direct" if i % 3 == 0 else "ett",
        housing=bool(i % 7 == 0),
        food=bool(i % 5 == 0),
        direct=bool(i % 3 == 0),
        urgent=bool(i % 11 == 0),
        posted_at=f"2026-12-{(i % 28) + 1:02d}",
        text="Experiencia previa en el puesto. Jornada completa." if i % 2 else "",
    )


def build_jobs(n: int = 5000, seed: int = 42) -> list[Job]:
    """n ofertas deterministas. seed fijo => dataset reproducible.

    Duplicados: (a) ~5% reusan un par (fuente, url) ya visto -> mismo id,
    ruta "existing"; (b) cada 97 offers se añade una copia con tracking
    distinto -> canonical_url converge al mismo id. Nunca se reusa una url
    entre fuentes distintas (jobs.url es UNIQUE global en el esquema).
    """
    rnd = random.Random(seed)
    jobs: list[Job] = []
    by_i: dict[int, Job] = {}
    seen_pairs: list[tuple[str, str]] = []
    for i in range(n):
        if seen_pairs and rnd.random() < 0.05:
            src, url = rnd.choice(seen_pairs)  # duplicado exacto intra-conjunto
        else:
            src = _SOURCES[i % len(_SOURCES)]
            track = _TRACKING[rnd.randrange(len(_TRACKING))]
            url = f"https://jobs.example-{src}.es/oferta/oferta-{i:06d}/"
            if track:
                url += f"?{track}"
            seen_pairs.append((src, url))
        job = _make_job(i, src, url, rnd)
        by_i[i] = job
        jobs.append(job)
    # convergencia por canonical_url: MISMA oferta (mismos campos), tracking distinto
    for i in sorted(by_i):
        if i % 97:
            continue
        base = by_i[i].url.split("?")[0]
        jobs.append(replace(by_i[i], url=base + "?utm_campaign=dup&fbclid=zzz"))
    return jobs