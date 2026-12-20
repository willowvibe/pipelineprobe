# Sample Airflow DAG diagnostic: green run, doubled rows

> **Demo on synthetic data. Not a client engagement.**

DAG `orders_daily` · task `load_orders` · logical date 2026-12-19 · Confidence: High

## Summary

DAG `orders_daily`, task `load_orders` shows **success** for 2026-12-19, but the target partition in
`analytics.daily_orders` holds **48 rows for 24 distinct orders**. The source table has 24 orders for that
date. The run is green and the data is wrong.

## Impact

- Every order in the 2026-12-19 partition is counted twice, so revenue and order counts for that day are doubled.
- Any downstream report or model reading this partition is wrong, and nothing alerts because the run succeeded.
- It repeats whenever a retry follows a committed write, so it will happen again on the next transient failure.

## Evidence

Try 1: inserts 24 rows, then fails.

```text
Starting attempt 1 of 2
Inserted 24 rows into analytics.daily_orders for 2026-12-19
Publishing load stats for 2026-12-19 (attempt 1)...
ERROR - Task failed with exception
TimeoutError: Timed out publishing load stats after 30s
Marking task as UP_FOR_RETRY. dag_id=orders_daily, task_id=load_orders
```

Try 2: inserts the same 24 rows again, succeeds.

```text
Starting attempt 2 of 2
Inserted 24 rows into analytics.daily_orders for 2026-12-19
Load stats published for 2026-12-19 on attempt 2
Marking task as SUCCESS. dag_id=orders_daily, task_id=load_orders
```

Duplicate check on the partition:

```text
SELECT COUNT(*) AS rows,
       COUNT(DISTINCT order_id) AS distinct_order_ids
FROM analytics.daily_orders
WHERE order_date = DATE '2026-12-19'

rows | distinct_order_ids
-----+-------------------
48   | 24
```

A second query grouping by `order_id` returns all 24 ids (101 to 124) with a count of 2.

PipelineProbe audited both demo DAGs and scored them **100 with 0 issues**, because every run ended in
success. That is why a diagnosis looks at task tries and the data itself, not only run state.

## Likely cause

A non-idempotent append was committed before a later step in the same task failed. `load_orders` inserts the
day's orders with autocommit on, then publishes load stats in the same task. When the publish timed out,
Airflow retried the whole task, and the insert ran again on top of the rows already committed.

**Confidence: High.** The two tries, the repeated insert and the 48/24 row counts all line up.

## Recommended fix

Make the partition load idempotent: delete and insert in one transaction, so a retry replaces the partition
instead of adding to it.

```sql
BEGIN;
DELETE FROM analytics.daily_orders WHERE order_date = DATE '2026-12-19';
INSERT INTO analytics.daily_orders (order_id, order_date, customer_id, amount)
SELECT order_id, order_date, customer_id, amount
FROM raw.orders
WHERE order_date = DATE '2026-12-19';
COMMIT;
```

Alternatively, MERGE or upsert on `order_id`. Also move the stats publish into its own downstream task, so a
publish failure does not rerun the load.

## Verification

Run the same logical date twice in staging and check that rows equal distinct order ids. The demo's fixed
DAG, `orders_daily_fixed`, was run with the same forced failure on try 1:

| DAG | Tries | Rows | Distinct orders |
|---|---|---|---|
| `orders_daily` | 2 | 48 | 24 |
| `orders_daily_fixed` | 2 | 24 | 24 |

Then add a uniqueness test on `order_id` per partition (a dbt `unique` test, or a SQL check) so a repeat
fails loudly instead of passing silently.

## Ruled out

- **Duplicates in the source.** `raw.orders` has a primary key on `order_id` (see `init-warehouse.sql`), and holds 24 rows for the date.
- **A double trigger.** There is one DAG run id (`retry_duplicates_2026_12_19`) with two tries of one task, as the task instance JSON shows (`try_number` 2).

---

[Reproduce it](https://github.com/willowvibe/pipelineprobe/tree/main/examples/retry-duplicates) ·
[PipelineProbe landing page](https://willowvibe.github.io/pipelineprobe/)
