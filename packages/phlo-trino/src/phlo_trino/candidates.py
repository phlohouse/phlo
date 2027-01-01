"""Fresh, file-attested REST catalogues for explicitly owned candidate work."""

from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from phlo.config_schema import EnvironmentId
from pydantic import TypeAdapter, ValidationError
from trino.dbapi import connect

from phlo_trino.settings import get_settings

_ID = re.compile(r"^[a-f0-9]{32}$")
_ENVIRONMENT = TypeAdapter(EnvironmentId)
_PART = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _owned_ref(identity: str, ref: str) -> bool:
    parts = ref.rsplit("-", 2)
    if len(parts) != 3 or parts[1] not in {"upload", "transform"} or parts[2] != identity:
        return False
    try:
        _ENVIRONMENT.validate_python(parts[0])
    except ValidationError:
        return False
    return bool(_ID.fullmatch(identity))


def _properties(path: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", "!")):
            continue
        key, separator, value = line.partition("=")
        if not separator or key.strip() in result:
            raise ValueError(
                "The catalogue of the private copy requires unambiguous property files."
            )
        # Java's Properties writer escapes delimiters even in URI values.
        result[key.strip()] = re.sub(r"\\([:=#! ])", r"\1", value.strip())
    return result


def _catalog(root: Path, identity: str) -> tuple[str, Path]:
    if not _ID.fullmatch(identity):
        raise ValueError("Invalid identity of the private copy.")
    base = get_settings(root).trino_catalog
    if not _PART.fullmatch(base):
        raise ValueError("The configured base catalogue is not supported.")
    name = f"{base}_candidate_{identity}"
    return name, root / ".phlo" / "trino" / "catalog" / f"{name}.properties"


def connection(root: Path) -> dict[str, str]:
    settings = get_settings(root)
    credentials = settings.trino_credentials()
    if credentials is None:
        return {"endpoint": settings.trino_endpoint(), "user": "phlo"}
    user, password = credentials
    return {"endpoint": settings.trino_endpoint(), "user": user, "password": password}


def _connect(root: Path, catalog: str = "system"):
    settings = get_settings(root)
    return connect(
        host=settings.trino_host,
        port=settings.trino_port,
        user=settings.trino_signed_in_user("phlo"),
        catalog=catalog,
        **settings.trino_connect_args(),
        request_timeout=30,
        session_properties={"query_max_run_time": "20s", "query_max_planning_time": "5s"},
    )


def _digest(properties: dict[str, str]) -> str:
    return hashlib.sha256(json.dumps(properties, sort_keys=True).encode()).hexdigest()


def catalog_properties(root: Path) -> dict[str, str]:
    """Read the local writable REST catalogue configuration without contacting Trino."""
    source = root / ".phlo" / "trino" / "catalog" / f"{get_settings(root).trino_catalog}.properties"
    properties = _properties(source)
    if (
        # ast-grep-ignore: no-tool-name-check, reason: the name of Trino's own connector
        properties.get("connector.name") != "iceberg"
        or properties.get("iceberg.catalog.type") != "rest"
    ):
        raise ValueError(
            "The execution of the private copy requires a configured Iceberg REST catalogue."
        )
    if properties.get("iceberg.security") == "READ_ONLY":
        raise ValueError(
            "The execution of the private copy requires a separate writable coordinator."
        )
    return properties


def create_catalog(root: Path, identity: str, ref: str) -> dict[str, str]:
    """Create, never adopt, a catalogue; its generated file must attest the binding."""
    if not _owned_ref(identity, ref):
        raise ValueError("The reference of the private copy is not owned by this operation.")
    name, destination = _catalog(root, identity)
    properties = catalog_properties(root)
    if destination.exists():
        raise ValueError("The existing catalogue of the private copy cannot be adopted.")
    properties["iceberg.rest-catalog.prefix"] = ref
    rendered = ", ".join(
        '"' + key.replace('"', '""') + '" = ' + "'" + value.replace("'", "''") + "'"
        for key, value in properties.items()
        if key != "connector.name"
    )
    client = _connect(root)
    try:
        cursor = client.cursor()
        cursor.execute(f'CREATE CATALOG "{name}" USING iceberg WITH ({rendered})')
        cursor.fetchall()
    finally:
        client.close()
    observed = _properties(destination)
    if observed != properties:
        raise ValueError("Created catalogue configuration does not attest the requested reference.")
    return {"catalog": name, "catalog_properties_digest": _digest(observed)}


def verify_catalog(root: Path, identity: str, ref: str, catalog: str, digest: str) -> None:
    expected, path = _catalog(root, identity)
    if catalog != expected or not _owned_ref(identity, ref):
        raise ValueError("The catalogue identity of the private copy changed.")
    properties = _properties(path)
    if properties.get("iceberg.rest-catalog.prefix") != ref or _digest(properties) != digest:
        raise ValueError("The catalogue binding of the private copy changed.")
    client = _connect(root)
    try:
        cursor = client.cursor()
        cursor.execute(
            "SELECT catalog_name FROM system.metadata.catalogs WHERE catalog_name = ?", [catalog]
        )
        if cursor.fetchall() != [[catalog]]:
            raise ValueError("The catalogue of the private copy is no longer registered.")
    finally:
        client.close()


def _wire(value: Any) -> Any:
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, (float, Decimal)):
        number = float(value)
        return number if math.isfinite(number) else None
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, (list, tuple)):
        return [_wire(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _wire(item) for key, item in value.items()}
    raise ValueError("The preview of the private copy contains an unsupported value type.")


def preview(root: Path, catalog: str, relation: str, limit: int) -> dict[str, Any]:
    parts = relation.split(".")
    if len(parts) != 2 or not all(_PART.fullmatch(part) for part in parts) or not 1 <= limit <= 100:
        raise ValueError(
            "The preview of the private copy requires a bounded namespace.table relation."
        )
    client = _connect(root, catalog)
    try:
        cursor = client.cursor()
        quoted = ".".join(f'"{part}"' for part in (catalog, *parts))
        cursor.execute(f"SELECT * FROM {quoted} LIMIT {limit + 1}")
        columns = [str(column[0]) for column in cursor.description or []]
        types = [str(column[1]) for column in cursor.description or []]
        rows = cursor.fetchall()
        return {
            "columns": columns,
            "column_types": types,
            "rows": [
                {key: _wire(value) for key, value in zip(columns, row, strict=True)}
                for row in rows[:limit]
            ],
            "has_more": len(rows) > limit,
            "query_id": getattr(cursor, "query_id", None),
        }
    finally:
        client.close()
