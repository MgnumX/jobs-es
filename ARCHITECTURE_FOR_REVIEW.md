# Architecture: jobs-es

## Purpose

Collect Spanish job listings from registered sources, normalize the fields used for comparison, and publish one self-contained HTML report. Current focus: logistics, retail, and salary-visible general listings. The HTML works offline after generation.

## Runtime flow

```text
CLI
  -> registered source adapters
  -> normalize title, location, sector and salary
  -> upsert listing into SQLite
  -> calculate salary/rent comparison fields
  -> write data/report.json
  -> build jobs_es.html
```

Each adapter lives in `src/jobs_es/sources/` and registers itself through `src/jobs_es/sources/__init__.py`. The active registry currently contains nine adapters:

| Key | Integration |
|---|---|
| `amazon` | Amazon Jobs public API |
| `correos` | SuccessFactors |
| `dia` | Teamtailor JSON feed |
| `infojobs` | Official API; optional user credentials |
| `jobandtalent` | Jobandtalent API |
| `jobeka` | Logistics listings |
| `lidl` | Lidl jobs API |
| `mercadona` | Avature |
| `randstad` | Server-rendered listings |

Other implemented adapters are not imported by the active registry: `barcelo`, `fuerte`, `iman`, `melia`, `palladium`, `riu`, and `turijobs`. `_adecco_disabled.py` is retained for reference after its endpoint stopped working.

## State and freshness

- `src/jobs_es/db.py` stores listings in `data/jobs.db`.
- Listing IDs are derived from source and canonical URL. `first_seen` and `last_seen` support deduplication and recency.
- The active flag is a 14-day observation window. It does not prove an employer is still accepting applications.
- GitHub Actions restores the ignored SQLite file from an Actions cache before scraping. The cache is best-effort and can be evicted; a cache miss starts a fresh local history.
- `data/report.json` contains per-source run metrics and warnings. The workflow commits it with the generated report.
- `jobs_es.html` is generated from active rows and can be opened locally without a server.

## Salary and affordability

`src/jobs_es/normalize.py` parses hourly, monthly, and annual salary text into a comparable hourly value, with guardrails for bonuses and implausible results. The original salary text is retained for review. When no salary is present, report-time estimates may use a role/city median or a collective-agreement estimate.

The location score compares the normalized hourly rate with a manually maintained estimate of room rent. That score is a rough comparison, not disposable income: the rent table has no automated refresh, unknown cities use a default, and the calculation does not model tax, contract hours, or utilities. Keep those limitations visible when changing the ranking.

## Network behavior

`src/jobs_es/httpclient.py` centralizes HTTP requests, timeouts, retries, user agent, and pacing. Source-specific delays live in `source_meta.py`. Prefer public APIs or documented listing pages; do not add proxy rotation or access-control bypasses. If a source fails or its response changes, surface a per-source warning in `data/report.json` rather than silently presenting an empty result as a successful crawl.

## Tests and current gaps

The test suite runs offline in GitHub Actions. It covers salary parsing and selected parser fixtures; the active source adapters do not all have fixture-based contract tests. Add fixtures from sanitized public responses when maintaining an adapter, and keep tests independent of live network calls.

## Entry points

- `src/jobs_es/cli.py`: CLI flags, orchestration, run report.
- `src/jobs_es/models.py`: normalized job record.
- `src/jobs_es/db.py`: SQLite schema, migrations, upserts, activity window.
- `src/jobs_es/normalize.py`: salary parsing, filtering, city rents and ranking.
- `src/jobs_es/html.py`: offline report generator.
- `src/jobs_es/report.py`: per-source run metrics.
- `.github/workflows/scrape.yml`: daily and manual scraping workflow.
- `.github/workflows/tests.yml`: offline tests on push and pull request.
