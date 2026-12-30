"""OpenMetadata REST API client for metadata synchronization.

Provides authenticated access to OpenMetadata for:
- Creating/updating table entities
- Publishing lineage information
- Managing quality test results
- Syncing column-level documentation

Example:
    >>> from phlo_openmetadata import OpenMetadataClient, OpenMetadataSettings
    >>> settings = OpenMetadataSettings()
    >>> client = OpenMetadataClient(
    ...     base_url=settings.openmetadata_uri(),
    ...     username=settings.openmetadata_username,
    ...     password=settings.admin_password(),
    ... )
    >>> client.health_check()
    True
    >>> client.create_or_update_table("bronze", table_obj)

"""

from __future__ import annotations

import base64
import re
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any
from urllib.parse import quote, urljoin

import requests
from phlo.logging import get_logger
from phlo.utils import compact_dict
from requests import exceptions as requests_exceptions
from requests.auth import HTTPBasicAuth

if TYPE_CHECKING:
    from datetime import datetime

    from phlo.hooks import LineageEvent, QualityResultEvent

logger = get_logger(__name__)


@dataclass(slots=True)
class OpenMetadataColumn:
    """Column in an OpenMetadata table entity.

    Field names mirror the OpenMetadata API (camelCase); ``constraint`` uses
    values such as ``PRIMARY_KEY``.

    """

    name: str
    displayName: str | None = None
    description: str | None = None
    dataType: str = "UNKNOWN"
    dataLength: int | None = None
    precision: int | None = None
    scale: int | None = None
    tags: list[dict[str, Any]] | None = None
    constraint: str | None = None
    ordinalPosition: int | None = None

    def to_dict(self) -> dict[str, Any]:
        """Convert to dict, excluding None values."""
        return compact_dict(asdict(self))


@dataclass(slots=True)
class OpenMetadataTable:
    """Table entity in OpenMetadata."""

    name: str
    description: str | None = None
    columns: list[OpenMetadataColumn] | None = None
    tableType: str = "Regular"
    owner: dict[str, Any] | None = None
    tags: list[dict[str, Any]] | None = None
    sourceUrl: str | None = None
    location: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Convert to dict, converting columns to dicts."""
        return compact_dict(
            {
                "name": self.name,
                "tableType": self.tableType,
                "description": self.description,
                "columns": [col.to_dict() for col in self.columns] if self.columns else None,
                "owner": self.owner,
                "tags": self.tags,
                "sourceUrl": self.sourceUrl,
                "location": self.location,
            }
        )


class OpenMetadataClient:
    """Client for OpenMetadata REST API.

    Provides methods for interacting with OpenMetadata entities and
    publishing metadata, lineage, and quality results.

    The client handles authentication automatically and supports connection
    pooling via requests.Session.

    Example:
        >>> client = OpenMetadataClient(
        ...     base_url="http://openmetadata:8585/api",
        ...     username="admin",
        ...     password="admin",
        ... )
        >>> client.health_check()
        True

    """

    def __init__(
        self,
        base_url: str,
        username: str,
        password: str,
        verify_ssl: bool = True,
        timeout: int = 30,
        service_name: str | None = None,
        service_type: str | None = None,
        database_name: str | None = None,
    ):
        """Initialize OpenMetadata client."""
        self.base_url = base_url.rstrip("/")
        self.username = username
        self.password = password
        self.verify_ssl = verify_ssl
        self.timeout = timeout
        self.service_name = service_name
        self.service_type = service_type
        self.database_name = database_name
        self._ensured_services: set[str] = set()
        self._ensured_databases: set[str] = set()
        self._ensured_schemas: dict[str, str] = {}
        self._jwt_token: str | None = None

        # Create session for connection pooling
        self.session = requests.Session()
        self.session.auth = HTTPBasicAuth(username, password)
        self.session.verify = verify_ssl
        self.session.headers.update({"Content-Type": "application/json"})

    def _request(
        self,
        method: str,
        endpoint: str,
        data: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        *,
        log_errors: bool = True,
    ) -> dict[str, Any]:
        """Make authenticated request to OpenMetadata API.

        Returns the response JSON as a dictionary. Raises:
        requests_exceptions.RequestException when the request fails;
        failures are logged unless ``log_errors`` is False.

        """
        url = urljoin(self.base_url + "/", endpoint.lstrip("/"))

        try:
            response = self.session.request(
                method=method,
                url=url,
                json=data,
                params=params,
                timeout=self.timeout,
            )
            # A 401 usually means a cached bearer token expired. Drop it, fall
            # back to basic auth, re-authenticate once, and retry the request.
            if response.status_code == 401:
                if self._jwt_token:
                    self._jwt_token = None
                    self.session.headers.pop("Authorization", None)
                    self.session.auth = HTTPBasicAuth(self.username, self.password)
                if self._authenticate():
                    response = self.session.request(
                        method=method,
                        url=url,
                        json=data,
                        params=params,
                        timeout=self.timeout,
                    )
            response.raise_for_status()
            return response.json() if response.text else {}

        except requests_exceptions.RequestException as exc:
            if log_errors:
                logger.error(
                    "openmetadata_request_failed",
                    method=method,
                    endpoint=endpoint,
                    error=str(exc),
                )
            raise

    @staticmethod
    def _extract_token(payload: Any) -> str | None:
        """Extract a bearer token from common OpenMetadata auth responses,
        searching the payload recursively; returns None if no token is found.

        """
        if isinstance(payload, dict):
            for key in ("accessToken", "token", "jwtToken", "idToken"):
                value = payload.get(key)
                if isinstance(value, str) and value:
                    return value
            for key in ("data", "result", "response", "auth"):
                if key in payload:
                    token = OpenMetadataClient._extract_token(payload[key])
                    if token:
                        return token
        elif isinstance(payload, list):
            for item in payload:
                token = OpenMetadataClient._extract_token(item)
                if token:
                    return token
        return None

    def _authenticate(self) -> bool:
        """Attempt to authenticate and store a bearer token for future
        requests, returning True on success and False otherwise.

        """
        if self._jwt_token:
            return False

        if not self.username or not self.password:
            return False

        # The login API shape varies across OpenMetadata versions: both endpoint
        # paths are tried with a base64-encoded password, and non-email usernames
        # are additionally attempted against the default @open-metadata.org domain.
        endpoints = ["/v1/users/login", "/v1/auth/login"]
        encoded_password = base64.b64encode(self.password.encode("utf-8")).decode("ascii")
        payloads = [{"email": self.username, "password": encoded_password}]
        if "@" not in self.username:
            payloads.append(
                {"email": f"{self.username}@open-metadata.org", "password": encoded_password}
            )

        for endpoint in endpoints:
            url = urljoin(self.base_url + "/", endpoint.lstrip("/"))
            for payload in payloads:
                try:
                    response = self.session.request(
                        method="POST",
                        url=url,
                        json=payload,
                        timeout=self.timeout,
                        auth=None,
                    )
                except requests_exceptions.RequestException as exc:
                    logger.debug("OpenMetadata auth request failed: %s", exc)
                    continue

                if not (200 <= response.status_code < 300):
                    continue

                data = {}
                if response.text:
                    try:
                        data = response.json()
                    except ValueError:
                        data = {}

                token = self._extract_token(data)
                if token:
                    self._jwt_token = token
                    self.session.headers.update({"Authorization": f"Bearer {token}"})
                    self.session.auth = None
                    return True

        return False

    def _get_optional(self, endpoint: str) -> dict[str, Any] | None:
        """GET an endpoint and return None if not found.

        Raises: requests_exceptions.HTTPError for non-404 errors.

        """
        try:
            return self._request("GET", endpoint, log_errors=False)
        except requests_exceptions.HTTPError as e:
            if e.response is not None and e.response.status_code == 404:
                return None
            raise

    @staticmethod
    def _sanitize_name(value: str) -> str:
        """Sanitize entity names to only alphanumeric and underscore
        characters for OpenMetadata compatibility.

        """
        cleaned = re.sub(r"[^A-Za-z0-9_]", "_", value).strip("_")
        return cleaned or "phlo"

    def health_check(self) -> bool:
        """Check if OpenMetadata is reachable and healthy, returning True
        when healthy and False otherwise.

        """
        endpoints = ["/v1/system/version", "/health"]
        for endpoint in endpoints:
            try:
                response = self.session.request(
                    "GET",
                    urljoin(self.base_url + "/", endpoint.lstrip("/")),
                    timeout=self.timeout,
                )
                if response.status_code == 200:
                    return True
            except Exception as exc:
                logger.warning(
                    "openmetadata_health_check_failed",
                    endpoint=endpoint,
                    error=str(exc),
                )
                continue
        return False

    def get_table(self, table_fqn: str) -> dict[str, Any] | None:
        """Get a table entity by fully qualified name (either
        service.database.schema.table or schema.table), or None if not found.

        """
        return self._get_optional(f"/v1/tables/name/{table_fqn}")

    def get_database_service(self, name: str) -> dict[str, Any] | None:
        """Get a database service by name, or None if not found."""
        return self._get_optional(f"/v1/services/databaseServices/name/{name}")

    def create_database_service(
        self,
        name: str,
        service_type: str,
        connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Create a database service of the given type (e.g. 'Trino',
        'Snowflake') with optional connection configuration, returning the
        created service entity.

        """
        payload: dict[str, Any] = {"name": name, "serviceType": service_type}
        if connection is not None:
            payload["connection"] = connection
        return self._request("POST", "/v1/services/databaseServices", data=payload)

    def ensure_database_service(
        self,
        name: str,
        service_type: str | None = None,
        connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Ensure a database service exists, creating it if needed; the
        service type falls back to the instance default when not given.
        Returns the existing or created service entity. Raises: ValueError
        when the service type is required but not provided.

        """
        if name in self._ensured_services:
            return {"name": name}
        existing = self.get_database_service(name)
        if existing:
            self._ensured_services.add(name)
            return existing
        resolved_type = service_type or self.service_type
        if not resolved_type:
            raise ValueError("service_type is required to create database service")
        created = self.create_database_service(name, resolved_type, connection=connection)
        self._ensured_services.add(name)
        return created

    def get_database(self, database_fqn: str) -> dict[str, Any] | None:
        """Get a database by fully qualified name, or None if not found."""
        return self._get_optional(f"/v1/databases/name/{database_fqn}")

    def create_database(self, name: str, service_fqn: str) -> dict[str, Any]:
        """Create a database within a service, returning the created
        database entity.

        """
        payload = {"name": name, "service": service_fqn}
        return self._request("POST", "/v1/databases", data=payload)

    def ensure_database(self, service_name: str, database_name: str) -> dict[str, Any]:
        """Ensure a database exists within a service, creating it if needed,
        and return the existing or created database entity.

        """
        database_fqn = f"{service_name}.{database_name}"
        if database_fqn in self._ensured_databases:
            return {"name": database_name}
        existing = self.get_database(database_fqn)
        if existing:
            self._ensured_databases.add(database_fqn)
            return existing
        created = self.create_database(database_name, service_name)
        self._ensured_databases.add(database_fqn)
        return created

    def get_database_schema(self, schema_fqn: str) -> dict[str, Any] | None:
        """Get a database schema by fully qualified name, or None if not found."""
        return self._get_optional(f"/v1/databaseSchemas/name/{schema_fqn}")

    def create_database_schema(self, name: str, database_fqn: str) -> dict[str, Any]:
        """Create a schema within a database, returning the created schema
        entity.

        """
        payload = {"name": name, "database": database_fqn}
        return self._request("POST", "/v1/databaseSchemas", data=payload)

    def ensure_database_schema(
        self,
        service_name: str,
        database_name: str,
        schema_name: str,
        *,
        service_type: str | None = None,
        connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Ensure a database schema exists, creating the parent service and
        database if needed (optional service type and connection overrides
        apply there), and return the existing or created schema entity.

        """
        schema_fqn = f"{service_name}.{database_name}.{schema_name}"
        cached_id = self._ensured_schemas.get(schema_fqn)
        if cached_id:
            return {"id": cached_id, "name": schema_name}
        self.ensure_database_service(service_name, service_type=service_type, connection=connection)
        self.ensure_database(service_name, database_name)
        existing = self.get_database_schema(schema_fqn)
        if existing:
            schema_id = existing.get("id")
            if isinstance(schema_id, str) and schema_id:
                self._ensured_schemas[schema_fqn] = schema_id
            return existing
        created = self.create_database_schema(schema_name, f"{service_name}.{database_name}")
        created_id = created.get("id") if isinstance(created, dict) else None
        if isinstance(created_id, str) and created_id:
            self._ensured_schemas[schema_fqn] = created_id
        return created

    def _schema_fqn(
        self,
        schema_name: str,
        service_name: str | None,
        database_name: str | None,
    ) -> str:
        """Build a fully qualified schema name, prefixed with the service
        and database when both are provided.

        """
        if service_name and database_name:
            return f"{service_name}.{database_name}.{schema_name}"
        return schema_name

    def create_or_update_table(
        self,
        schema_name: str,
        table: OpenMetadataTable,
        *,
        service_name: str | None = None,
        database_name: str | None = None,
        service_type: str | None = None,
    ) -> dict[str, Any]:
        """Create or update a table entity in OpenMetadata.

        The table is filed under ``schema_name``; optional service, database,
        and service type arguments override the instance defaults, and the
        parent schema is ensured to exist first. Returns the created or
        updated table entity.

        """
        resolved_service = service_name or self.service_name
        resolved_database = database_name or self.database_name
        resolved_service_type = service_type or self.service_type

        if resolved_service and resolved_database:
            self.ensure_database_schema(
                resolved_service,
                resolved_database,
                schema_name,
                service_type=resolved_service_type,
            )

        schema_fqn = self._schema_fqn(schema_name, resolved_service, resolved_database)
        payload = table.to_dict()
        payload["databaseSchema"] = schema_fqn

        # OpenMetadata expects CreateTable schema (no id) for upserts via PUT.
        return self._request("PUT", "/v1/tables", data=payload)

    def full_name(self, table: str) -> str:
        """Name a table as OpenMetadata does: ``service.database.schema.table``.

        phlo's own events say ``schema.table``, or ``database.schema.table`` where
        a query engine named it.
        """
        parts = table.split(".")
        if not self.service_name or not self.database_name:
            return table
        if len(parts) == 2:
            return f"{self.service_name}.{self.database_name}.{table}"
        if len(parts) == 3 and parts[0] == self.database_name:
            return f"{self.service_name}.{table}"
        return table

    def create_lineage(self, from_table: str, to_table: str) -> dict[str, Any]:
        """Draw an edge between two tables. Raises LookupError when one is not there yet."""
        ends = []
        for table in (from_table, to_table):
            name = self.full_name(table)
            entity = self.get_table(name)
            if entity is None:
                raise LookupError(f"OpenMetadata has no table {name}")
            ends.append({"type": "table", "id": entity["id"]})
        payload = {"edge": {"fromEntity": ends[0], "toEntity": ends[1]}}
        return self._request("PUT", "/v1/lineage", data=payload)

    def create_test_definition(self, test_name: str) -> dict[str, Any]:
        """Create or update the definition of a check on a whole table."""
        payload = {
            "name": self._sanitize_name(test_name),
            "displayName": test_name,
            "entityType": "TABLE",
            "description": f"phlo check: {test_name}",
            "testPlatforms": ["Other"],
        }
        return self._request("PUT", "/v1/dataQuality/testDefinitions", data=payload)

    def create_test_case(self, table: str, test_name: str) -> dict[str, Any]:
        """Create or update the case of a check on one table, and return it."""
        name = self._sanitize_name(test_name)
        payload = {
            "name": name,
            "displayName": test_name,
            "entityLink": f"<#E::table::{self.full_name(table)}>",
            "testDefinition": name,
        }
        return self._request("PUT", "/v1/dataQuality/testCases", data=payload)

    def publish_test_result(
        self,
        test_case_fqn: str,
        *,
        passed: bool,
        at: datetime,
        metric_value: object = None,
    ) -> dict[str, Any]:
        """Add one outcome to the history of a test case."""
        status = "Success" if passed else "Failed"
        values = [] if metric_value is None else [{"name": "value", "value": str(metric_value)}]
        payload = {
            "timestamp": int(at.timestamp() * 1000),
            "testCaseStatus": status,
            "result": status,
            "testResultValue": values,
        }
        name = quote(test_case_fqn, safe="")
        return self._request(
            "POST", f"/v1/dataQuality/testCases/testCaseResults/{name}", data=payload
        )

    def publish_quality_result(self, event: QualityResultEvent) -> None:
        """Record a check of phlo's as a test of its table, with this outcome.

        The check of a whole pipeline run is about no single table, so it is left out.
        Raises ValueError when any other event does not say which table was checked.
        """
        if event.asset_key == "__pipeline__":
            return
        table = _table_of(event)
        if table is None:
            raise ValueError(f"The result of {event.check_name} names no table")
        self.create_test_definition(event.check_name)
        test_case = self.create_test_case(table, event.check_name)
        self.publish_test_result(
            test_case["fullyQualifiedName"],
            passed=event.passed,
            at=event.timestamp,
            metric_value=event.metadata.get("metric_value"),
        )

    def publish_lineage(self, event: LineageEvent) -> dict[str, int]:
        """Draw the edges between tables, and count those that could not be drawn.

        dbt's edges name assets; ``relations`` of the event says which table each builds.
        """
        relations = event.metadata.get("relations") or {}
        counts = {"synced": 0, "failed": 0}
        for ends in event.edges:
            from_table, to_table = (relations.get(end, end) for end in ends)
            try:
                self.create_lineage(from_table, to_table)
                counts["synced"] += 1
            except (requests_exceptions.RequestException, LookupError) as exc:
                counts["failed"] += 1
                logger.warning(
                    "openmetadata_lineage_sync_failed",
                    from_table=from_table,
                    to_table=to_table,
                    error=str(exc),
                )
        return counts

    def close(self) -> None:
        """Close underlying HTTP session.

        Should be called when done using the client to release connections.
        """
        self.session.close()


def _table_of(event: QualityResultEvent) -> str | None:
    """Return the table that an event names, or its asset, which is named after its table."""
    for key in ("table_fqn", "table_name", "table"):
        value = event.metadata.get(key)
        if isinstance(value, str) and value:
            return value
    return event.asset_key or None
