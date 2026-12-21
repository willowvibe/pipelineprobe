# retry-duplicates: a green Airflow run with doubled rows

> **Demo on synthetic data. Not a client engagement.** Everything here comes from a local
> Docker stack with generated orders. It exists to show what a one-DAG diagnostic looks like.

## What it shows

DAG `orders_daily` has one task, `load_orders`, with `retries=1`.

- **Try 1** inserts the day's 24 orders into `analytics.daily_orders` (autocommit, so the rows are committed),
  then fails while publishing load stats (`TimeoutError`).
- **Try 2** is the Airflow retry. It runs the whole task again, appends the same 24 orders and succeeds.

The run ends `success`, but the 2026-12-19 partition holds 48 rows for 24 distinct orders.

`orders_daily_fixed` has the same forced failure on try 1, but deletes and inserts the partition in one
transaction, so the retry replaces the rows instead of adding to them.

A sample report written from this evidence: [`sample-report.md`](sample-report.md), also published as
`site/diagnostic-sample/index.html`.

## Run it

```bash
cd examples/retry-duplicates
docker compose up --build --exit-code-from runner
docker compose down -v
```

The stack runs Apache Airflow 3.4 (REST API v2) on host port 8081 (<http://localhost:8081>, user `admin`,
password `admin`, local demo credentials only) while it is up. The `runner` service triggers both DAGs
through the Airflow 3 REST API v2, waits for them, runs the duplicate checks and PipelineProbe, and writes
everything to `evidence/`.

## Evidence files

| File | What it is |
|---|---|
| `evidence/summary.json` | Row counts, task tries, final states and the PipelineProbe score for both DAGs |
| `evidence/log_orders_daily_try1.txt`, `..._try2.txt` | Airflow task logs for each try of the buggy DAG |
| `evidence/log_orders_daily_fixed_try1.txt`, `..._try2.txt` | The same for the fixed DAG |
| `evidence/duplicates_buggy.txt` | Duplicate-check queries and results for `analytics.daily_orders` |
| `evidence/duplicates_fixed.txt` | The same checks for `analytics.daily_orders_fixed` |
| `evidence/task_instance_orders_daily.json`, `..._fixed.json` | Task instance from the Airflow API (one dag run id, `try_number` 2) |
| `evidence/report.json`, `evidence/pipelineprobe-report.html` | PipelineProbe audit of both DAGs |

## Results (from `evidence/summary.json`)

| DAG | Task tries | Final state | Rows | Distinct orders |
|---|---|---|---|---|
| `orders_daily` | 2 | success | 48 | 24 |
| `orders_daily_fixed` | 2 | success | 24 | 24 |

The source table `raw.orders` has 24 orders for the date. All 24 order ids (101 to 124) appear twice in
the buggy table. PipelineProbe scored the two DAGs **100 with 0 issues**: every run ended in success, so a
run-level audit sees nothing wrong. Finding this takes a look at task tries and the data itself.

## Files

- `dags/orders_daily_buggy.py`, `dags/orders_daily_fixed.py`: the two DAGs
- `init-warehouse.sql`: synthetic `raw.orders` (primary key on `order_id`) and the target tables
- `docker-compose.yml`, `run-scenario.sh`, `pipelineprobe.yml`: the stack and the scenario runner
