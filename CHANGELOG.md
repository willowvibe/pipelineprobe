# Changelog

All notable changes to PipelineProbe are documented here.

Format follows [Keep a Changelog](https://keepachangelog.com/en/1.0.0/).
Versioning follows [Semantic Versioning](https://semver.org/).

---

## [Unreleased]

### Changed
- retry-duplicates example now runs on Airflow 3.4 (REST API v2, SimpleAuthManager); the diagnostic walkthrough was re-recorded on it and is served from the v0.4.0 release.

---

## [0.4.0] — 2026-12-20

### Added
- Airflow 3 support: the Airflow connector now speaks REST API v2
  (`/api/v2`) with JWT auth from `POST /auth/token`, or a pre-issued token in
  `orchestrator.api_key`. New `orchestrator.api_version` setting
  (`auto` | `v1` | `v2`, default `auto`): `auto` probes
  `/api/v2/monitor/health` and falls back to v1, so Airflow 2 setups behave as
  before. v2 fields are mapped onto the existing models (`is_stale` → inactive,
  nullable `logical_date` → `start_date` / `run_after` fallback, runs ordered
  by `-run_after`). `pipelineprobe doctor` reports the API version, the
  Airflow 3 triggerer and DAG processor health, and whether the login works.
- dbt rule `check_missing_descriptions`: flags models with an empty or
  whitespace-only `description` in `manifest.json` as `info`, so existing
  health scores are not affected. `DbtModel` gains a `description` field.
- Retry-duplicates diagnostic example (`examples/retry-duplicates/`): a local
  Docker stack showing a green Airflow run that doubles rows after a task
  retry, with a transaction-safe fix and the supporting evidence.
- Sample diagnostic page (`site/diagnostic-sample/`): the retry-duplicates
  report published as a standalone HTML walkthrough.

---

## [0.3.2] — 2026-11-20

### Added
- Project URLs in the package metadata (Homepage, Repository, Issues, Changelog,
  Pipeline health audit, Company), so the PyPI project page links to the docs
  site, the source and WillowVibe.

### Changed
- README links to WillowVibe and the pipeline health audit service.

---

## [0.3.1] — 2026-11-15

### Fixed
- README images and documentation links use absolute URLs. PyPI serves the
  README as the project description without rewriting relative paths, so the
  demo GIF, the report screenshot and every doc link were broken on the PyPI
  project page.

### Changed
- The narrated demo and the sample report are published on GitHub Pages
  (<https://willowvibe.github.io/pipelineprobe/>); the README and landing page
  link to the live pages.

---

## [0.3.0] — 2026-11-15

### Added

#### v0.3.0 — Quickstart, sample report, and install shape
- **Docker quickstart** (`examples/quickstart/`) — a real Airflow 2.7.1, dbt and
  Postgres stack with 8 seeded DAGs and deterministic failures;
  `docker compose up --build` writes HTML and JSON reports with no cloud
  accounts or existing pipelines required.
- **Sample report** (`site/report/index.html`) — the quickstart audit committed
  as one self-contained HTML file with working severity filters.
- **Optional `cloud` extra** — `google-cloud-bigquery` and
  `snowflake-connector-python` moved out of the default install. The base
  package covers Airflow, dbt and Postgres; configuring a BigQuery or Snowflake
  warehouse without the extra exits with an install hint instead of a
  traceback.
- Published to PyPI as `pipelineprobe`, uploaded from the release workflow
  through OIDC trusted publishing.

#### v0.2.0 — New Orchestrator Connectors
- **Prefect connector** (`pipelineprobe/connectors/prefect.py`) — connects to a
  Prefect 2/3 Server or Cloud workspace via the Prefect REST API.  Maps flows
  and flow runs to the shared `Dag` / `DagRun` models so all existing rules
  (high failure rate, stale pipelines, …) work out of the box.  Prefect Cloud
  authentication is handled via `orchestrator.api_key` in config.
- **Dagster connector** (`pipelineprobe/connectors/dagster.py`) — queries the
  Dagster GraphQL API to fetch runs, groups them by job name, and exposes each
  job as a `Dag` object.  Supports Dagster Cloud via `orchestrator.api_key`.
- `orchestrator.type` config field now supports `"airflow"` (default),
  `"prefect"`, and `"dagster"`.  The `doctor` command probes all three.
- `orchestrator.api_key` config field (+ `PIPELINEPROBE_ORCHESTRATOR_API_KEY`
  env var) for Prefect Cloud / Dagster Cloud bearer-token authentication.
- `orchestrator_type` key added to the `summary.metadata` block in JSON/HTML
  reports so downstream tooling knows which orchestrator was audited.

#### v0.3.0 — Cost Insights
- **BigQuery cost insights** — `BigQueryConnector.get_cost_insights_sync()`
  queries `INFORMATION_SCHEMA.JOBS_BY_PROJECT` (last 30 days) and returns the
  25 tables with the highest bytes billed.
- **Snowflake credit insights** — `SnowflakeConnector.get_cost_insights_sync()`
  queries `SNOWFLAKE.ACCOUNT_USAGE.WAREHOUSE_METERING_HISTORY` (last 30 days)
  and returns credit consumption per virtual warehouse.
- **`check_expensive_bq_tables`** rule — warning at ≥ 500 GiB billed / 30 days,
  critical at ≥ 5 TiB.
- **`check_snowflake_credit_spenders`** rule — warning at ≥ 500 credits / 30 days,
  critical at ≥ 5 000 credits.
- `report.include_cost_section: true` config flag enables cost-insight queries
  during `pipelineprobe audit`; defaults to `false` (opt-in to avoid requiring
  elevated IAM permissions by default).
- `warehouse.bq_region` config field allows overriding the default BigQuery
  multi-region (`region-us`) for teams using e.g. `region-eu`.
- `doctor` command extended to probe cost-insight permissions when
  `include_cost_section: true` is set.

#### General
- `pipelineprobe audit` now prints a one-line health summary
  (`Health score: N/100 — X critical, Y warning, Z info`) before the
  fail-threshold check.
- `SUPPORTED_ORCHESTRATORS` constant exported from `pipelineprobe.config` for
  validation use in the CLI.
- `init` command now generates a config template documenting all new fields.

### Added (previous Unreleased — UI / bug fixes)
- **Report UI overhaul** — sticky topbar, animated SVG health-score ring, severity filter buttons (All / Critical / Warnings / Info), affected-resource tags on each finding card, subtle per-severity background tints, and responsive print styles.
- **Info count card** — the summary grid now shows a fourth card for informational findings alongside Critical and Warnings.
- `info_count` included in the JSON report summary for downstream tooling.
- `ring_offset` computed in the renderer and injected into the Jinja2 template so the SVG ring accurately reflects the health score.
- BigQuery connector querying `INFORMATION_SCHEMA.TABLE_STORAGE` and `COLUMNS` for real `has_timestamps` detection.
- Snowflake connector using a CTE pattern to work around correlated subquery restrictions.
- `python-dateutil` declared as an explicit dependency in `pyproject.toml`.

### Fixed
- `check_missing_slas` no longer reports false "no SLA configured" findings when the orchestrator API does not expose task SLA configuration (Airflow 2.7.1 never serializes `sla`).
- `pipelineprobe audit --format` was shadowing Python's built-in `format()`. Renamed CLI parameter to `report_format` internally.
- Added validation to `--format` — passing unsupported values (e.g. `csv`) now exits with a clear error.
- `get_dags()` in the Airflow connector now paginates correctly. Previously, organisations with more than 100 DAGs would silently receive truncated results.
- `check_stale_dags` now correctly flags active DAGs that have **zero recorded runs** (previously silently skipped).
- Double-space indentation bug in `check_stale_dags` fixed.
- `BigQueryConnector` was returning `has_timestamps = True` for every table (hardcoded). Now queries actual `INFORMATION_SCHEMA.COLUMNS`.
- `SnowflakeConnector` was silently connecting with empty string credentials. Now validates and returns early with a log error.
- `SnowflakeConnector` correlated subquery replaced with a CTE, which is supported by Snowflake's `INFORMATION_SCHEMA`.
- `affected_resources` in warehouse rules could contain `None` when `tablename` was absent. Now falls back to `"<unknown>"`.
- `renderer.render_json()` raised `TypeError` when `Task.sla` (`timedelta`) was serialized. Added `_json_default` handler.
- `test_cli_init` was failing if a `pipelineprobe.yml` already existed in the project root. Test now uses a temporary directory.
- All bare `print()` error statements replaced with `logging.getLogger(__name__)` across all modules.
- PostgreSQL connector now uses `try/finally` to guarantee `conn.close()` is called even on errors.

---

## 0.1.0 — 2026-03-15

### Added
- **Phase 0** — Project skeleton, `pyproject.toml`, CI workflow (ruff + pytest), CLI entry point.
- **Phase 1 — MVP connectors:**
  - `AirflowConnector` — fetches DAGs, DAG runs, and task configurations via the Airflow REST API.
  - `DbtConnector` — reads `manifest.json` and `run_results.json`; counts tests per model.
  - `PostgresConnector` — queries `pg_stat_user_tables` and `information_schema.columns`.
- **Phase 1 — Rules Engine:**
  - `check_missing_retries` — warns on tasks with no retry configuration.
  - `check_missing_slas` — informs on tasks with no SLA.
  - `check_high_failure_rate` — critical alert for DAGs with >20% failure rate over ≥5 runs.
  - `check_stale_dags` — warns on active DAGs with no successful run in 7+ days.
  - `check_missing_tests` — warns on dbt models with zero tests.
  - `check_failing_models` — critical alert for dbt models that failed their last run.
  - `check_large_tables` — warns on tables with >10M rows.
  - `check_missing_timestamps` — warns on tables >1M rows without `created_at`/`updated_at`.
- **Phase 1 — Report Renderer** — Jinja2 HTML template; JSON output via `model_dump()`.
- **Phase 2 — DX & CI:**
  - `pipelineprobe init` command generating a default `pipelineprobe.yml`.
  - `--fail-on-critical` and `--format` CLI overrides.
  - `examples/github-actions/pipelineprobe.yml` GitHub Actions workflow.
  - `docs/ci-integration.md`.
  - `.gitignore` with standard Python exclusions.
- **Phase 3 — Extended Integrations:**
  - `BigQueryConnector`.
  - `SnowflakeConnector`.
  - `pipelineprobe doctor` command for connectivity validation.
  - `pipelineprobe diff` command for regression detection between two JSON reports.

---

[Unreleased]: https://github.com/willowvibe/pipelineprobe/compare/v0.4.0...HEAD
[0.4.0]: https://github.com/willowvibe/pipelineprobe/releases/tag/v0.4.0
[0.3.2]: https://github.com/willowvibe/pipelineprobe/releases/tag/v0.3.2
[0.3.1]: https://github.com/willowvibe/pipelineprobe/releases/tag/v0.3.1
[0.3.0]: https://github.com/willowvibe/pipelineprobe/releases/tag/v0.3.0
