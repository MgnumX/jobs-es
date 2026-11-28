# Specification: jobs-es

## Goal

Collect Spanish job listings from registered sources and publish a self-contained, offline HTML report. The current scope prioritizes logistics, retail, and general listings with salary information. Listings are observations from source sites; a recent scrape is not a guarantee that an employer still accepts applications.

## Active sources

The registry in `src/jobs_es/sources/__init__.py` is authoritative. It currently enables:

| Source | Integration | Notes |
|---|---|---|
| Amazon | Public Amazon Jobs API | Direct employer listings |
| Correos | SuccessFactors | Employer portal |
| DIA | Teamtailor JSON feed | Employer portal |
| InfoJobs | Official API | Requires user-owned client credentials |
| Jobandtalent | Jobandtalent API | Includes hourly rates in source data |
| Jobeka | Logistics listings | Aggregated source |
| Lidl | Lidl jobs API | Employer portal |
| Mercadona | Avature | Employer portal |
| Randstad | Server-rendered listings | ETT portal |

Other source modules may exist without being registered. Only keys present in the active registry run from the default CLI command.

## Data and report

1. Each registered adapter returns `Job` records and source-level run information.
2. The CLI filters excluded roles, normalizes urgency and upserts accepted records into `data/jobs.db`.
3. Source metrics and warnings are written to `data/report.json`.
4. The HTML generator builds `jobs_es.html` from rows observed in the activity window.

Each record should retain title, employer, location, URL, source, sector, original salary text when available, and flags used by the report. Salary values are normalized to €/h for comparison. Monthly and annual amounts are conversions, not source-published hourly rates. Missing salaries can be estimated for ranking, and those estimates must remain visibly distinguished from salary data found in the listing.

The current “active” flag means seen by the scraper within the last 14 days. It is a recency heuristic, not employer-side confirmation. Per-source errors and warnings must remain visible in the run report.

## Comparison score

The report compares normalized hourly pay with a manually maintained estimate of monthly room rent, using 175 work hours as the monthly conversion. It is only a rough affordability signal. The rent values have no automatic refresh, some locations use a fallback, and the score does not include taxes, contract hours, utilities, or commute costs. Preserve those caveats in the UI and documentation.

## Operational behavior

- `uv run jobs-es` runs every active source. A source error is recorded and does not stop later sources.
- `--only` selects registered source keys; `--pages`, `--budget`, and source-specific options bound work.
- `--build-only` rebuilds the HTML from the local database without fetching source sites.
- HTTP requests use the shared client, timeouts, identifiable user agent, retry policy, and source pacing. Prefer public APIs and permitted listing pages; do not bypass access controls.
- GitHub Actions runs daily and on manual dispatch. It restores SQLite state from an Actions cache, and commits the HTML and source run report. Cache eviction can reset observation history.
- Offline tests must not call live sites. Current tests cover salary guards and selected parser fixtures; source-adapter contract coverage is incomplete.

## Out of scope

- Circumventing mobile-app authentication, CAPTCHAs, WAFs, or access controls.
- Presenting stale or merely recently observed listings as confirmed open vacancies.
- Treating the room-cost score as net income or a guarantee of affordability.
- Adding high-frequency polling without checking the source's access rules and request budget.
