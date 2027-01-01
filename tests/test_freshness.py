"""Frescura de la página: índice vivo jobs.json, badge de novedades y wording horario.

Fase 1 de "ofertas nuevas e instantáneas al entrar": el scrape commitea
data/jobs.json (índice ligero id+url de las ofertas activas), Pages lo publica
junto al HTML, y la página lo fetchea con cache-buster para mostrar edad de los
datos, nuevas desde la última visita (localStorage) y aviso cliclable de
actualización cuando el índice es más nuevo que los datos embebidos.
Sin auto-reload: los filtros del visitante se conservan hasta que él decide.
"""
import re

from jobs_es import html

ROW = {
    "id": "abc123def4567890",
    "title": "Operario/a de producción", "url": "https://example.org/job/1",
    "company": "Más Humanos ETT", "city": "Zaragoza", "province": "Zaragoza",
    "sector": "industria", "source": "mashumanos", "housing": 0, "food": 0,
    "direct": 0, "urgent": 0, "first_seen": "2026-12-18", "last_seen": "2026-12-18",
    "hourly": 17.5, "salary_kind": "calculated_verified", "gross_status": "confirmed_gross",
    "salary_text": "2.600 € brutos/mes (14 pagas)",
    "hourly_est": None, "eff_hourly": 17.5, "score": 7.5, "score_src": "",
    "posted_at": "2026-12-18",
}

UTC_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+00:00$")


def _build(tmp_path, monkeypatch, rows):
    monkeypatch.setattr(html, "OUT", tmp_path / "jobs.html")
    monkeypatch.setattr(html, "REPORT_PATH", tmp_path / "report.json")
    return html.build(rows).read_text(encoding="utf-8")


def test_page_has_freshness_wiring(tmp_path, monkeypatch):
    page = _build(tmp_path, monkeypatch, [ROW])
    assert 'id="freshBadge"' in page
    assert "window.EMBEDDED_AT=" in page
    assert "jobs.json" in page
    assert "localStorage" in page
    # el id queda embebido para que la página diffie contra el índice vivo
    assert "abc123def4567890" in page


def test_page_says_hourly_not_daily(tmp_path, monkeypatch):
    page = _build(tmp_path, monkeypatch, [])
    assert "Actualización horaria, sin registro." in page
    assert "Actualización diaria" not in page


def test_embedded_at_is_utc_iso(tmp_path, monkeypatch):
    page = _build(tmp_path, monkeypatch, [])
    m = re.search(r'window\.EMBEDDED_AT="([^"]+)"', page)
    assert m, "EMBEDDED_AT missing"
    assert UTC_ISO.match(m.group(1)), m.group(1)


def test_jobs_index_payload_shape():
    rows = [ROW, {"id": "x1", "url": "https://example.org/job/2"},
            {"url": "https://no-id.org"}]  # sin id: se excluye
    p = html.jobs_index_payload(rows, generated_at="2026-12-19T07:00:00+00:00")
    assert p["generated_at"] == "2026-12-19T07:00:00+00:00"
    assert p["total"] == 3
    assert p["jobs"] == [["abc123def4567890", ROW["url"]],
                         ["x1", "https://example.org/job/2"]]


def test_malicious_id_is_escaped_in_embedded_json(tmp_path, monkeypatch):
    """Auditoría 2026-12-19: un id con '</script>' no debe cerrar el script embebido.
    Lo único que cierra el bloque es el </script> legítimo del documento; el del
    JSON queda escapeado como <\\/script> (un <script> de apertura dentro de un
    string JSON es inerte para el parser HTML)."""
    evil = dict(ROW, id='</script><script>alert(1)</script>')
    page = _build(tmp_path, monkeypatch, [evil])
    assert page.count("</script>") == 1
    assert "<\\/script>" in page
    assert 'id="freshBadge"' in page


def test_jobs_index_payload_keeps_id_without_url():
    """Fila con id y sin url se indexa con url None (el diff por id sigue funcionando)."""
    p = html.jobs_index_payload([{"id": "x2"}])
    assert p["jobs"] == [["x2", None]]


def test_refresh_worker_wiring_degrades_gracefully(tmp_path, monkeypatch):
    """Fase 2: con el meta refresh-worker vacío (Worker sin deployar), el botón
    existe pero queda oculto — la página no cambia hasta que el Worker vive."""
    page = _build(tmp_path, monkeypatch, [])
    assert '<meta name="refresh-worker" content="">' in page
    assert '<button id="refreshBtn" class="meta-link" type="button" hidden>' in page


def test_jobs_index_payload_default_timestamp():
    p = html.jobs_index_payload([])
    assert p["total"] == 0 and p["jobs"] == []
    assert UTC_ISO.match(p["generated_at"])