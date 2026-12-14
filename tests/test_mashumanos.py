import pytest

import jobs_es.sources
from jobs_es import DEFAULT_SOURCES, SOURCES
from jobs_es.sources import mashumanos
from jobs_es.normalize import sector_of
from jobs_es.sources.mashumanos import parse_detail, parse_gross_salary, parse_listing


DETAIL = """
<html><head><title>Operarios/as de producción | Más Humanos</title></head>
<body><h1>Operarios/as de producción</h1>
<p>29 de octubre de 2026</p>
<p>Ubicación: La Almunia de Doña Godina.</p>
<p>Salario: 15,31 € brutos/hora.</p>
<p>Vehículo propio imprescindible. Experiencia valorable.</p>
<h3>Envíe su solicitud</h3><form><button>Enviar</button></form>
</body></html>
"""


def test_mashumanos_is_available_only_when_explicitly_selected():
    assert "mashumanos" in SOURCES
    assert "mashumanos" not in DEFAULT_SOURCES


def test_parse_listing_keeps_only_direct_job_detail_links():
    html = '''<a href="/ofertas-empleo/operario-a/">Ver oferta</a>
    <a href="/ofertas-empleo/">Todas</a>
    <a href="https://example.org/ofertas-empleo/falsa/">Fuera</a>
    <a href="/ofertas-empleo/operario-a/?utm_source=test">Duplicada</a>'''

    assert parse_listing(html) == ["https://mashumanos.es/ofertas-empleo/operario-a"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Salario: 15,31 € brutos/hora", 15.31),
        ("Salario: 15–16 € brutos/hora", 15.0),
        ("Salario: 2.600 € brutos/mes. Jornada: 40 horas semanales", 15.0),
        ("Salario: 2.600 € brutos/mes, 14 pagas. Jornada: 40 horas semanales", 17.5),
        ("Salario: 31.200 € brutos/año. Jornada: 40 horas semanales", 15.0),
        ("Salario bruto anual: 31.200 €. Jornada: 40 horas semanales", 15.0),
        ("Salario: 31.200 € brutos/año. Jornada: 37,5 horas semanales", 16.0),
    ],
)
def test_parse_gross_salary_uses_conservative_2080_hour_equivalence(text, expected):
    hourly, _ = parse_gross_salary(text)

    assert hourly == pytest.approx(expected)


@pytest.mark.parametrize(
    "text",
    ["Salario: 15,31 € netos/hora", "Salario: 15,31 €/hora", "Plus: 200 € brutos"],
)
def test_parse_gross_salary_rejects_net_ambiguous_or_non_hourly_amounts(text):
    assert parse_gross_salary(text) == (None, "")


def test_monthly_and_annual_equivalences_require_published_weekly_hours():
    assert parse_gross_salary("Salario: 2.600 € brutos/mes") == (None, "")
    assert parse_gross_salary("Salario: 31.200 € brutos/año") == (None, "")


def test_parse_detail_requires_live_listing_cues_and_keeps_direct_salary_evidence():
    job = parse_detail(
        "https://mashumanos.es/ofertas-empleo/operarios-as-de-produccion-dias-sueltos/",
        DETAIL,
    )

    assert job is not None
    assert job.title == "Operarios/as de producción"
    assert job.city == "La Almunia de Doña Godina"
    assert job.posted_at == "2026-10-29"
    assert job.hourly == pytest.approx(15.31)
    assert "brutos/hora" in job.salary_text
    assert not job.direct


def test_parse_detail_rejects_closed_or_non_applicable_vacancies():
    closed = DETAIL.replace("Envíe su solicitud", "Vacante cubierta")
    assert parse_detail("https://mashumanos.es/ofertas-empleo/job/", closed) is None


def test_industrial_and_graphic_work_get_their_own_sectors():
    assert sector_of("Operario/a de producción") == "industria"
    assert sector_of("Operario/a de impresión offset") == "artes_graficas"


def test_run_uses_current_listing_and_reports_broken_application_captcha(monkeypatch):
    listing = '<a href="/ofertas-empleo/operario-a/">Ver oferta</a>'
    detail = DETAIL.replace("</body>", "<p>Google reCaptcha: Clave de sitio no válida.</p></body>")
    requested = []

    def fake_get(url, *, source):
        requested.append(url)
        return type("Response", (), {"text": listing if url == mashumanos.LIST else detail})()

    monkeypatch.setattr(mashumanos.hc, "get", fake_get)

    jobs, info = mashumanos.run(None, budget=10)

    assert len(jobs) == 1
    assert requested == [mashumanos.LIST, "https://mashumanos.es/ofertas-empleo/operario-a"]
    assert info["detail_fetched"] == 1
    assert "application_form_captcha_invalid" in info["warnings"]
