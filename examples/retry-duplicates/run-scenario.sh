#!/usr/bin/env bash
set -euo pipefail

EVIDENCE_DIR="${EVIDENCE_DIR:-/app/retry-duplicates/evidence}"
REPORT_DIR="${REPORT_DIR:-/tmp/retry-duplicates-reports}"
AIRFLOW_URL="${AIRFLOW_URL:-http://airflow:8080}"
AIRFLOW_USER="${AIRFLOW_USER:-admin}"
AIRFLOW_PASSWORD="${AIRFLOW_PASSWORD:-admin}"
PIPELINEPROBE_CONFIG="${PIPELINEPROBE_CONFIG:-/app/retry-duplicates/pipelineprobe.yml}"
WAREHOUSE_DSN="${WAREHOUSE_DSN:-postgresql://airflow:airflow@postgres:5432/warehouse}"
AIRFLOW_WAIT_TIMEOUT="${AIRFLOW_WAIT_TIMEOUT:-300}"
AIRFLOW_RUN_TIMEOUT="${AIRFLOW_RUN_TIMEOUT:-240}"
LOGICAL_DATE="2026-12-19T00:00:00+00:00"
PARTITION_DATE="2026-12-19"
RUN_ID="retry_duplicates_2026_12_19"
QUERY_RESULTS="/tmp/warehouse-query-results.json"
RUN_RESULTS="/tmp/airflow-run-results.json"

if ! mkdir -p "$EVIDENCE_DIR" "$REPORT_DIR" 2>/dev/null \
    || ! PROBE_FILE="$(mktemp "$EVIDENCE_DIR/.write-probe.XXXXXX" 2>/dev/null)"; then
    echo "ERROR: cannot write to ${EVIDENCE_DIR} as uid $(id -u)." >&2
    exit 1
fi
rm -f "$PROBE_FILE"

echo "==> Waiting for Airflow at ${AIRFLOW_URL} (timeout ${AIRFLOW_WAIT_TIMEOUT}s)..."
python3 - "$AIRFLOW_URL" "$AIRFLOW_USER" "$AIRFLOW_PASSWORD" "$AIRFLOW_WAIT_TIMEOUT" <<'PY'
import json
import sys
import time
import urllib.error
import urllib.request

base_url = sys.argv[1].rstrip("/")
username, password = sys.argv[2], sys.argv[3]
timeout = float(sys.argv[4])

EXPECTED_DAGS = ["orders_daily", "orders_daily_fixed"]


def fetch_token():
    payload = json.dumps({"username": username, "password": password}).encode()
    request = urllib.request.Request(
        f"{base_url}/auth/token",
        data=payload,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        body = json.loads(response.read().decode())
    token = body.get("access_token")
    if not token:
        raise RuntimeError("/auth/token returned no access_token")
    return token


token = None


def registered_dag_ids():
    request = urllib.request.Request(
        f"{base_url}/api/v2/dags?limit=100",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        body = json.loads(response.read().decode())
    return {dag["dag_id"] for dag in body.get("dags", [])}


deadline = time.time() + timeout
last_progress = 0.0

while time.time() < deadline:
    try:
        with urllib.request.urlopen(
            f"{base_url}/api/v2/monitor/health", timeout=5
        ) as response:
            if response.status != 200:
                raise RuntimeError(f"HTTP {response.status}")
    except Exception as exc:
        if time.time() - last_progress >= 10:
            print(f"    Airflow is not healthy yet ({exc}); retrying...", flush=True)
            last_progress = time.time()
        time.sleep(3)
        continue

    if token is None:
        try:
            token = fetch_token()
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                print(
                    f"ERROR: Airflow rejected the API credentials (HTTP {exc.code}).",
                    file=sys.stderr,
                )
                raise SystemExit(1)
            if time.time() - last_progress >= 10:
                print(
                    f"    Airflow auth is not ready yet (HTTP {exc.code}); retrying...",
                    flush=True,
                )
                last_progress = time.time()
            time.sleep(3)
            continue
        except Exception as exc:
            if time.time() - last_progress >= 10:
                print(
                    f"    Airflow auth is not ready yet ({exc}); retrying...",
                    flush=True,
                )
                last_progress = time.time()
            time.sleep(3)
            continue

    try:
        dag_ids = registered_dag_ids()
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            print(
                f"ERROR: Airflow rejected the API credentials (HTTP {exc.code}).",
                file=sys.stderr,
            )
            raise SystemExit(1)
        if time.time() - last_progress >= 10:
            print(
                f"    Airflow API is not ready yet (HTTP {exc.code}); retrying...",
                flush=True,
            )
            last_progress = time.time()
        time.sleep(3)
        continue
    except Exception as exc:
        if time.time() - last_progress >= 10:
            print(
                f"    Airflow API is not ready yet ({exc}); retrying...",
                flush=True,
            )
            last_progress = time.time()
        time.sleep(3)
        continue

    missing = [dag_id for dag_id in EXPECTED_DAGS if dag_id not in dag_ids]
    if not missing:
        print(
            "    Airflow is healthy and both retry-duplicates DAGs are registered.",
            flush=True,
        )
        raise SystemExit(0)

    if time.time() - last_progress >= 10:
        print(f"    Waiting for DAGs to be parsed: {', '.join(missing)}", flush=True)
        last_progress = time.time()
    time.sleep(3)

print(
    f"ERROR: timed out after {timeout:.0f}s waiting for Airflow at {base_url}.",
    file=sys.stderr,
)
raise SystemExit(1)
PY

echo "==> Triggering DAGs and capturing task evidence..."
python3 - "$AIRFLOW_URL" "$AIRFLOW_USER" "$AIRFLOW_PASSWORD" \
    "$LOGICAL_DATE" "$RUN_ID" "$EVIDENCE_DIR" "$AIRFLOW_RUN_TIMEOUT" "$RUN_RESULTS" <<'PY'
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

base_url = sys.argv[1].rstrip("/")
username, password = sys.argv[2], sys.argv[3]
logical_date, run_id = sys.argv[4], sys.argv[5]
evidence_dir = Path(sys.argv[6])
timeout = float(sys.argv[7])
run_results_path = Path(sys.argv[8])

DAGS = ["orders_daily", "orders_daily_fixed"]
TASK_ID = "load_orders"


def fetch_token():
    payload = json.dumps({"username": username, "password": password}).encode()
    req = urllib.request.Request(
        f"{base_url}/auth/token",
        data=payload,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as response:
        body = json.loads(response.read().decode())
    token = body.get("access_token")
    if not token:
        raise RuntimeError("/auth/token returned no access_token")
    return token


token = fetch_token()
headers = {
    "Authorization": f"Bearer {token}",
    "Accept": "application/json",
    "Content-Type": "application/json",
}
log_headers = {
    "Authorization": f"Bearer {token}",
    "Accept": "application/json",
}


def request(method, path, payload=None, request_headers=None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        base_url + path,
        data=data,
        headers=request_headers or headers,
        method=method,
    )
    with urllib.request.urlopen(req, timeout=30) as response:
        return response.status, response.read().decode("utf-8", errors="replace")


def request_json(method, path, payload=None):
    _, body = request(method, path, payload)
    return json.loads(body or "{}")


def render_log(raw_body):
    try:
        parsed = json.loads(raw_body)
    except json.JSONDecodeError:
        return raw_body

    content = parsed.get("content") if isinstance(parsed, dict) else parsed
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        lines = []
        for entry in content:
            if isinstance(entry, str):
                lines.append(entry)
            elif isinstance(entry, dict):
                timestamp = entry.get("timestamp", "")
                level = str(entry.get("level", "INFO")).upper()
                event = entry.get("event")
                if event is None:
                    event = (
                        entry.get("message")
                        or entry.get("msg")
                        or entry.get("content")
                        or ""
                    )
                prefix = f"[{timestamp}] " if timestamp else ""
                lines.append(f"{prefix}{level} - {event}")
                # Airflow 3 puts the exception in a structured error_detail list.
                for detail in entry.get("error_detail") or []:
                    if isinstance(detail, dict) and detail.get("exc_type"):
                        lines.append(
                            f"    {detail['exc_type']}: {detail.get('exc_value', '')}"
                        )
                for key in (
                    "exc_info",
                    "exception",
                    "stack_trace",
                    "stacktrace",
                    "traceback",
                    "error",
                ):
                    extra = entry.get(key)
                    if extra:
                        lines.append(str(extra))
            else:
                lines.append(str(entry))
        return "\n".join(lines) + ("\n" if lines else "")
    if isinstance(parsed, dict):
        return json.dumps(parsed, indent=2) + "\n"
    return raw_body


for dag_id in DAGS:
    try:
        request_json("PATCH", f"/api/v2/dags/{dag_id}", {"is_paused": False})
    except urllib.error.HTTPError as exc:
        if exc.code not in (404, 409):
            raise
    payload = {
        "dag_run_id": run_id,
        "logical_date": logical_date,
        "conf": {},
    }
    try:
        request_json("POST", f"/api/v2/dags/{dag_id}/dagRuns", payload)
        print(f"    triggered {dag_id}/{run_id}", flush=True)
    except urllib.error.HTTPError as exc:
        if exc.code != 409:
            raise
        try:
            request_json("GET", f"/api/v2/dags/{dag_id}/dagRuns/{run_id}")
        except urllib.error.HTTPError as get_exc:
            if get_exc.code == 404:
                print(
                    f"ERROR: could not create {dag_id}/{run_id}: HTTP 409 "
                    "but the run id does not exist.",
                    file=sys.stderr,
                )
                raise SystemExit(1)
            raise
        print(f"    {dag_id}/{run_id} already exists; reusing it.", flush=True)

print("==> Waiting for both DAG runs to succeed...")
pending = list(DAGS)
run_states = {}
deadline = time.time() + timeout
last_progress = 0.0

while pending and time.time() < deadline:
    still_pending = []
    for dag_id in pending:
        try:
            body = request_json(
                "GET", f"/api/v2/dags/{dag_id}/dagRuns/{run_id}"
            )
        except Exception as exc:
            print(
                f"    WARNING: could not read {dag_id}/{run_id}: {exc}",
                file=sys.stderr,
            )
            still_pending.append(dag_id)
            continue
        state = body.get("state", "unknown")
        if state in ("success", "failed"):
            run_states[dag_id] = state
        else:
            still_pending.append(dag_id)
    pending = still_pending
    if pending:
        if time.time() - last_progress >= 15:
            print(
                f"    {len(pending)} run(s) still in progress...", flush=True
            )
            last_progress = time.time()
        time.sleep(3)

if pending:
    print(
        f"ERROR: timed out after {timeout:.0f}s waiting for DAG runs: "
        + ", ".join(pending),
        file=sys.stderr,
    )
    raise SystemExit(1)

for dag_id in DAGS:
    if run_states.get(dag_id) != "success":
        print(
            f"ERROR: {dag_id}/{run_id} ended in state "
            f"{run_states.get(dag_id)!r}, expected 'success'.",
            file=sys.stderr,
        )
        raise SystemExit(1)

print(
    "    Run states: "
    + ", ".join(f"{dag_id}={run_states[dag_id]}" for dag_id in DAGS),
    flush=True,
)

task_tries = {}
task_states = {}

for dag_id in DAGS:
    _, ti_body = request(
        "GET",
        f"/api/v2/dags/{dag_id}/dagRuns/{run_id}/taskInstances/{TASK_ID}",
    )
    ti = json.loads(ti_body)
    (evidence_dir / f"task_instance_{dag_id}.json").write_text(
        json.dumps(ti, indent=2) + "\n", encoding="utf-8"
    )
    task_tries[dag_id] = int(ti.get("try_number", 0))
    task_states[dag_id] = ti.get("state")
    print(
        f"    {dag_id}/{TASK_ID}: state={task_states[dag_id]} "
        f"tries={task_tries[dag_id]}",
        flush=True,
    )

    for attempt in (1, 2):
        _, raw_body = request(
            "GET",
            f"/api/v2/dags/{dag_id}/dagRuns/{run_id}/taskInstances/"
            f"{TASK_ID}/logs/{attempt}?full_content=true",
            request_headers=log_headers,
        )
        log_text = render_log(raw_body)
        log_path = evidence_dir / f"log_{dag_id}_try{attempt}.txt"
        log_path.write_text(log_text, encoding="utf-8")
        print(f"    saved {log_path.name}", flush=True)

run_results_path.write_text(
    json.dumps(
        {
            "run_states": run_states,
            "task_states": task_states,
            "task_tries": task_tries,
        },
        indent=2,
    )
    + "\n",
    encoding="utf-8",
)
PY

echo "==> Querying warehouse for duplicate order_id rows..."
python3 - "$WAREHOUSE_DSN" "$EVIDENCE_DIR" "$PARTITION_DATE" "$QUERY_RESULTS" <<'PY'
import json
import sys
from pathlib import Path

import psycopg2

dsn = sys.argv[1]
evidence_dir = Path(sys.argv[2])
partition = sys.argv[3]
query_results_path = Path(sys.argv[4])

SUMMARY_SQL = """
SELECT COUNT(*) AS rows,
       COUNT(DISTINCT order_id) AS distinct_order_ids
FROM {table}
WHERE order_date = DATE '{partition}'
"""

DUPLICATE_SQL = """
SELECT order_id, COUNT(*) AS row_count
FROM {table}
WHERE order_date = DATE '{partition}'
GROUP BY order_id
HAVING COUNT(*) > 1
ORDER BY order_id
"""


def format_table(columns, rows):
    widths = []
    for index, column in enumerate(columns):
        values = [len(str(row[index])) for row in rows] or [0]
        widths.append(max(len(str(column)), max(values)))
    lines = [
        " | ".join(str(column).ljust(widths[index]) for index, column in enumerate(columns)),
        "-+-".join("-" * width for width in widths),
    ]
    for row in rows:
        lines.append(
            " | ".join(
                str(row[index]).ljust(widths[index])
                for index in range(len(columns))
            )
        )
    if not rows:
        lines.append("(0 rows)")
    return "\n".join(lines)


def fetch(cursor, sql, params):
    cursor.execute(sql, params)
    columns = [description[0] for description in cursor.description]
    return columns, cursor.fetchall()


def duplicate_report(label, table):
    summary_sql = SUMMARY_SQL.format(table=table, partition=partition)
    duplicate_sql = DUPLICATE_SQL.format(table=table, partition=partition)
    columns, rows = fetch(cursor, summary_sql, None)
    count_table = format_table(columns, rows)
    dup_columns, dup_rows = fetch(cursor, duplicate_sql, None)
    duplicate_table = format_table(dup_columns, dup_rows)
    text = (
        f"Duplicate check for {table}, partition {partition}\n"
        f"{'=' * 58}\n"
        "Synthetic demo data.\n\n"
        "Query 1: row count vs distinct order_id\n"
        f"{summary_sql.strip()}\n\n"
        "Result:\n"
        f"{count_table}\n\n"
        "Query 2: duplicated order_id values\n"
        f"{duplicate_sql.strip()}\n\n"
        "Result:\n"
        f"{duplicate_table}\n"
    )
    (evidence_dir / f"duplicates_{label}.txt").write_text(
        text, encoding="utf-8"
    )
    return int(rows[0][0]), int(rows[0][1]), [int(row[0]) for row in dup_rows]


conn = psycopg2.connect(dsn)
try:
    with conn.cursor() as cursor:
        cursor.execute(
            "SELECT COUNT(*) FROM raw.orders WHERE order_date = DATE %s",
            (partition,),
        )
        source_rows = int(cursor.fetchone()[0])
        buggy_rows, buggy_distinct, buggy_duplicates = duplicate_report(
            "buggy", "analytics.daily_orders"
        )
        fixed_rows, fixed_distinct, fixed_duplicates = duplicate_report(
            "fixed", "analytics.daily_orders_fixed"
        )
finally:
    conn.close()

query_results_path.write_text(
    json.dumps(
        {
            "source_rows": source_rows,
            "buggy_rows": buggy_rows,
            "buggy_distinct": buggy_distinct,
            "buggy_duplicated_order_ids": buggy_duplicates,
            "fixed_rows": fixed_rows,
            "fixed_distinct": fixed_distinct,
            "fixed_duplicated_order_ids": fixed_duplicates,
        },
        indent=2,
    )
    + "\n",
    encoding="utf-8",
)
print(
    f"    source={source_rows} buggy={buggy_rows} rows/{buggy_distinct} distinct "
    f"fixed={fixed_rows} rows/{fixed_distinct} distinct "
    f"duplicated_ids={len(buggy_duplicates)}",
    flush=True,
)
PY

echo "==> Running PipelineProbe audit..."
pipelineprobe audit --config "$PIPELINEPROBE_CONFIG" --format both

cp "$REPORT_DIR/report.json" "$EVIDENCE_DIR/report.json"
cp "$REPORT_DIR/pipelineprobe-report.html" "$EVIDENCE_DIR/pipelineprobe-report.html"

echo "==> Writing evidence/summary.json..."
python3 - "$EVIDENCE_DIR" "$QUERY_RESULTS" "$RUN_RESULTS" "$RUN_ID" "$LOGICAL_DATE" <<'PY'
import json
import sys
from pathlib import Path

evidence_dir = Path(sys.argv[1])
query = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
airflow = json.loads(Path(sys.argv[3]).read_text(encoding="utf-8"))
run_id, logical_date = sys.argv[4], sys.argv[5]
report = json.loads((evidence_dir / "report.json").read_text(encoding="utf-8"))
pp_summary = report.get("summary", {})

duplicated_order_ids = query["buggy_duplicated_order_ids"]
summary = {
    "source_rows": query["source_rows"],
    "buggy_rows": query["buggy_rows"],
    "buggy_distinct": query["buggy_distinct"],
    "fixed_rows": query["fixed_rows"],
    "fixed_distinct": query["fixed_distinct"],
    "duplicated_ids": len(duplicated_order_ids),
    "duplicated_order_ids": duplicated_order_ids,
    "task_tries": airflow["task_tries"],
    "final_states": airflow["run_states"],
    "task_states": airflow["task_states"],
    "dag_run_id": run_id,
    "logical_date": logical_date,
    "partition_date": "2026-12-19",
    "pipelineprobe": {
        "score": pp_summary.get("score"),
        "critical_count": pp_summary.get("critical_count"),
        "warning_count": pp_summary.get("warning_count"),
        "info_count": pp_summary.get("info_count"),
        "total_issues": pp_summary.get("total_issues"),
        "dag_count": pp_summary.get("dag_count"),
    },
}

(evidence_dir / "summary.json").write_text(
    json.dumps(summary, indent=2) + "\n", encoding="utf-8"
)

errors = []
if summary["buggy_rows"] != 2 * summary["source_rows"]:
    errors.append(
        f"buggy_rows ({summary['buggy_rows']}) != 2 x source_rows "
        f"({summary['source_rows']})"
    )
if summary["buggy_distinct"] != summary["source_rows"]:
    errors.append(
        f"buggy_distinct ({summary['buggy_distinct']}) != source_rows "
        f"({summary['source_rows']})"
    )
if summary["fixed_rows"] != summary["source_rows"]:
    errors.append(
        f"fixed_rows ({summary['fixed_rows']}) != source_rows "
        f"({summary['source_rows']})"
    )
if summary["fixed_distinct"] != summary["source_rows"]:
    errors.append(
        f"fixed_distinct ({summary['fixed_distinct']}) != source_rows "
        f"({summary['source_rows']})"
    )
for dag_id in ("orders_daily", "orders_daily_fixed"):
    if summary["task_tries"].get(dag_id) != 2:
        errors.append(
            f"{dag_id} tries ({summary['task_tries'].get(dag_id)}) != 2"
        )
    if summary["final_states"].get(dag_id) != "success":
        errors.append(
            f"{dag_id} final state ({summary['final_states'].get(dag_id)}) "
            "!= success"
        )
    if summary["task_states"].get(dag_id) != "success":
        errors.append(
            f"{dag_id} task state ({summary['task_states'].get(dag_id)}) "
            "!= success"
        )

if errors:
    for error in errors:
        print(f"ERROR: {error}", file=sys.stderr)
    raise SystemExit(1)

print(
    f"    source={summary['source_rows']} buggy={summary['buggy_rows']}/"
    f"{summary['buggy_distinct']} distinct fixed={summary['fixed_rows']}/"
    f"{summary['fixed_distinct']} distinct duplicated_ids="
    f"{summary['duplicated_ids']} pipelineprobe={summary['pipelineprobe']['score']}/100",
    flush=True,
)
PY

rm -f "$QUERY_RESULTS" "$RUN_RESULTS"

echo "==> Scenario complete. Evidence written to ${EVIDENCE_DIR}."
