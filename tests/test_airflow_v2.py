"""Airflow connector against fake Airflow 2 (API v1) and Airflow 3 (API v2) servers.

Each fake server is an ``httpx.MockTransport`` that records every request, so
the tests can assert which paths and auth headers the connector sent.
"""

import asyncio
import base64
import json

import httpx
import pytest
from typer.testing import CliRunner

from pipelineprobe import cli
from pipelineprobe.config import AirflowConfig
from pipelineprobe.connectors.airflow import AirflowConnector, detect_api_version

BASE = "http://airflow.test"
TOKEN = "jwt-abc"
BASIC = "Basic " + base64.b64encode(b"u:p").decode()

V2_HEALTH = {
    "metadatabase": {"status": "healthy"},
    "scheduler": {"status": "healthy"},
    "triggerer": {"status": "unhealthy"},
    "dag_processor": {"status": "healthy"},
}

V2_DAGS = {
    "dags": [
        {"dag_id": "live", "is_paused": False, "is_stale": False, "owners": ["data"]},
        {"dag_id": "gone", "is_paused": True, "is_stale": True, "owners": []},
    ],
    "total_entries": 2,
}

V2_RUNS = {
    "dag_runs": [
        # Finished scheduled run: has start_date.
        {
            "dag_run_id": "scheduled__1",
            "state": "failed",
            "logical_date": "2026-12-19T00:00:00Z",
            "run_after": "2026-12-19T00:00:00Z",
            "start_date": "2026-12-19T00:00:05Z",
            "end_date": "2026-12-19T00:10:00Z",
        },
        # Queued manual run: no start_date and a null logical_date (Airflow 3).
        {
            "dag_run_id": "manual__2",
            "state": "queued",
            "logical_date": None,
            "run_after": "2026-12-20T09:00:00Z",
            "start_date": None,
            "end_date": None,
        },
    ],
    "total_entries": 2,
}

# Airflow 3 task payloads: float retries, no sla, no email fields.
V2_TASKS = {
    "tasks": [
        {"task_id": "extract", "retries": 2.0, "owner": "data"},
        {"task_id": "load", "retries": 0.0, "owner": "data"},
    ],
    "total_entries": 2,
}


class FakeAirflow:
    """Routes requests like an Airflow 2 or Airflow 3 webserver would."""

    def __init__(self, major: int, token_status: int = 201):
        self.major = major
        self.token_status = token_status
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if self.major == 3:
            if path == "/api/v2/monitor/health":
                return httpx.Response(200, json=V2_HEALTH)
            if path == "/auth/token" and request.method == "POST":
                body = json.loads(request.content)
                if self.token_status >= 400 or body != {"username": "u", "password": "p"}:
                    return httpx.Response(401, json={"detail": "Invalid credentials"})
                return httpx.Response(self.token_status, json={"access_token": TOKEN})
            if not path.startswith("/api/v2/"):
                return httpx.Response(404, json={"detail": "Not Found"})
            if request.headers.get("authorization") != f"Bearer {TOKEN}":
                return httpx.Response(401, json={"detail": "Not authenticated"})
            if path == "/api/v2/dags":
                return httpx.Response(200, json=V2_DAGS)
            if path.endswith("/dagRuns"):
                return httpx.Response(200, json=V2_RUNS)
            if path.endswith("/tasks"):
                return httpx.Response(200, json=V2_TASKS)
            return httpx.Response(404)

        # Airflow 2: only /api/v1, basic auth.
        if not path.startswith("/api/v1/"):
            return httpx.Response(404, text="<html>Not Found</html>")
        if request.headers.get("authorization") != BASIC:
            return httpx.Response(401)
        if path == "/api/v1/health":
            return httpx.Response(200, json={"metadatabase": {"status": "healthy"}})
        if path == "/api/v1/dags":
            return httpx.Response(
                200, json={"dags": [{"dag_id": "old", "is_active": True, "owners": ["a"]}]}
            )
        if path.endswith("/dagRuns"):
            return httpx.Response(
                200,
                json={
                    "dag_runs": [
                        {
                            "state": "success",
                            "execution_date": "2026-12-19T00:00:00Z",
                            "start_date": None,
                            "end_date": "2026-12-19T00:05:00Z",
                        }
                    ]
                },
            )
        if path.endswith("/tasks"):
            return httpx.Response(
                200, json={"tasks": [{"task_id": "t", "retries": 1, "sla": None, "email": "x@y"}]}
            )
        return httpx.Response(404)

    def paths(self) -> list[str]:
        return [r.url.path for r in self.requests]


class AsyncFakeAirflow(httpx.AsyncBaseTransport):
    def __init__(self, fake: FakeAirflow):
        self.fake = fake

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        await request.aread()
        return self.fake(request)


def _connector(fake: FakeAirflow, **cfg) -> AirflowConnector:
    config = AirflowConfig(base_url=BASE, username="u", password="p", **cfg)
    return AirflowConnector(
        config,
        transport=httpx.MockTransport(fake),
        async_transport=AsyncFakeAirflow(fake),
    )


# ---------------------------------------------------------------------------
# Version detection
# ---------------------------------------------------------------------------


def test_detect_picks_v2_on_airflow3():
    assert detect_api_version(BASE, transport=httpx.MockTransport(FakeAirflow(3))) == "v2"


def test_detect_picks_v1_on_airflow2_404():
    assert detect_api_version(BASE, transport=httpx.MockTransport(FakeAirflow(2))) == "v1"


def test_detect_falls_back_to_v1_on_connection_error():
    def refuse(request):
        raise httpx.ConnectError("refused", request=request)

    assert detect_api_version(BASE, transport=httpx.MockTransport(refuse)) == "v1"


def test_api_version_config_is_validated():
    assert AirflowConfig(api_version="V2").api_version == "v2"
    with pytest.raises(ValueError):
        AirflowConfig(api_version="v3")


# ---------------------------------------------------------------------------
# Airflow 3 / API v2
# ---------------------------------------------------------------------------


def test_v2_logs_in_and_sends_bearer_token():
    fake = FakeAirflow(3)
    conn = _connector(fake)
    assert conn.api_version == "v2"

    dags = conn.get_dags()
    conn.get_dag_runs("live")
    conn.get_tasks("live")

    assert fake.paths() == [
        "/api/v2/monitor/health",
        "/auth/token",
        "/api/v2/dags",
        "/api/v2/dags/live/dagRuns",
        "/api/v2/dags/live/tasks",
    ]
    for req in fake.requests[2:]:
        assert req.headers["authorization"] == f"Bearer {TOKEN}"
    assert fake.requests[3].url.params["order_by"] == "-run_after"
    assert [d.id for d in dags] == ["live", "gone"]


def test_v2_token_endpoint_returning_200_is_accepted():
    conn = _connector(FakeAirflow(3, token_status=200))
    assert [d.id for d in conn.get_dags()] == ["live", "gone"]


def test_v2_api_key_is_used_without_login():
    fake = FakeAirflow(3)
    config = AirflowConfig(base_url=BASE, api_key=TOKEN, api_version="v2")
    conn = AirflowConnector(config, transport=httpx.MockTransport(fake))

    assert len(conn.get_dags()) == 2
    assert fake.paths() == ["/api/v2/dags"]


def test_v2_maps_is_stale_to_inactive():
    dags = {d.id: d for d in _connector(FakeAirflow(3)).get_dags()}
    assert dags["live"].is_active is True
    assert dags["live"].owner == "data"
    assert dags["gone"].is_active is False
    assert dags["gone"].owner is None


def test_v2_runs_fall_back_when_logical_date_is_null():
    runs = _connector(FakeAirflow(3)).get_dag_runs("live")
    assert [r.state for r in runs] == ["failed", "queued"]
    assert runs[0].start_time.isoformat() == "2026-12-19T00:00:05+00:00"
    assert runs[0].end_time is not None
    # Queued run has neither start_date nor logical_date: run_after is used.
    assert runs[1].start_time.isoformat() == "2026-12-20T09:00:00+00:00"
    assert runs[1].end_time is None


def test_v2_tasks_have_unknown_sla_and_int_retries():
    tasks = _connector(FakeAirflow(3)).get_tasks("live")
    assert [(t.task_id, t.retries) for t in tasks] == [("extract", 2), ("load", 0)]
    assert all(t.sla_known is False and t.sla is None for t in tasks)
    assert all(t.has_alerts is False for t in tasks)


def test_v2_fetch_dag_details_end_to_end():
    fake = FakeAirflow(3)
    conn = _connector(fake)
    dags, tasks = asyncio.run(conn.fetch_dag_details(conn.get_dags()))

    assert len(tasks) == 4
    assert all(len(d.recent_runs) == 2 for d in dags)
    detail_reqs = [r for r in fake.requests if r.url.path.startswith("/api/v2/dags/")]
    assert len(detail_reqs) == 4
    assert all(r.headers["authorization"] == f"Bearer {TOKEN}" for r in detail_reqs)


def test_v2_bad_password_returns_empty_results():
    fake = FakeAirflow(3, token_status=401)
    conn = _connector(fake)

    assert conn.get_dags() == []
    assert conn.get_dag_runs("live") == []
    assert asyncio.run(conn.fetch_dag_details([])) == ([], [])
    assert "/api/v2/dags" not in fake.paths()


# ---------------------------------------------------------------------------
# Airflow 2 / API v1 stays as it was
# ---------------------------------------------------------------------------


def test_explicit_v1_never_probes_v2_and_uses_basic_auth():
    fake = FakeAirflow(2)
    conn = _connector(fake, api_version="v1")

    dags = conn.get_dags()
    runs = conn.get_dag_runs("old")
    tasks = conn.get_tasks("old")

    assert fake.paths() == ["/api/v1/dags", "/api/v1/dags/old/dagRuns", "/api/v1/dags/old/tasks"]
    assert all(r.headers["authorization"] == BASIC for r in fake.requests)
    assert fake.requests[1].url.params["order_by"] == "-execution_date"
    assert dags[0].is_active is True
    # start_date null: falls back to execution_date, as before.
    assert runs[0].start_time.isoformat() == "2026-12-19T00:00:00+00:00"
    assert tasks[0].sla_known is True and tasks[0].has_alerts is True


def test_auto_on_airflow2_uses_v1():
    fake = FakeAirflow(2)
    conn = _connector(fake)
    assert conn.api_version == "v1"
    assert [d.id for d in conn.get_dags()] == ["old"]
    assert "/auth/token" not in fake.paths()


# ---------------------------------------------------------------------------
# doctor
# ---------------------------------------------------------------------------


def _write_config(tmp_path, **orch):
    lines = [
        f"  {k}: {json.dumps(v)}" for k, v in {"type": "airflow", "base_url": BASE, **orch}.items()
    ]
    path = tmp_path / "pipelineprobe.yml"
    path.write_text("orchestrator:\n" + "\n".join(lines) + "\n")
    return str(path)


@pytest.fixture
def route_httpx(monkeypatch):
    """Send every httpx.Client the CLI builds to the given fake server."""

    def install(fake):
        real_client = httpx.Client

        def client(*args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(fake)
            return real_client(*args, **kwargs)

        monkeypatch.setattr(httpx, "Client", client)

    return install


def test_doctor_reports_airflow3(tmp_path, route_httpx):
    fake = FakeAirflow(3)
    route_httpx(fake)
    cfg = _write_config(tmp_path, username="u", password="p")

    result = CliRunner().invoke(cli.app, ["doctor", "--config", cfg])

    assert "Connection:   OK" in result.output
    assert "API:          v2 (Airflow 3)" in result.output
    assert "Triggerer:    unhealthy" in result.output
    assert "Auth:         OK" in result.output
    assert "/api/v1/health" not in fake.paths()


def test_doctor_flags_bad_airflow3_password(tmp_path, route_httpx):
    route_httpx(FakeAirflow(3, token_status=401))
    cfg = _write_config(tmp_path, username="u", password="p")

    result = CliRunner().invoke(cli.app, ["doctor", "--config", cfg])

    assert "Auth:         FAIL  (/auth/token HTTP 401)" in result.output


def test_doctor_airflow2_unchanged(tmp_path, route_httpx):
    fake = FakeAirflow(2)
    route_httpx(fake)
    cfg = _write_config(tmp_path, username="u", password="p", api_version="v1")

    result = CliRunner().invoke(cli.app, ["doctor", "--config", cfg])

    assert "Connection:   OK" in result.output
    assert "API:          v1 (Airflow 2)" in result.output
    assert "/api/v1/health" in fake.paths()
