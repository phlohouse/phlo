"""Publish the project's semantic layer as Superset datasets.

Each semantic model becomes a virtual dataset on the Superset database that
points at the project's query engine: its SQL exposes every dimension the
model can reach, and its saved metrics are the semantic metrics written over
those columns, so charts built in Superset compute a metric the same way the
phlo API does. The SQL is written in the dialect of that database's backend.

Datasets phlo publishes carry ``{"phlo_semantic_model": <name>}`` in their
``extra``; a dataset with the same name that phlo did not publish is never
touched, and only datasets phlo published are removed when their model goes.

Superset replaces a dataset's whole metric list on update, so the metrics
someone adds in Superset to a published dataset are sent back with phlo's own.
``extra`` also records which metrics phlo wrote (``phlo_semantic_metrics``):
a metric phlo wrote is updated, or removed once the semantic layer drops it,
and any other metric is left as it is.
"""

from __future__ import annotations

import json
import os
from typing import TYPE_CHECKING, Any

import requests
import sqlglot
from phlo.semantic.compiler import SemanticDataset, build_dataset
from phlo.semantic.sinks import SemanticPublishReport, SemanticSinkUnavailable

from phlo_superset.settings import get_settings

if TYPE_CHECKING:
    from phlo.semantic.definitions import SemanticLayer

MARKER = "phlo_semantic_model"
METRICS_MARKER = "phlo_semantic_metrics"
# Metric fields Superset accepts on a dataset update, copied for metrics phlo keeps.
_METRIC_FIELDS = (
    "id",
    "metric_name",
    "expression",
    "verbose_name",
    "description",
    "metric_type",
    "d3format",
    "currency",
    "extra",
    "warning_text",
)
# SQLAlchemy backend names whose sqlglot dialect has another name.
_BACKEND_DIALECTS = {"postgresql": "postgres", "clickhousedb": "clickhouse", "mssql": "tsql"}


def dialect_for_backend(backend: str) -> str:
    """The sqlglot dialect that writes SQL for a Superset database backend."""
    name = _BACKEND_DIALECTS.get(backend, backend)
    try:
        sqlglot.Dialect.get_or_raise(name)
    except ValueError as exc:
        raise SemanticSinkUnavailable(
            f"Superset database backend {backend!r} has no known SQL dialect."
        ) from exc
    return name


class SupersetSemanticSink:
    """``semantic_sink`` for Superset."""

    display_name = "Superset"

    def __init__(self, session: requests.Session | None = None, url: str | None = None) -> None:
        self._session = session
        self._url = url

    # -- Superset API ------------------------------------------------------

    def _base(self) -> str:
        return (
            self._url
            or os.environ.get("SUPERSET_URL")
            or (f"http://localhost:{get_settings().superset_port}")
        ).rstrip("/")

    def _client(self) -> requests.Session:
        if self._session is not None:
            return self._session
        from phlo_superset.hooks import _superset_admin_credentials, _superset_auth_provider

        user, password = _superset_admin_credentials()
        if not user or not password:
            raise SemanticSinkUnavailable(
                "Superset admin credentials are not set; run phlo services init."
            )
        session = requests.Session()
        try:
            login = session.post(
                f"{self._base()}/api/v1/security/login",
                json={
                    "username": user,
                    "password": password,
                    "provider": _superset_auth_provider(),
                    "refresh": False,
                },
                timeout=15,
            )
            login.raise_for_status()
            session.headers["Authorization"] = f"Bearer {login.json()['access_token']}"
            csrf = session.get(f"{self._base()}/api/v1/security/csrf_token/", timeout=15)
            csrf.raise_for_status()
            session.headers["X-CSRFToken"] = csrf.json()["result"]
            session.headers["Referer"] = self._base()
        except (requests.RequestException, KeyError, ValueError) as exc:
            raise SemanticSinkUnavailable(
                f"Cannot sign in to Superset at {self._base()}: {exc}"
            ) from exc
        self._session = session
        return session

    def _call(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            response = self._client().request(
                method, f"{self._base()}/api/v1/{path}", timeout=60, **kwargs
            )
        except requests.RequestException as exc:
            raise SemanticSinkUnavailable(f"Superset is unreachable: {exc}") from exc
        if response.status_code >= 400:
            raise SemanticSinkUnavailable(
                f"Superset refused {method} {path}: {response.status_code} {response.text[:500]}"
            )
        return response.json() if response.content else {}

    def _database(self) -> tuple[int, str, str]:
        from phlo_superset.hooks import _superset_database_name

        try:
            name = _superset_database_name()
        except RuntimeError as exc:
            raise SemanticSinkUnavailable(str(exc)) from exc
        query = f"(filters:!((col:database_name,opr:eq,value:'{name}')))"
        for item in self._call("GET", "database/", params={"q": query}).get("result", []):
            if item.get("database_name") == name:
                return int(item["id"]), name, str(item.get("backend") or "")
        raise SemanticSinkUnavailable(
            f"Superset has no database named {name!r}; start the stack so phlo registers it."
        )

    def _datasets(self, database_id: int) -> dict[str, dict[str, Any]]:
        found: dict[str, dict[str, Any]] = {}
        page = 0
        while True:
            query = (
                f"(filters:!((col:database,opr:rel_o_m,value:{database_id})),"
                f"page:{page},page_size:100)"
            )
            result = self._call("GET", "dataset/", params={"q": query}).get("result", [])
            for item in result:
                found[item["table_name"]] = item
            if len(result) < 100:
                return found
            page += 1

    # -- publication -------------------------------------------------------

    def publish(self, layer: SemanticLayer, *, dry_run: bool = False) -> SemanticPublishReport:
        database_id, database_name, backend = self._database()
        dialect = dialect_for_backend(backend)
        report = SemanticPublishReport(sink="superset", target=database_name, dry_run=dry_run)
        existing = self._datasets(database_id)
        wanted = {model.name for model in layer.models}
        for model in layer.models:
            dataset = build_dataset(layer, model, dialect)
            report.skipped_metrics.extend(
                {"model": model.name, "metric": metric, "reason": reason}
                for metric, reason in dataset.skipped
            )
            current = existing.get(model.name)
            if current is not None:
                detail = self._call("GET", f"dataset/{current['id']}")["result"]
                if _marker(detail) != model.name:
                    raise SemanticSinkUnavailable(
                        f"Superset already has a dataset named {model.name!r} that phlo did not "
                        "publish; rename or delete it, then publish again."
                    )
                report.updated.append(model.name)
                if not dry_run:
                    self._update(int(current["id"]), detail, dataset)
            else:
                report.created.append(model.name)
                if not dry_run:
                    created = self._call(
                        "POST",
                        "dataset/",
                        json={
                            "database": database_id,
                            "table_name": model.name,
                            "sql": dataset.sql,
                            "normalize_columns": False,
                            "always_filter_main_dttm": False,
                        },
                    )
                    detail = self._call("GET", f"dataset/{created['id']}")["result"]
                    self._update(int(created["id"]), detail, dataset)
        for name, item in existing.items():
            if name in wanted:
                continue
            detail = self._call("GET", f"dataset/{item['id']}")["result"]
            if _marker(detail) is None:
                continue
            report.removed.append(name)
            if not dry_run:
                self._call("DELETE", f"dataset/{item['id']}")
        return report

    def _update(self, dataset_id: int, detail: dict[str, Any], dataset: SemanticDataset) -> None:
        model = dataset.model
        extra = _extra(detail)
        wanted_metrics = {metric.name for metric in dataset.metrics}
        written = extra.get(METRICS_MARKER)
        # Datasets published before the record existed: only names phlo still
        # publishes are known to be its own, so every other metric is kept.
        previously_written = (
            {name for name in written if isinstance(name, str)}
            if isinstance(written, list)
            else set()
        )
        extra[MARKER] = model.name
        extra[METRICS_MARKER] = sorted(wanted_metrics)
        self._call(
            "PUT",
            f"dataset/{dataset_id}",
            json={
                "sql": dataset.sql,
                "description": model.description or None,
                "extra": json.dumps(extra),
            },
        )
        # Superset reads the columns from the (new) SQL itself.
        self._call("PUT", f"dataset/{dataset_id}/refresh")
        detail = self._call("GET", f"dataset/{dataset_id}")["result"]
        columns = {column.name: column for column in dataset.columns}
        column_payload = []
        for column in detail.get("columns", []):
            spec = columns.get(column["column_name"])
            item = {
                "id": column["id"],
                "column_name": column["column_name"],
                "type": column.get("type"),
                "is_dttm": bool(spec and spec.is_time) or bool(column.get("is_dttm")),
                "groupby": spec.groupable if spec else bool(column.get("groupby", True)),
                "filterable": spec.groupable if spec else bool(column.get("filterable", True)),
            }
            if spec is not None:
                item["verbose_name"] = spec.label
                item["description"] = spec.description
            column_payload.append(item)
        current_metrics = {item["metric_name"]: item for item in detail.get("metrics", [])}
        metric_payload = []
        for metric in dataset.metrics:
            item: dict[str, Any] = {
                "metric_name": metric.name,
                "expression": metric.expression,
                "verbose_name": metric.label,
                "description": metric.description,
            }
            if metric.name in current_metrics:
                item["id"] = current_metrics[metric.name]["id"]
            metric_payload.append(item)
        # Metrics made in Superset: sent back unchanged, or Superset deletes them.
        for name, current in current_metrics.items():
            if name in wanted_metrics or name in previously_written:
                continue
            metric_payload.append(
                {key: current[key] for key in _METRIC_FIELDS if current.get(key) is not None}
            )
        self._call(
            "PUT",
            f"dataset/{dataset_id}",
            params={"override_columns": "false"},
            json={
                "main_dttm_col": dataset.main_time_column,
                "columns": column_payload,
                "metrics": metric_payload,
            },
        )


def _extra(detail: dict[str, Any]) -> dict[str, Any]:
    raw = detail.get("extra")
    if isinstance(raw, dict):
        return dict(raw)
    try:
        parsed = json.loads(raw) if raw else {}
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _marker(detail: dict[str, Any]) -> str | None:
    value = _extra(detail).get(MARKER)
    return value if isinstance(value, str) else None
