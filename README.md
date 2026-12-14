# jobs-es

Multi-source Spanish job aggregator focused on **hourly gross pay**, **housing/food perks**, and **local rent purchasing power** (`€/h ÷ room €/h`), compiled into a single offline-filterable HTML report.

**Live interactive report:** [https://mgnumx.github.io/jobs-es/](https://mgnumx.github.io/jobs-es/)
**Case study:** [mgnumx.github.io/work/jobs-es/](https://mgnumx.github.io/work/jobs-es/)

![jobs-es interactive report preview](assets/preview.png)

## Why it exists

Spanish job boards hide hourly gross pay behind vague monthly ranges, mix direct employers with temp agencies (ETT), and never tell you whether a salary covers local room rent. `jobs-es` normalizes pay across 10 sources into gross `€/h` (without guessing missing hours or pays), flags housing/meals/direct-hire offers, scores each offer with an indicative room-rent ratio, and outputs a zero-dependency `jobs_es.html`.

## Quickstart

```bash
# Install with uv (Python 3.11+)
uv sync --locked

# List registered sources and built-in search profiles
uv run jobs-es --list-sources

# Run a search profile or custom TOML config
uv run jobs-es --profile catalunya --budget 50
uv run jobs-es --config examples/search.example.toml

# Rebuild jobs_es.html offline from the local SQLite database
uv run jobs-es --build-only
```

## Search Profiles & TOML Config

Built-in `--profile` presets:

| Profile | Focus | Default Sector Exclusions |
| :--- | :--- | :--- |
| `general` | Default Spain logistics, retail & industrial sources | `hosteleria` |
| `logistics` | `amazon`, `correos`, `randstad`, `jobandtalent` | `hosteleria` |
| `catalunya` | `feinaactiva` (SOC XML), `mercadona`, `lidl`, `dia`, `amazon` | `hosteleria` |
| `hospitality` | `jobeka`, `randstad`, `jobandtalent` | None |
| `all` | All 10 registered sources | None |

Custom TOML configuration example (`examples/search.example.toml`):

```toml
profile = "catalunya"
sources = ["feinaactiva", "mercadona", "lidl", "amazon"]
exclude_sectors = ["hosteleria"]
min_hourly = 12.0
budget = 100
pages = 12
```

## Architecture & Sources

- **10 registered sources:** `amazon`, `correos`, `dia`, `feinaactiva` (SOC Catalunya official XML, opt-in), `jobandtalent`, `jobeka`, `lidl`, `mashumanos` (opt-in), `mercadona`, `randstad`. Daily CI executes the 8 default sources and distinguishes registered, executed, last-run-with-results, and active-DB sources (14-day active window).
- **SQLite persistence (`src/jobs_es/db.py`):** Tracks `first_seen`, `last_seen`, 14-day `active` window, 4-way `salary_kind` / `gross_status` / `hiring_channel`, and historical JobandTalent offers with zero overlap.
- **Strict pay & rent normalization (`src/jobs_es/normalize.py`):** Separates `published_hourly`, `calculated_verified`, `estimated`, and `unknown` independently of `confirmed_gross` / `unspecified` / `net`. Room-rent references are **internal orientative assumptions (Jan 2026)** with no external live feed; provincial and generic fallbacks are excluded from municipal rankings.
- **Reproducible analytics (`src/jobs_es/analytics.py`):** Exports strictly reconciled `data/analysis_snapshot.json` and `assets/salary-snapshot.svg`.
- **Standalone HTML output (`src/jobs_es/html.py`):** Generates a single self-contained `jobs_es.html` with instant client-side filtering and Slate & Brass editorial ledger UI.

## Security Audit

Audited with the official Cloudflare `security-audit` skill (`cloudflare/security-audit-skill@security-audit`). All identified trust-boundary findings (DOM XSS URL scheme validation, JSON `</script>` escaping, XML `<!DOCTYPE`/`<!ENTITY` rejection & size caps, HTTP redirect scheme & body limits, and log control-character sanitization) are remediated and verified in [SECURITY.md](SECURITY.md).

## Testing (100% Offline)

```bash
uv run pytest -v
```

All 120 tests run offline against local fixtures with zero live network calls.
