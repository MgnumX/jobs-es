from jobs_es import html


def test_build_defaults_to_real_salary_floor_and_separates_estimates(tmp_path, monkeypatch):
    monkeypatch.setattr(html, "OUT", tmp_path / "jobs.html")
    monkeypatch.setattr(html, "REPORT_PATH", tmp_path / "report.json")

    page = html.build([]).read_text(encoding="utf-8")

    assert 'id="minPay"' in page
    assert 'value="0"' in page
    assert 'id="estimates"' in page
    assert 'id="unknownGross" checked' in page
    assert 'id="presetStrict"' in page
    assert "sort:'hourly'" in page


def test_build_keeps_published_salary_basis_visible(tmp_path, monkeypatch):
    monkeypatch.setattr(html, "OUT", tmp_path / "jobs.html")
    monkeypatch.setattr(html, "REPORT_PATH", tmp_path / "report.json")
    row = {
        "title": "Operario/a de producción", "url": "https://example.org/job/1",
        "company": "Más Humanos ETT", "city": "Zaragoza", "province": "Zaragoza",
        "sector": "industria", "source": "mashumanos", "housing": 0, "food": 0,
        "direct": 0, "urgent": 0, "first_seen": "2026-11-11", "last_seen": "2026-11-11",
        "hourly": 17.5, "salary_kind": "calculated_verified", "gross_status": "confirmed_gross",
        "salary_text": "2.600 € brutos/mes (14 pagas)",
        "hourly_est": None, "eff_hourly": 17.5, "score": 7.5, "score_src": "",
        "posted_at": "2026-11-11",
    }

    page = html.build([row]).read_text(encoding="utf-8")

    assert '"salary_text": "2.600 € brutos/mes (14 pagas)"' in page
    assert "EQ. BRUTA" in page


def test_build_cites_feinaactiva_with_last_consultation_date(tmp_path, monkeypatch):
    monkeypatch.setattr(html, "OUT", tmp_path / "jobs.html")
    monkeypatch.setattr(html, "REPORT_PATH", tmp_path / "report.json")
    row = {
        "title": "Operari/a de producció", "url": "https://feinaactiva.gencat.cat/job/1",
        "company": "Empresa industrial", "city": "Barcelona", "province": "Barcelona",
        "sector": "industria", "source": "feinaactiva", "housing": 0, "food": 0,
        "direct": 1, "urgent": 0, "first_seen": "2026-11-11", "last_seen": "2026-11-11T10:00:00",
        "hourly": 15.5, "salary_kind": "calculated_verified", "gross_status": "confirmed_gross",
        "salary_text": "2.700 €/mes bruts · eq. conservadora",
        "hourly_est": None, "eff_hourly": 15.5, "score": 7.5, "score_src": "",
        "posted_at": "2026-11-11",
    }

    page = html.build([row]).read_text(encoding="utf-8")

    assert "Generalitat de Catalunya" in page
    assert "Feina Activa" in page
    assert "Última consulta: 2026-11-11" in page


def test_strict_salary_filter_recognizes_catalan_gross_label():
    assert "const isGross=j=>/\\bbrut(?:[oa]s?|s?)\\b/i" in html._JS


def test_unverifiable_feinaactiva_monthly_salary_is_not_explicit_hourly(tmp_path, monkeypatch):
    monkeypatch.setattr(html, "OUT", tmp_path / "jobs.html")
    monkeypatch.setattr(html, "REPORT_PATH", tmp_path / "report.json")
    row = {
        "title": "Operari/a", "url": "https://feinaactiva.gencat.cat/job/1",
        "company": "Empresa", "city": "Barcelona", "province": "Barcelona",
        "sector": "industria", "source": "feinaactiva", "housing": 0, "food": 0,
        "direct": 1, "urgent": 0, "first_seen": "2026-11-11", "last_seen": "2026-11-11",
        "hourly": None, "hourly_est": 18.0, "eff_hourly": 18.0, "score": 1.0,
        "score_src": "convenio", "salary_text": "3.500 €/mes brutos; pagas no indicadas",
        "posted_at": "2026-11-11",
    }

    page = html.build([row]).read_text(encoding="utf-8")

    assert '"hourly": null' in page
    assert '"explicit": false' in page
    assert "estimates:false" in html._JS


def test_monthly_gross_unverifiable_salary_has_a_separate_category(tmp_path, monkeypatch):
    monkeypatch.setattr(html, "OUT", tmp_path / "jobs.html")
    monkeypatch.setattr(html, "REPORT_PATH", tmp_path / "report.json")
    row = {
        "title": "Operario/a", "url": "https://feinaactiva.gencat.cat/job/2",
        "company": "Empresa", "city": "Barcelona", "province": "Barcelona",
        "sector": "industria", "source": "feinaactiva", "housing": 0, "food": 0,
        "direct": 1, "urgent": 0, "first_seen": "2026-11-11", "last_seen": "2026-11-11",
        "hourly": None, "hourly_est": 18.0, "eff_hourly": 18.0, "score": 1.0,
        "score_src": "convenio",
        "salary_text": "3.500 €/mes brutos; pagas no indicadas; equivalencia €/h no verificable",
        "posted_at": "2026-11-11",
    }

    page = html.build([row]).read_text(encoding="utf-8")

    assert "Salario bruto mensual confirmado · €/h no verificable" in page
    assert '"monthly_gross_unverified": true' in page
    assert "const monthly=JOBS.filter(j=>{" in html._JS
    assert "if(pay==null||pay<state.minPay)return false;" in html._JS


def test_inactive_jobandtalent_rows_render_in_a_separate_history(tmp_path, monkeypatch):
    monkeypatch.setattr(html, "OUT", tmp_path / "jobs.html")
    monkeypatch.setattr(html, "REPORT_PATH", tmp_path / "report.json")
    history = [
        {
            "title": "Oferta <antigua>", "url": "https://example.org/old",
            "company": "JobandTalent", "city": "Madrid", "province": "Madrid",
            "sector": "logistica", "source": "jobandtalent", "active": 0,
            "salary_text": "11.01 €/h", "last_seen": "2026-09-27T18:18:12",
        },
        {
            "title": "Oferta activa", "url": "https://example.org/active",
            "company": "JobandTalent", "source": "jobandtalent", "active": 1,
        },
        {
            "title": "Oferta antigua ajena", "url": "https://example.org/other",
            "company": "Otra fuente", "source": "lidl", "active": 0,
        },
    ]

    page = html.build([], history).read_text(encoding="utf-8")

    assert '<details id="jobandtalentHistory">' in page
    assert "Ofertas históricas de JobandTalent: 1" in page
    assert "Oferta &lt;antigua&gt;" in page
    assert "11.01 €/h" in page
    assert "Última detección: 2026-09-27" in page
    assert "Oferta activa" not in page
    assert "Oferta antigua ajena" not in page


def test_history_never_overlaps_with_active_rows(tmp_path, monkeypatch):
    monkeypatch.setattr(html, "OUT", tmp_path / "jobs.html")
    monkeypatch.setattr(html, "REPORT_PATH", tmp_path / "report.json")
    shared_url = "https://jobs.jobandtalent.com/es/offer/shared-1"
    active_rows = [
        {
            "title": "Carretillero activo", "url": shared_url,
            "company": "DHL", "city": "Madrid", "province": "Madrid",
            "sector": "logistica", "source": "jobandtalent",
            "housing": 0, "food": 0, "direct": 0, "urgent": 0,
            "first_seen": "2026-11-10", "last_seen": "2026-11-10",
            "hourly": 17.63, "salary_text": "17.63 €/h", "posted_at": "2026-11-10",
        }
    ]
    history = [
        {
            "title": "Carretillero duplicado", "url": shared_url,
            "company": "DHL", "source": "jobandtalent", "active": 0,
            "salary_text": "17.63 €/h", "last_seen": "2026-09-08",
        },
        {
            "title": "Oferta solo histórica", "url": "https://jobs.jobandtalent.com/es/offer/old-2",
            "company": "Plastic Omnium", "source": "jobandtalent", "active": 0,
            "salary_text": "19.06 €/h", "last_seen": "2026-09-08",
        },
    ]

    page = html.build(active_rows, history).read_text(encoding="utf-8")

    assert "Ofertas históricas de JobandTalent: 1" in page
    assert "Carretillero duplicado" not in page
    assert "Oferta solo histórica" in page


def test_refresh_active_anchor_to_latest():
    import sqlite3
    from jobs_es import db as dbmod

    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.executescript(dbmod._SCHEMA)
    con.executemany(
        "INSERT INTO jobs (id, source, url, last_seen, active) VALUES (?, ?, ?, ?, ?)",
        [
            ("old1", "jobandtalent", "https://example.com/1", "2026-09-08T10:00:00", 0),
            ("old2", "jobandtalent", "https://example.com/2", "2026-09-27T10:00:00", 0),
            ("new1", "jobandtalent", "https://example.com/3", "2026-11-10T10:00:00", 0),
        ],
    )
    dbmod.refresh_active(con, days=14, anchor_to_latest=True)
    active_ids = [r["id"] for r in con.execute("SELECT id FROM jobs WHERE active=1")]
    assert active_ids == ["new1"]


def test_build_includes_methodology_and_open_graph(tmp_path, monkeypatch):
    monkeypatch.setattr(html, "OUT", tmp_path / "jobs.html")
    monkeypatch.setattr(html, "REPORT_PATH", tmp_path / "report.json")

    page = html.build([]).read_text(encoding="utf-8")

    assert 'id="methodology"' in page
    assert 'property="og:image"' in page
    assert "https://mgnumx.github.io/work/jobs-es/" in page


def test_estimated_salary_displays_inline_label_next_to_figure(tmp_path, monkeypatch):
    monkeypatch.setattr(html, "OUT", tmp_path / "jobs.html")
    monkeypatch.setattr(html, "REPORT_PATH", tmp_path / "report.json")

    page = html.build([]).read_text(encoding="utf-8")

    assert 'pay-est-tag">ESTIMADO</span>' in page
    assert "row${isEst?' is-est':''}" in page
    assert 'id="kpiMedianLbl"' in page
