import sqlite3

from jobs_es import analytics, db as dbmod, html as html_mod, report
from jobs_es.normalize import (
    DEFAULT_RENT,
    classify_hiring_channel,
    detect_gross_status,
    parse_salary_strict,
    rent_info,
)
from jobs_es.sources import amazon, jobandtalent, jobeka, lidl, mercadona


def test_amazon_never_verified_hourly(monkeypatch):
    monkeypatch.setattr(
        amazon.hc,
        "get",
        lambda *a, **kw: type(
            "R", (), {"json": staticmethod(lambda: {"hits": 1, "jobs": [{"title": "Warehouse Associate", "job_path": "/es/1", "normalized_location": "Illescas, Toledo", "company_name": "Amazon", "posted_date": "December 10, 2026"}]})}
        )(),
    )
    jobs, _ = amazon.run(None, max_pages=1)
    assert len(jobs) == 1
    j = jobs[0]
    assert j.hourly is None
    assert j.salary_kind == "estimated"
    assert j.gross_status == "unknown"
    assert j.hiring_channel == "direct"


def test_mercadona_and_lidl_monthly_annual_without_hours_never_verified():
    m_res = parse_salary_strict("Retribución mensual de 1.734€ a 2.346€")
    assert m_res["hourly"] is None
    assert m_res["salary_kind"] == "estimated"
    assert m_res["gross_status"] == "unspecified"

    l_res = parse_salary_strict("18.800€ hasta 21.000€")
    assert l_res["hourly"] is None
    assert l_res["salary_kind"] == "estimated"

    # Explicit hours + pays -> calculated_verified
    calc = parse_salary_strict("Salario 1.500€ brutos/mes en 14 pagas, 40 horas semanales")
    assert calc["hourly"] is not None
    assert calc["salary_kind"] == "calculated_verified"
    assert calc["gross_status"] == "confirmed_gross"


def test_jobandtalent_hourly_vs_monthly(monkeypatch):
    payload = {
        "meta": {"totalPages": 1},
        "data": {
            "jobOpportunities": [
                {"title": "Mozo", "companyName": "DHL", "formattedLocation": "Calle 1, 28901, Getafe, Madrid, Spain", "payRate": {"baseSalary": "9.94", "baseSalaryPeriod": "hour"}, "slug": "mozo-1", "createdAt": "2026-12-10"},
                {"title": "Operario", "companyName": "X", "formattedLocation": "Calle 2, 28901, Getafe, Madrid, Spain", "payRate": {"baseSalary": "1997", "baseSalaryPeriod": "month"}, "slug": "op-2", "createdAt": "2026-12-10"},
            ]
        },
    }
    monkeypatch.setattr(jobandtalent.hc, "get_json", lambda *a, **kw: payload)
    monkeypatch.setattr(jobandtalent, "PROVINCES", ["madrid"])
    jobs, _ = jobandtalent.run(None)
    by_t = {j.title: j for j in jobs}
    assert by_t["Mozo"].hourly == 9.94
    assert by_t["Mozo"].salary_kind == "published_hourly"
    assert by_t["Mozo"].gross_status == "unspecified"
    assert by_t["Mozo"].hiring_channel == "ett"

    assert by_t["Operario"].hourly is None
    assert by_t["Operario"].salary_kind == "estimated"
    assert by_t["Operario"].hiring_channel == "ett"


def test_jobeka_separates_gross_unspecified_net_and_channel():
    g = parse_salary_strict("16,54 € brutos/hora")
    assert g["hourly"] == 16.54 and g["salary_kind"] == "published_hourly" and g["gross_status"] == "confirmed_gross"

    u = parse_salary_strict("13,4 Por Hora")
    assert u["hourly"] == 13.4 and u["salary_kind"] == "published_hourly" and u["gross_status"] == "unspecified"

    n = parse_salary_strict("12,00 € netos/hora")
    assert n["hourly"] is None and n["salary_kind"] == "published_hourly" and n["gross_status"] == "net"

    assert classify_hiring_channel("jobeka", "", False) == "intermediary"


def test_rent_info_eliminates_all_6_collisions_and_marks_eligibility():
    assert rent_info("Gibraleón", "Huelva")["scope"] == "province"
    assert rent_info("Gibraleón", "Huelva")["rent"] == 270
    assert rent_info("Gibraleón", "Huelva")["is_municipal_eligible"] is False

    lp = rent_info("Las Palmas de Gran Canaria", "Las Palmas")
    assert lp["rent"] == 400 and lp["scope"] == "municipality" and lp["is_municipal_eligible"] is True

    ant = rent_info("Antigua", "Las Palmas")
    assert ant["rent"] == 400 and ant["scope"] == "province" and ant["is_municipal_eligible"] is False

    ss_reyes = rent_info("San Sebastián de los Reyes", "Madrid")
    assert ss_reyes["rent"] == 480 and ss_reyes["scope"] == "metro" and ss_reyes["is_municipal_eligible"] is True

    cast = rent_info("Castelló", "Valencia")
    assert cast["rent"] == 420 and cast["scope"] == "province" and cast["is_municipal_eligible"] is False

    onda = rent_info("Onda", "Valencian Community")
    assert onda["rent"] == 280 and onda["scope"] == "province" and onda["is_municipal_eligible"] is False

    fb = rent_info("PuebloInventado", "")
    assert fb["rent"] == DEFAULT_RENT and fb["scope"] == "generic_fallback" and fb["is_municipal_eligible"] is False


def test_invalidate_unverified_legacy_never_upgrades_old_rows():
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.executescript(dbmod._SCHEMA)
    con.executemany(
        "INSERT INTO jobs (id, source, url, hourly, salary_text, salary_kind) VALUES (?, ?, ?, ?, ?, ?)",
        [
            ("legacy_amz", "amazon", "https://amazon.jobs/1", 10.60, "~10.60 €/h (est. convenio)", ""),
            ("legacy_mer", "mercadona", "https://mercadona.avature.net/1", 11.66, "1.734€ a 2.346€", ""),
            ("verified_jt", "jobandtalent", "https://jobs.jobandtalent.com/1", 9.94, "9.94 €/h", "published_hourly"),
        ],
    )
    changed = dbmod.invalidate_unverified_legacy(con)
    assert changed == 2
    rows = {r["id"]: dict(r) for r in con.execute("SELECT * FROM jobs")}
    assert rows["legacy_amz"]["hourly"] is None
    assert rows["legacy_amz"]["salary_kind"] == "estimated"
    assert rows["legacy_mer"]["hourly"] is None
    assert rows["verified_jt"]["hourly"] == 9.94
    assert rows["verified_jt"]["salary_kind"] == "published_hourly"


def test_analytics_reconciliation_and_no_gross_mixing(tmp_path, monkeypatch):
    monkeypatch.setattr(html_mod, "OUT", tmp_path / "jobs.html")
    monkeypatch.setattr(html_mod, "REPORT_PATH", tmp_path / "report.json")
    rows = [
        {"title": "A", "url": "https://ex.com/1", "company": "J", "city": "Madrid", "province": "Madrid", "sector": "logistica", "source": "jobeka", "housing": 0, "food": 0, "direct": 0, "urgent": 0, "first_seen": "2026-12-14", "last_seen": "2026-12-14", "hourly": 16.54, "salary_kind": "published_hourly", "gross_status": "confirmed_gross", "hiring_channel": "intermediary", "salary_text": "16,54 € brutos/h", "posted_at": "2026-12-14"},
        {"title": "B", "url": "https://ex.com/2", "company": "JT", "city": "Getafe", "province": "Madrid", "sector": "logistica", "source": "jobandtalent", "housing": 0, "food": 0, "direct": 0, "urgent": 0, "first_seen": "2026-12-14", "last_seen": "2026-12-14", "hourly": 10.0, "salary_kind": "published_hourly", "gross_status": "unspecified", "hiring_channel": "ett", "salary_text": "10.0 €/h", "posted_at": "2026-12-14"},
        {"title": "C", "url": "https://ex.com/3", "company": "M", "city": "PuebloX", "province": "Valencia", "sector": "comercio", "source": "mercadona", "housing": 0, "food": 0, "direct": 1, "urgent": 0, "first_seen": "2026-12-14", "last_seen": "2026-12-14", "hourly": None, "salary_kind": "estimated", "gross_status": "unspecified", "hiring_channel": "direct", "salary_text": "1.734€", "posted_at": "2026-12-14"},
    ]
    out_html = html_mod.build(rows)
    jobs = analytics.load_jobs_from_html(out_html)
    snap = analytics.build_snapshot(jobs, {"active_window_days": 14}, git_sha="testsha")
    assert snap["reconciliation"]["n_active"] == 3
    assert snap["verified_hourly_summary"]["confirmed_gross"]["n"] == 1
    assert snap["verified_hourly_summary"]["unspecified_gross"]["n"] == 1
    assert snap["by_hiring_channel"]["intermediary"]["n_active"] == 1
    assert snap["reconciliation"]["by_salary_state"]["verified_hourly"] == 2
    svg = analytics.render_transparency_svg(snap)
    assert "Cobertura salarial horaria verificable en nuestra muestra" in svg


def test_known_ids_excludes_invalidated_and_prioritizes_hourly_revalidation():
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.executescript(dbmod._SCHEMA)
    con.executemany(
        "INSERT INTO jobs (id, source, url, active, salary_text, salary_kind, salary_basis, last_seen) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [
            ("ver1", "jobeka", "https://ex.com/v1", 1, "12 €/h", "published_hourly", "published_hourly_rate", "2026-12-14"),
            ("inv_hr", "jobeka", "https://ex.com/ih", 1, "11,50 €/h", "estimated", "legacy_invalidated_missing_evidence", "2026-12-10"),
            ("inv_no", "jobeka", "https://ex.com/in", 1, "1800 €/mes", "estimated", "legacy_invalidated_missing_evidence", "2026-12-13"),
        ],
    )
    known = dbmod.known_ids(con, {"ver1", "inv_hr", "inv_no"})
    assert known == {"ver1"}

    pending = dbmod.pending_revalidation_rows(con, "jobeka", limit=10)
    assert [r["id"] for r in pending] == ["inv_hr", "inv_no"]

    dbmod.mark_revalidation_checked(con, "inv_hr", "revalidation_unavailable_or_unverified")
    pending_after = dbmod.pending_revalidation_rows(con, "jobeka", limit=10)
    assert [r["id"] for r in pending_after] == ["inv_no"]


def test_salary_state_distinguishes_5_categories(tmp_path, monkeypatch):
    monkeypatch.setattr(html_mod, "OUT", tmp_path / "jobs.html")
    monkeypatch.setattr(html_mod, "REPORT_PATH", tmp_path / "report.json")
    rows = [
        {"title": "V", "url": "https://ex.com/1", "company": "J", "city": "Madrid", "province": "Madrid", "sector": "logistica", "source": "jobandtalent", "housing": 0, "food": 0, "direct": 0, "urgent": 0, "first_seen": "2026-12-14", "last_seen": "2026-12-14", "hourly": 10.0, "salary_kind": "published_hourly", "gross_status": "unspecified", "salary_text": "10 €/h", "posted_at": "2026-12-14"},
        {"title": "P", "url": "https://ex.com/2", "company": "J", "city": "Madrid", "province": "Madrid", "sector": "logistica", "source": "jobandtalent", "housing": 0, "food": 0, "direct": 0, "urgent": 0, "first_seen": "2026-12-14", "last_seen": "2026-12-14", "hourly": None, "salary_kind": "estimated", "gross_status": "unspecified", "salary_basis": "legacy_invalidated_missing_evidence", "salary_text": "11.50 €/h", "posted_at": "2026-12-14"},
        {"title": "M", "url": "https://ex.com/3", "company": "M", "city": "Madrid", "province": "Madrid", "sector": "comercio", "source": "mercadona", "housing": 0, "food": 0, "direct": 1, "urgent": 0, "first_seen": "2026-12-14", "last_seen": "2026-12-14", "hourly": None, "salary_kind": "estimated", "gross_status": "unspecified", "salary_text": "1.734€", "posted_at": "2026-12-14"},
        {"title": "Mozo", "url": "https://ex.com/4", "company": "A", "city": "Madrid", "province": "Madrid", "sector": "logistica", "source": "amazon", "housing": 0, "food": 0, "direct": 1, "urgent": 0, "first_seen": "2026-12-14", "last_seen": "2026-12-14", "hourly": None, "salary_kind": "estimated", "gross_status": "unknown", "salary_text": "", "posted_at": "2026-12-14"},
        {"title": "X", "url": "https://ex.com/5", "company": "D", "city": "Madrid", "province": "Madrid", "sector": "logistica", "source": "dia", "housing": 0, "food": 0, "direct": 1, "urgent": 0, "first_seen": "2026-12-14", "last_seen": "2026-12-14", "hourly": None, "salary_kind": "unknown", "gross_status": "unknown", "salary_text": "", "posted_at": "2026-12-14"},
    ]
    out_html = html_mod.build(rows)
    jobs = analytics.load_jobs_from_html(out_html)
    snap = analytics.build_snapshot(jobs, {"active_window_days": 14}, git_sha="t")
    states = snap["reconciliation"]["by_salary_state"]
    assert states["verified_hourly"] == 1
    assert states["pending_revalidation"] == 1
    assert states["published_non_hourly"] == 1
    assert states["internal_estimate_only"] == 1
    assert states["no_salary_extracted"] == 1


def test_report_has_results_distinction():
    info_zero = report.normalize_source_info("randstad", {"listed": 0})
    assert info_zero["has_results"] is False
    assert "below_expected_minimum" in info_zero["warnings"]
    info_ok = report.normalize_source_info("amazon", {"listed": 3})
    assert info_ok["has_results"] is True
