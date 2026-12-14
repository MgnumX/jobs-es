import datetime as dt

import pytest

import jobs_es.sources
from jobs_es import DEFAULT_SOURCES, SOURCES, normalize
from jobs_es.sources import feinaactiva
from jobs_es import db as dbmod
from jobs_es.models import Job


def ad(*, id="FA1", title="OPERARI/A DE PRODUCCIÓ", salary_min="2600",
       salary_max="2800", working_hours="Jornada completa",
       date="11/11/2026", status="PUBLISHED", url=None, content="Muntatge industrial",
       experience="Experiència 0 anys", requirements="Experiència 0 anys"):
    url = url or f"https://feinaactiva.gencat.cat/search/offers/detail/{id}"
    return f"""<ad><id>{id}</id><url>{url}</url><title>{title}</title>
    <content>{content}</content><company>Empresa industrial</company>
    <experience>{experience}</experience><requirements>{requirements}</requirements>
    <contract>Contracte indefinit</contract><workingHours>{working_hours}</workingHours>
    <date>{date}</date><salaryMin>{salary_min}</salaryMin><salaryMax>{salary_max}</salaryMax>
    <city>Barcelona</city><region>BARCELONA</region><status>{status}</status></ad>"""


def feed(*ads):
    return "<ofertes><feinaactiva>" + "".join(ads) + "</feinaactiva></ofertes>"


def detail(*, id="FA1", title="OPERARI/A DE PRODUCCIÓ", salary_min="2600",
           salary_max="2800", date="11/11/2026", requisits="Experiència 0 anys",
           pay_count=None, weekly_hours=None, salary_label="Salari mensual brut",
           requisits_html=None):
    salary = f"{salary_label} des de '{salary_min}' fins a '{salary_max}'" if salary_max else f"{salary_label} {salary_min}"
    extras = "".join(f"<li>{item}</li>" for item in (
        ([f"{weekly_hours} hores setmanals"] if weekly_hours else [])
        + ([f"{pay_count} pagues"] if pay_count else [])
    ))
    requirements = requisits_html if requisits_html is not None else f"<p>{requisits}</p>"
    return f"""<html><head><title>Oferta de treball: {title} - Feina Activa</title></head>
    <body><h1>{title}</h1><p>Referència oferta: {id}</p>
    <p>Data publicació: {date}</p><p>Descripció de l'oferta: Muntatge industrial</p>
    <div><h3>Requisits</h3>{requirements}</div><h3>Condicions del lloc de treball</h3>
    <ul><li>Jornada completa</li>{extras}<li>{salary}</li></ul>
    <a>Inscriure'm</a></body></html>"""


def test_feinaactiva_is_registered_opt_in_only():
    assert "feinaactiva" in SOURCES
    assert "feinaactiva" not in DEFAULT_SOURCES
    assert "infojobs" not in SOURCES


def test_parse_feed_filters_recent_active_target_sector_but_keeps_unverified_pay():
    xml = feed(
        ad(id="FA1", salary_min="2600"),
        ad(id="FA2", salary_min="2599"),
        ad(id="FA3", date="27/10/2026"),
        ad(id="FA4", title="CAMBRER/A", salary_min="3000"),
        ad(id="FA5", status="CLOSED"),
        ad(id="FA6", title="TERAPEUTA OCUPACIONAL", salary_min="3000",
           content="Treball en un entorn de producció industrial"),
    )

    candidates, info = feinaactiva.parse_feed(xml, today=dt.date(2026, 11, 11))

    assert [candidate["id"] for candidate in candidates] == ["FA1", "FA2"]
    assert candidates[0].get("hourly") is None
    assert candidates[0]["sector"] == "industria"
    assert info["listed"] == 6
    assert info["found"] == 2


def test_parse_feed_never_assumes_fulltime_hours_or_filters_on_estimated_hourly():
    xml = feed(
        ad(id="FA1", salary_min="1300", working_hours="Jornada parcial (20 hores - jornada setmanal)"),
        ad(id="FA2", salary_min="1300", working_hours="Jornada parcial (20 hores - jornada mensual)"),
        ad(id="FA3", salary_min="1300", working_hours="Jornada completa"),
    )

    candidates, _ = feinaactiva.parse_feed(xml, today=dt.date(2026, 11, 11))

    assert [candidate["id"] for candidate in candidates] == ["FA1", "FA2", "FA3"]
    assert [candidate["weekly_hours"] for candidate in candidates] == [20, None, None]
    assert all(candidate.get("hourly") is None for candidate in candidates)


def test_parse_feed_deduplicates_same_offer_and_rejects_external_links():
    xml = feed(
        ad(id="FA1"),
        ad(id="FA1", url="https://feinaactiva.gencat.cat/search/offers/detail/FA1?utm_source=x"),
        ad(id="FA2", url="https://example.org/job/FA2"),
    )

    candidates, info = feinaactiva.parse_feed(xml, today=dt.date(2026, 11, 11))

    assert [candidate["id"] for candidate in candidates] == ["FA1"]
    assert info["duplicates"] == 1


def test_parse_detail_calculates_only_from_gross_salary_pays_and_weekly_hours():
    candidates, _ = feinaactiva.parse_feed(
        feed(ad(working_hours="Jornada completa (40 hores - jornada setmanal)")),
        today=dt.date(2026, 11, 11),
    )

    job = feinaactiva.parse_detail(candidates[0], detail(pay_count=12, weekly_hours=40))

    assert job is not None
    assert job.hourly == pytest.approx(15)
    assert "brut" in job.salary_text
    assert "12 pagas" in job.salary_text
    assert "40 horas/semana" in job.salary_text
    assert job.posted_at == "2026-11-11"
    assert job.url == candidates[0]["url"]


def test_single_monthly_gross_without_desde_is_preserved_but_not_assumed_hourly():
    candidate, _ = feinaactiva.parse_feed(
        feed(ad(salary_min="2200", salary_max="2200",
                working_hours="Jornada parcial (25 hores - jornada setmanal)")),
        today=dt.date(2026, 11, 11),
    )

    job = feinaactiva.parse_detail(
        candidate[0], detail(salary_min="2200", salary_max=None, weekly_hours=25),
    )

    assert job is not None
    assert job.hourly is None
    assert "2200" in job.salary_text
    assert "mensual" in job.salary_text.lower()
    assert "brut" in job.salary_text.lower()
    assert "pagas no indicadas" in job.salary_text.lower()


def test_explicit_bruto_hourly_rate_overrides_unverifiable_monthly_equivalence():
    candidate, _ = feinaactiva.parse_feed(
        feed(ad(salary_min="2100", salary_max="2200")), today=dt.date(2026, 11, 11),
    )
    page = detail(salary_min="2100", salary_max="2200").replace(
        "</ul>", "<li>Salario: 13,69 b/hora</li></ul>",
    )

    job = feinaactiva.parse_detail(candidate[0], page)

    assert job is not None
    assert job.hourly == pytest.approx(13.69)
    assert "13,69 b/hora" in job.salary_text


def test_conflicting_monthly_gross_amounts_are_not_treated_as_confirmed():
    candidate, _ = feinaactiva.parse_feed(
        feed(ad(salary_min="2336", salary_max="2336")), today=dt.date(2026, 11, 11),
    )
    page = detail(salary_min="2336", salary_max=None, pay_count=12).replace(
        "</ul>", "<li>Remuneració bruta de 2.236 € al mes, distribuïts en 12 pagues</li></ul>",
    )

    job = feinaactiva.parse_detail(candidate[0], page)

    assert job is not None
    assert job.hourly is None
    assert "importes brutos mensuales en conflicto" in job.salary_text
    assert "2.236" in job.salary_text


@pytest.mark.parametrize(("amount", "expected"), [("2.200", 2200), ("3.000", 3000), ("3.500", 3500)])
def test_spanish_thousands_separator_is_parsed_as_currency_amount(amount, expected):
    assert feinaactiva._amount(amount) == expected


@pytest.mark.parametrize(("amount", "number"), [("2.200 €", 2200), ("3.000 €", 3000), ("3.500 €", 3500)])
def test_single_monthly_gross_amount_with_thousands_separator_needs_no_desde(amount, number):
    candidate, _ = feinaactiva.parse_feed(
        feed(ad(salary_min=str(number), salary_max="")), today=dt.date(2026, 11, 11),
    )

    job = feinaactiva.parse_detail(
        candidate[0], detail(salary_min=amount, salary_max=None),
    )

    assert job is not None
    assert job.hourly is None
    assert amount in job.salary_text
    assert "€/mes brutos" in job.salary_text


@pytest.mark.parametrize(
    "requirement",
    ["CFGS, se valorará", "CFGS preferiblemente", "CFGS no imprescindible"],
)
def test_optional_requirement_phrasing_does_not_become_mandatory(requirement):
    required, valued = feinaactiva._classify_requirements([requirement])

    assert required == []
    assert valued == [requirement]


def test_range_equivalence_uses_the_lower_endpoint_not_the_midpoint():
    candidate, _ = feinaactiva.parse_feed(
        feed(ad(salary_min="2800", salary_max="2900",
                working_hours="Jornada completa (40 hores - jornada setmanal)")),
        today=dt.date(2026, 11, 11),
    )

    job = feinaactiva.parse_detail(
        candidate[0], detail(salary_min="2800", salary_max="2900",
                             pay_count=12, weekly_hours=40),
    )

    assert job.hourly == pytest.approx(2800 * 12 / (40 * 52))
    assert "2800–2900" in job.salary_text


def test_published_annual_gross_can_be_used_without_assuming_monthly_pay_count():
    candidate, _ = feinaactiva.parse_feed(
        feed(ad(salary_min="3400", salary_max="", working_hours="40 hores setmanals")),
        today=dt.date(2026, 11, 11),
    )
    page = detail(salary_min="3400", salary_max=None, weekly_hours=40).replace(
        "<li>Salari mensual brut 3400</li>",
        "<li>Salari mensual brut 3400</li><li>Salario bruto anual desde 40.800 €</li>",
    )

    job = feinaactiva.parse_detail(candidate[0], page)

    assert job is not None
    assert job.hourly == pytest.approx(40800 / (40 * 52))
    assert "pagas no indicadas" in job.salary_text
    assert "40.800 €/año brutos" in job.salary_text


def test_net_monthly_salary_is_preserved_but_never_qualifies_as_gross_hourly():
    candidate, _ = feinaactiva.parse_feed(
        feed(ad(salary_min="3000", salary_max="3000")), today=dt.date(2026, 11, 11),
    )

    job = feinaactiva.parse_detail(
        candidate[0], detail(salary_min="3000", salary_max=None,
                             pay_count=12, weekly_hours=40,
                             salary_label="Salari mensual net"),
    )

    assert job is not None
    assert job.hourly is None
    assert "net" in job.salary_text.lower()


def test_feed_detail_salary_mismatch_is_kept_out_of_strict_hourly():
    candidate, _ = feinaactiva.parse_feed(feed(ad()), today=dt.date(2026, 11, 11))

    job = feinaactiva.parse_detail(candidate[0], detail(salary_min="2599"))

    assert job is not None
    assert job.hourly is None
    assert "no coincide" in job.salary_text


def test_feed_detail_salary_mismatch_never_gets_an_hourly_even_with_complete_hours_and_pays():
    candidate, _ = feinaactiva.parse_feed(
        feed(ad(working_hours="40 hores setmanals")), today=dt.date(2026, 11, 11),
    )

    job = feinaactiva.parse_detail(
        candidate[0], detail(salary_min="2599", pay_count=12, weekly_hours=40),
    )

    assert job is not None
    assert job.hourly is None
    assert "no coincide" in job.salary_text


def test_detail_requirements_are_combined_and_split_into_required_and_valued():
    candidate, _ = feinaactiva.parse_feed(
        feed(ad(title="TÈCNIC/A CAP DE PRODUCCIÓ SUPERVISOR/A",
                experience="Experiència 3 anys", requirements="Experiència 3 anys")),
        today=dt.date(2026, 11, 11),
    )
    page = detail(
        title="TÈCNIC/A CAP DE PRODUCCIÓ SUPERVISOR/A",
        pay_count=12, weekly_hours=40,
        requisits_html="<ul><li>Experiència 1 any</li><li>CFGS valorable</li></ul>",
    )

    job = feinaactiva.parse_detail(candidate[0], page)

    assert job is not None
    assert "Experiència 3 anys" in job.text
    assert "Experiència 1 any" in job.text
    assert "CFGS valorable" in job.text
    assert "experiencia_exigida_supera_2_anos" in normalize.feinaactiva_exclusion_reasons(job.title, job.text)
    assert "titulacion_profesional_obligatoria" not in normalize.feinaactiva_exclusion_reasons(job.title, job.text)


@pytest.mark.parametrize(
    ("title", "required", "valued", "expected"),
    [
        ("TÉCNICO JEFE SUPERVISOR", "Experiència 2 anys", "CFGS valorable", []),
        ("Operario", "Experiència 24 mesos", "", []),
        ("Operario", "Experiència 25 mesos", "", ["experiencia_exigida_supera_2_anos"]),
        ("Operario", "CFGM o CFGS en Mecànica", "", ["titulacion_profesional_obligatoria"]),
        ("Operario", "Experiència 1 any", "Títol universitari valorable", []),
        ("Operario", "TÍTOL DE GRAU obligatori", "", ["titulacion_universitaria_obligatoria"]),
        ("Operario", "Experiència mínima de 3 a 6 mesos", "", []),
        ("Operario", "Experiència 5 anys valorable", "", []),
        ("Operario", "Grau universitari en Enginyeria", "", ["titulacion_universitaria_obligatoria"]),
        ("Operario", "Experiència 3 anys preferible", "", []),
    ],
)
def test_feinaactiva_exclusions_use_mandatory_requirements_not_title_keywords(
    title, required, valued, expected,
):
    text = f"[FA_REQUIRED]\n{required}\n[FA_VALUED]\n{valued}"

    assert normalize.feinaactiva_exclusion_reasons(title, text) == expected


@pytest.mark.parametrize(
    "page",
    [
        detail(id="OTHER"),
        detail(date="10/11/2026"),
        detail(requisits=""),
        detail().replace("Inscriure'm", "Oferta tancada"),
    ],
)
def test_parse_detail_rejects_unverified_or_closed_offer(page):
    candidates, _ = feinaactiva.parse_feed(feed(ad()), today=dt.date(2026, 11, 11))

    assert feinaactiva.parse_detail(candidates[0], page) is None


def test_run_is_limited_to_20_detail_requests_and_reports_unchecked(monkeypatch):
    offers = [ad(id=f"FA{i}") for i in range(25)]
    xml = feed(*offers)
    requested = []

    def fake_get(url, *, source, retries):
        requested.append(url)
        body = xml if url == feinaactiva.FEED else detail(
            id=url.rsplit("/", 1)[-1],
        )
        return type("Response", (), {"text": body})()

    monkeypatch.setattr(feinaactiva.hc, "get", fake_get)

    jobs, info = feinaactiva.run(None, budget=200, today=dt.date(2026, 11, 11))

    assert len(jobs) == 20
    assert len(requested) == 21
    assert info["detail_fetched"] == 20
    assert info["found"] == 25
    assert info["not_checked"] == 5


def test_upsert_replaces_legacy_unverified_feinaactiva_salary(tmp_path, monkeypatch):
    monkeypatch.setattr(dbmod, "DB_PATH", tmp_path / "jobs.db")
    con = dbmod.connect()
    old = Job(
        source="feinaactiva", url="https://feinaactiva.gencat.cat/job/old",
        title="CHÓFER", salary_text="2800–2900 €/mes bruts · eq. conservadora a 40 h/semana, 12 meses/año",
        hourly=16.15,
    )
    new = Job(
        source="feinaactiva", url=old.url, title=old.title,
        salary_text="2800–2900 €/mes bruts · pagas y horas no verificables",
        hourly=None,
    )

    assert dbmod.upsert(con, old.row()) is True
    assert dbmod.upsert(con, new.row()) is False
    row = con.execute("SELECT hourly, salary_text FROM jobs WHERE id=?", (old.id,)).fetchone()

    assert row[0] is None
    assert "no verificables" in row[1]
    con.close()


def test_run_reports_invalid_feed_without_detail_requests(monkeypatch):
    requested = []

    def fake_get(url, *, source, retries):
        requested.append(url)
        return type("Response", (), {"text": "<broken"})()

    monkeypatch.setattr(feinaactiva.hc, "get", fake_get)

    jobs, info = feinaactiva.run(None, budget=20)

    assert jobs == []
    assert len(requested) == 1
    assert info["parse_errors"] == 1
    assert "invalid_feed" in info["warnings"]
