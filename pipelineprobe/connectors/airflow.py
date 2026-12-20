"""Apache Airflow connector.

Speaks both REST API generations:

* **v1** (Airflow 2.x): ``/api/v1/...`` with HTTP basic auth.
* **v2** (Airflow 3.x): ``/api/v2/...`` with a JWT bearer token obtained
  from ``POST /auth/token`` (or supplied directly as ``api_key``).

``AirflowConfig.api_version`` selects one explicitly; the default ``auto``
probes ``/api/v2/monitor/health``, which Airflow 3 serves without auth and
Airflow 2 does not serve at all.
"""

import asyncio
import logging
from datetime import timedelta
from typing import List, Optional

import httpx
from dateutil.parser import parse as parse_date

from pipelineprobe.config import AirflowConfig
from pipelineprobe.models import Dag, DagRun, Task

logger = logging.getLogger(__name__)

AIRFLOW_PAGE_LIMIT = 100  # Airflow API max per page
RECENT_RUNS_LIMIT = 20

V2_HEALTH_PATH = "/api/v2/monitor/health"
TOKEN_PATH = "/auth/token"

# Run ordering differs between API versions: Airflow 3 renamed
# execution_date to logical_date and made it nullable, so v2 orders runs by
# run_after, which every run has.
_RUN_ORDER = {"v1": "-execution_date", "v2": "-run_after"}

# Timestamp fields to try, in order, for a run's start time. Queued or
# manually triggered v2 runs can have no start_date and a null logical_date.
_RUN_START_FIELDS = (
    "start_date",
    "execution_date",
    "logical_date",
    "run_after",
    "queued_at",
)


def detect_api_version(
    base_url: str,
    verify_ssl: bool = False,
    timeout: float = 10.0,
    transport: Optional[httpx.BaseTransport] = None,
) -> str:
    """Return ``"v2"`` if the server answers the Airflow 3 health endpoint, else ``"v1"``.

    The v2 health endpoint is public, so no credentials are sent. Any error
    (connection refused, 404 from Airflow 2, a non-JSON page) means ``v1``,
    which keeps Airflow 2 installations on the code path they always used.
    """
    try:
        with httpx.Client(
            base_url=base_url, verify=verify_ssl, timeout=timeout, transport=transport
        ) as client:
            resp = client.get(V2_HEALTH_PATH)
            if resp.status_code == 200 and "metadatabase" in resp.json():
                return "v2"
    except Exception as exc:  # noqa: BLE001 - any failure means "not Airflow 3"
        logger.debug("Airflow v2 probe failed, assuming API v1: %s", exc)
    return "v1"


def fetch_airflow_token(
    base_url: str,
    username: str,
    password: str,
    verify_ssl: bool = False,
    timeout: float = 10.0,
    transport: Optional[httpx.BaseTransport] = None,
) -> str:
    """Exchange a username and password for an Airflow 3 JWT access token.

    Raises ``httpx.HTTPStatusError`` on a rejected login and ``ValueError``
    when the response carries no ``access_token``.
    """
    with httpx.Client(
        base_url=base_url, verify=verify_ssl, timeout=timeout, transport=transport
    ) as client:
        resp = client.post(TOKEN_PATH, json={"username": username, "password": password})
        resp.raise_for_status()
        token = resp.json().get("access_token")
    if not token:
        raise ValueError(f"{TOKEN_PATH} returned no access_token")
    return token


class AirflowConnector:
    def __init__(
        self,
        config: AirflowConfig,
        transport: Optional[httpx.BaseTransport] = None,
        async_transport: Optional[httpx.AsyncBaseTransport] = None,
    ):
        self.config = config
        self._async_transport = async_transport
        # Set when the connector cannot authenticate; every fetch then
        # returns empty results, matching how API errors are handled.
        self._init_error: Optional[str] = None

        has_basic = bool(self.config.username and self.config.password)
        if not has_basic and not self.config.api_key:
            logger.warning(
                "Airflow credentials missing. Use PIPELINEPROBE_ORCHESTRATOR_USERNAME/PASSWORD "
                "or update pipelineprobe.yml."
            )

        version = (self.config.api_version or "auto").lower()
        if version == "auto":
            version = detect_api_version(
                self.config.base_url, self.config.verify_ssl, transport=transport
            )
        self.api_version = version
        self._prefix = f"/api/{version}"

        self._auth = None
        self._headers: dict = {}
        if version == "v1":
            if has_basic:
                self._auth = (self.config.username, self.config.password)
        else:
            token = self.config.api_key
            if not token and has_basic:
                try:
                    token = fetch_airflow_token(
                        self.config.base_url,
                        self.config.username,
                        self.config.password,
                        self.config.verify_ssl,
                        transport=transport,
                    )
                except Exception as exc:
                    self._init_error = f"could not get a token from {TOKEN_PATH}: {exc}"
                    logger.error("Airflow 3 login failed: %s", self._init_error)
            if token:
                self._headers["Authorization"] = f"Bearer {token}"

        self.client = httpx.Client(
            base_url=self.config.base_url,
            auth=self._auth,
            headers=self._headers,
            verify=self.config.verify_ssl,
            transport=transport,
        )

    def _runs_params(self) -> dict:
        return {"limit": RECENT_RUNS_LIMIT, "order_by": _RUN_ORDER[self.api_version]}

    def get_dags(self) -> List[Dag]:
        """Fetches all DAGs from Airflow, handling pagination."""
        if self._init_error:
            return []
        dags = []
        offset = 0
        try:
            while True:
                response = self.client.get(
                    f"{self._prefix}/dags",
                    params={"limit": AIRFLOW_PAGE_LIMIT, "offset": offset},
                )
                response.raise_for_status()
                body = response.json()
                page = body.get("dags", [])
                dags.extend(self._parse_dag(d) for d in page)
                # Stop if we got fewer results than the page limit — last page
                if len(page) < AIRFLOW_PAGE_LIMIT:
                    break
                offset += AIRFLOW_PAGE_LIMIT
        except Exception as e:
            logger.error("Error fetching DAGs from Airflow: %s", e)
        return dags

    def get_dag_runs(self, dag_id: str) -> List[DagRun]:
        """Fetches the most recent runs for a given DAG."""
        if self._init_error:
            return []
        try:
            response = self.client.get(
                f"{self._prefix}/dags/{dag_id}/dagRuns", params=self._runs_params()
            )
            response.raise_for_status()
            return self._parse_dag_runs(response.json().get("dag_runs", []))
        except Exception as e:
            logger.error("Error fetching DAG runs for %s: %s", dag_id, e)
            return []

    def get_tasks(self, dag_id: str) -> List[Task]:
        """Fetches task configurations for a given DAG."""
        if self._init_error:
            return []
        try:
            response = self.client.get(f"{self._prefix}/dags/{dag_id}/tasks")
            response.raise_for_status()
            return self._parse_tasks(dag_id, response.json().get("tasks", []))
        except Exception as e:
            logger.error("Error fetching tasks for %s: %s", dag_id, e)
            return []

    # ------------------------------------------------------------------
    # Response parsing, shared by both API versions
    # ------------------------------------------------------------------

    @staticmethod
    def _parse_dag(d: dict) -> Dag:
        # v1 reports is_active; v2 dropped it in favour of is_stale (a DAG
        # whose file is gone). Paused DAGs count as active in both.
        if "is_active" in d:
            is_active = bool(d.get("is_active"))
        else:
            is_active = not d.get("is_stale", False)
        owners = d.get("owners") or []
        return Dag(
            id=d.get("dag_id", ""),
            is_active=is_active,
            recent_runs=[],
            owner=owners[0] if owners else None,
        )

    @staticmethod
    def _parse_dag_runs(runs_data: list) -> List[DagRun]:
        runs = []
        for r in runs_data:
            start_str = next((r[f] for f in _RUN_START_FIELDS if r.get(f)), None)
            if start_str is None:
                logger.debug("Skipping DAG run with no timestamps: %s", r.get("dag_run_id"))
                continue
            end_str = r.get("end_date")
            runs.append(
                DagRun(
                    state=r.get("state") or "unknown",
                    start_time=parse_date(start_str),
                    end_time=parse_date(end_str) if end_str else None,
                )
            )
        return runs

    @staticmethod
    def _parse_tasks(dag_id: str, tasks_data: list) -> List[Task]:
        tasks = []
        for t in tasks_data:
            retries = t.get("retries", 0)
            # Store SLA presence as a non-zero timedelta; exact value is not
            # used in rules. Airflow 3 removed task SLAs, so v2 task payloads
            # carry no "sla" key and sla_known is False.
            has_sla = bool(t.get("sla"))
            sla_val = timedelta(seconds=1) if has_sla else None
            # email_on_failure / email fields indicate some alerting is configured
            has_alerts = bool(t.get("email")) or bool(t.get("email_on_failure"))
            tasks.append(
                Task(
                    dag_id=dag_id,
                    task_id=t.get("task_id", ""),
                    retries=int(retries) if retries is not None else 0,
                    sla=sla_val,
                    sla_known=("sla" in t),
                    has_alerts=has_alerts,
                )
            )
        return tasks

    # ------------------------------------------------------------------
    # Async helpers — used by fetch_dag_details() for concurrent fetching
    # ------------------------------------------------------------------

    async def _fetch_dag_runs_async(self, dag_id: str, client: httpx.AsyncClient) -> List[DagRun]:
        try:
            response = await client.get(
                f"{self._prefix}/dags/{dag_id}/dagRuns", params=self._runs_params()
            )
            response.raise_for_status()
            return self._parse_dag_runs(response.json().get("dag_runs", []))
        except Exception as e:
            logger.error("Error fetching DAG runs for %s: %s", dag_id, e)
            return []

    async def _fetch_tasks_async(self, dag_id: str, client: httpx.AsyncClient) -> List[Task]:
        try:
            response = await client.get(f"{self._prefix}/dags/{dag_id}/tasks")
            response.raise_for_status()
            return self._parse_tasks(dag_id, response.json().get("tasks", []))
        except Exception as e:
            logger.error("Error fetching tasks for %s: %s", dag_id, e)
            return []

    async def fetch_dag_details(
        self, dags: List[Dag], concurrency: int = 10
    ) -> tuple[List[Dag], List[Task]]:
        """Fetch dag runs and tasks for all DAGs concurrently.

        Uses a semaphore to cap the number of in-flight requests so large
        installations don't overwhelm the Airflow API.  Two requests are
        issued per DAG (runs + tasks), so effective parallelism is
        ``concurrency * 2`` in-flight connections at peak.
        """
        if self._init_error:
            return dags, []
        semaphore = asyncio.Semaphore(concurrency)

        async with httpx.AsyncClient(
            base_url=self.config.base_url,
            auth=self._auth,
            headers=self._headers,
            verify=self.config.verify_ssl,
            transport=self._async_transport,
        ) as client:

            async def _fetch_one(dag: Dag) -> tuple[Dag, List[Task]]:
                async with semaphore:
                    dag.recent_runs, tasks = await asyncio.gather(
                        self._fetch_dag_runs_async(dag.id, client),
                        self._fetch_tasks_async(dag.id, client),
                    )
                    return dag, tasks

            results = await asyncio.gather(
                *[_fetch_one(dag) for dag in dags], return_exceptions=True
            )

        all_tasks: List[Task] = []
        for result in results:
            if isinstance(result, Exception):
                logger.error("Unhandled error fetching DAG details: %s", result)
            else:
                _, tasks = result
                all_tasks.extend(tasks)

        return dags, all_tasks
