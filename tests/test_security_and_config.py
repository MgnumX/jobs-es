import datetime as dt
import json
from types import SimpleNamespace

import pytest

from jobs_es import cli, config, html as html_mod, httpclient as hc
from jobs_es.sources import feinaactiva


def test_safe_http_url_allows_http_and_https():
    assert html_mod.safe_http_url("https://example.com/offer/1") == "https://example.com/offer/1"
    assert html_mod.safe_http_url("http://example.com/offer/2") == "http://example.com/offer/2"


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        None,
        "javascript:alert(1)",
        "JAVASCRIPT:alert(1)",
        "data:text/html,<script>alert(1)</script>",
        "vbscript:msgbox(1)",
        "file:///etc/passwd",
        "//evil.example/redirect",
    ],
)
def test_safe_http_url_blocks_unsafe_schemes(bad_url):
    assert html_mod.safe_http_url(bad_url) == "#"


def test_html_build_sanitizes_urls_and_escapes_script_tags(tmp_path, monkeypatch):
    out_file = tmp_path / "jobs_es.html"
    report_file = tmp_path / "report.json"
    report_file.write_text(json.dumps({"total_jobs": 1, "sources": {}}), encoding="utf-8")
    monkeypatch.setattr(html_mod, "OUT", out_file)
    monkeypatch.setattr(html_mod, "REPORT_PATH", report_file)

    rows = [
        {
            "title": "Mozos </script><script>alert(1)</script>",
            "url": "javascript:alert(1)",
            "company": "TestCo",
            "city": "Madrid",
            "province": "Madrid",
            "sector": "logistica",
            "source": "amazon",
            "housing": 0,
            "food": 0,
            "direct": 1,
            "urgent": 0,
            "first_seen": "2026-11-11T10:00:00",
            "last_seen": "2026-11-11T10:00:00",
            "hourly": 16.0,
            "salary_text": "16 €/h brutos",
            "posted_at": "2026-11-11",
        }
    ]
    history = [
        {
            "source": "jobandtalent",
            "active": 0,
            "title": "Histórica",
            "url": "javascript:alert(2)",
            "company": "JobandTalent",
            "city": "Madrid",
            "province": "Madrid",
            "last_seen": "2026-11-01",
            "salary_text": "",
        }
    ]

    html_mod.build(rows, history)
    rendered = out_file.read_text(encoding="utf-8")
    assert "javascript:alert(1)" not in rendered
    assert "javascript:alert(2)" not in rendered
    assert "</script><script>alert(1)" not in rendered
    assert "<\\/script>" in rendered
    assert "const safeUrl=" in rendered


def test_feinaactiva_rejects_doctype_and_entity():
    xml_doctype = '<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><ads/>'
    with pytest.raises(ValueError, match="DOCTYPE|ENTITY"):
        feinaactiva.parse_feed(xml_doctype, today=dt.date(2026, 11, 11))


def test_feinaactiva_rejects_oversized_xml(monkeypatch):
    monkeypatch.setattr(feinaactiva, "_MAX_XML_BYTES", 32)
    with pytest.raises(ValueError, match="maximum size"):
        feinaactiva.parse_feed("<ads>" + ("x" * 64) + "</ads>", today=dt.date(2026, 11, 11))


def test_httpclient_rejects_non_http_schemes():
    with pytest.raises(hc.HttpError, match="unsupported URL scheme"):
        hc.get("file:///etc/passwd", retries=0)
    with pytest.raises(hc.HttpError, match="unsupported URL scheme"):
        hc.post_json("ftp://example.com/upload", {"a": 1}, retries=0)


def test_httpclient_rejects_oversized_body(monkeypatch):
    fake_resp = SimpleNamespace(
        url="https://example.com/big",
        status_code=200,
        content=b"x" * 100,
        text="x" * 100,
        headers={"content-type": "text/plain"},
    )
    monkeypatch.setattr(hc, "MAX_BODY_BYTES", 50)
    monkeypatch.setattr(hc._client, "get", lambda *a, **kw: fake_resp)
    with pytest.raises(hc.HttpError, match="too large"):
        hc.get("https://example.com/big", retries=0)


def test_httpclient_sanitizes_log_control_chars(tmp_path, monkeypatch):
    log_path = tmp_path / "fetch_log.jsonl"
    monkeypatch.setattr(hc, "FETCH_LOG", log_path)
    hc._log_fetch("src\nfake", "https://example.com/a\r\nb", status=200, elapsed_ms=5, error="err\x00x")
    line = log_path.read_text(encoding="utf-8").strip()
    assert "\r" not in line
    entry = json.loads(line)
    assert "\n" not in entry["source"]
    assert "\r" not in entry["url"]
    assert "\x00" not in entry["error"]


@pytest.mark.parametrize("profile_name", ["general", "logistics", "catalunya", "hospitality", "all"])
def test_load_config_builtin_profiles(profile_name):
    cfg = config.load_config(profile=profile_name)
    assert cfg.profile == profile_name
    assert cfg.budget == 200
    assert cfg.pages == 12


def test_load_config_from_toml(tmp_path):
    toml_path = tmp_path / "search.toml"
    toml_path.write_text(
        'profile = "catalunya"\n'
        'sources = ["feinaactiva", "amazon"]\n'
        'exclude_sectors = []\n'
        "min_hourly = 13.5\n"
        "budget = 50\n"
        "pages = 4\n",
        encoding="utf-8",
    )
    cfg = config.load_config(toml_path)
    assert cfg.profile == "catalunya"
    assert cfg.sources == ["feinaactiva", "amazon"]
    assert cfg.exclude_sectors == []
    assert cfg.min_hourly == 13.5
    assert cfg.budget == 50
    assert cfg.pages == 4


def test_load_config_rejects_unknown_profile():
    with pytest.raises(ValueError, match="Unknown profile"):
        config.load_config(profile="nonexistent")


def test_cli_list_sources_outputs_sources_and_profiles(capsys):
    cli.main(["--list-sources"])
    out = capsys.readouterr().out
    assert "Sources:" in out
    assert "feinaactiva (opt-in)" in out
    assert "amazon (default)" in out
    assert "Profiles:" in out
    assert "catalunya:" in out
