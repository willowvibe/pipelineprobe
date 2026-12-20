# PipelineProbe

A read-only audit of Airflow, dbt and your warehouse that produces one prioritized report in one command.

Built and maintained by [WillowVibe](https://www.willowvibe.com). Want an expert to run the audit and fix what it finds? See our [pipeline health audit](https://www.willowvibe.com/services/data-pipelines).

[![CI](https://github.com/willowvibe/pipelineprobe/actions/workflows/ci.yml/badge.svg)](https://github.com/willowvibe/pipelineprobe/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/pipelineprobe)](https://pypi.org/project/pipelineprobe/)
[![GitHub release](https://img.shields.io/github/v/release/willowvibe/pipelineprobe)](https://github.com/willowvibe/pipelineprobe/releases)
[![Live demo](https://img.shields.io/badge/demo-live-brightgreen)](https://willowvibe.github.io/pipelineprobe/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/)

[![PipelineProbe demo](https://raw.githubusercontent.com/willowvibe/pipelineprobe/main/docs/assets/pipelineprobe-demo.gif)](https://willowvibe.github.io/pipelineprobe/#demo)

A narrated demo (the GIF above is a short preview) on synthetic sample data from the bundled quickstart stack. No client or production data.

[Watch the full narrated demo →](https://willowvibe.github.io/pipelineprobe/#demo)

## How a diagnosis works (demo on synthetic data)

An Airflow task passed on its second try but the partition holds 48 rows for 24 orders; PipelineProbe scored it 100/100, and the diagnosis found the non-idempotent retry.

[![PipelineProbe diagnostic demo on synthetic data](https://raw.githubusercontent.com/willowvibe/pipelineprobe/main/docs/assets/pipelineprobe-diagnostic-demo.gif)](https://willowvibe.github.io/pipelineprobe/diagnostic-sample/#demo)

Reproduce the scenario: [examples/retry-duplicates](https://github.com/willowvibe/pipelineprobe/tree/main/examples/retry-duplicates).

## What it does

| Area | What it checks |
|---|---|
| **Airflow** (2.x and 3.x) | DAG failure rates, tasks with no retries, stale DAGs |
| **dbt** | Models with zero tests, models whose last run failed, models with no description |
| **Warehouse** | Postgres: very large tables, tables missing `created_at` / `updated_at`. BigQuery / Snowflake: opt-in cost insights |
| **Report** | 0–100 health score, critical / warning / info counts, severity filter, HTML + JSON |

PipelineProbe makes no SLA findings: Airflow 2.7.1 does not expose task SLA configuration through its API, and Airflow 3 removed task SLAs, so the audit deliberately makes no such claim.

Airflow 2 is read through `/api/v1` with basic auth. Airflow 3 (including Cloud Composer 3, MWAA and Astro on Airflow 3) is read through `/api/v2`: PipelineProbe logs in at `POST /auth/token` with the configured username and password, or uses a pre-issued token from `orchestrator.api_key`. The API version is detected automatically; set `orchestrator.api_version` to `v1` or `v2` to skip detection.

## Install

```bash
pip install pipelineprobe
```

Or install it with [pipx](https://pipx.pypa.io/) so the CLI keeps its own environment:

```bash
pipx install pipelineprobe
```

The base install covers Airflow, dbt and Postgres. BigQuery and Snowflake need the optional `cloud` extra:

```bash
pip install "pipelineprobe[cloud]"
```

Python 3.11 or newer is required. Every release also publishes a wheel and sdist on the [releases page](https://github.com/willowvibe/pipelineprobe/releases).

## Quickstart

The bundled Docker stack runs a real audit against a local Airflow + dbt + Postgres setup. No cloud accounts or existing pipelines are needed.

```bash
cd examples/quickstart
docker compose up --build
```

The first run takes roughly 5–10 minutes (image pulls, build and Airflow startup). The stack runs 8 demo DAGs, and the audit writes real HTML and JSON reports to `examples/quickstart/reports/`. See [examples/quickstart/README.md](https://github.com/willowvibe/pipelineprobe/blob/main/examples/quickstart/README.md) for prerequisites, credentials and cleanup.

## What the report shows

![PipelineProbe HTML report](https://raw.githubusercontent.com/willowvibe/pipelineprobe/main/docs/report-screenshot.png)

- The sample audit scores **30/100** with **2 critical** issues and **5 warnings**.
- Top actions are ordered by severity; each names the exact resource and the recommended fix.
- The severity filter narrows the findings to all, critical, warning or info.

The same report is live at [willowvibe.github.io/pipelineprobe/report](https://willowvibe.github.io/pipelineprobe/report/); its source is [site/report/index.html](https://github.com/willowvibe/pipelineprobe/blob/main/site/report/index.html).

## CI gate and diff

Both commands read `pipelineprobe.yml` from the current directory; `pipelineprobe init` writes a starter file there.

Gate a build on critical findings:

```bash
pipelineprobe audit --fail-on-critical 1
```

This exits non-zero when the critical issue count exceeds the threshold. Use `--fail-on-critical 0` to fail on any critical issue.

Detect regressions between two JSON reports:

```bash
pipelineprobe diff baseline.json report.json
```

`diff` exits `1` on regressions. See [docs/ci-integration.md](https://github.com/willowvibe/pipelineprobe/blob/main/docs/ci-integration.md) for GitHub Actions and GitLab CI examples.

## Who this is for

- Data engineers and team leads inheriting a pipeline they did not build.
- Consultants who need a shareable audit artefact without a week of setup.
- Anyone adding a pipeline health gate to CI.

## Need this run against your stack?

WillowVibe runs one-off PipelineProbe audits: point it at your Airflow, dbt and warehouse, get a prioritized report, and walk through the top actions together. See [willowvibe.com](https://www.willowvibe.com).

## Documentation

| Document | Description |
|---|---|
| [Landing page](https://willowvibe.github.io/pipelineprobe/) | Narrated demo and the clickable sample report |
| [Configuration Reference](https://github.com/willowvibe/pipelineprobe/blob/main/docs/configuration.md) | All YAML fields, environment variables, and rule-level options |
| [CI Integration Guide](https://github.com/willowvibe/pipelineprobe/blob/main/docs/ci-integration.md) | GitHub Actions, GitLab CI, `diff` regression detection |
| [Architecture](https://github.com/willowvibe/pipelineprobe/blob/main/docs/architecture.md) | How connectors, rules, and the renderer fit together |
| [Contributing](https://github.com/willowvibe/pipelineprobe/blob/main/CONTRIBUTING.md) | Development setup, testing, adding rules and connectors |
| [Changelog](https://github.com/willowvibe/pipelineprobe/blob/main/CHANGELOG.md) | Release history |

## Roadmap

- [x] **v0.2.0** — Prefect and Dagster connectors
- [x] **v0.3.0** — Cost insights for BigQuery and Snowflake
- [ ] **v1.0.0** — Data lineage support

## Sample data

The public demo and its report are generated by the bundled quickstart stack. No client or production data is published.

## License

MIT — see [LICENSE](https://github.com/willowvibe/pipelineprobe/blob/main/LICENSE) for details.
