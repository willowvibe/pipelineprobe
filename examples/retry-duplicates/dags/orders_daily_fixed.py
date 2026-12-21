"""Synthetic fixed DAG: delete-and-insert the partition in one transaction."""

from datetime import datetime, timedelta

from airflow.providers.postgres.hooks.postgres import PostgresHook
from airflow.providers.standard.operators.python import PythonOperator
from airflow.sdk import DAG


def _publish_load_stats(ds: str, try_number: int) -> None:
    if try_number == 1:
        print(f"Publishing load stats for {ds} (attempt {try_number})...")
        raise TimeoutError("Timed out publishing load stats after 30s")
    print(f"Load stats published for {ds} on attempt {try_number}")


def _load_orders(**context) -> None:
    ds = context["ds"]
    try_number = context["ti"].try_number
    hook = PostgresHook(postgres_conn_id="warehouse")
    conn = hook.get_conn()
    try:
        conn.autocommit = False
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM analytics.daily_orders_fixed WHERE order_date = %s",
                (ds,),
            )
            deleted = cur.rowcount
            cur.execute(
                """
                INSERT INTO analytics.daily_orders_fixed (order_id, order_date, customer_id, amount)
                SELECT order_id, order_date, customer_id, amount
                FROM raw.orders
                WHERE order_date = %s
                """,
                (ds,),
            )
            inserted = cur.rowcount
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    print(
        f"Deleted {deleted} rows and inserted {inserted} rows into "
        f"analytics.daily_orders_fixed for {ds}"
    )
    _publish_load_stats(ds, try_number)


with DAG(
    dag_id="orders_daily_fixed",
    start_date=datetime(2024, 1, 1),
    schedule=None,
    catchup=False,
    is_paused_upon_creation=False,
    tags=["retry-duplicates"],
) as dag:
    PythonOperator(
        task_id="load_orders",
        python_callable=_load_orders,
        retries=1,
        retry_delay=timedelta(seconds=5),
    )
