"""Schema snapshot registry.

Compatibility checking previously provided by check_compatibility() now lives in
the schema migration planner rather than this registry module.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import uuid
from contextlib import AbstractContextManager, closing, contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qsl, unquote, urlsplit

from phlo.capabilities.specs import FieldSpec, NormalizedSchema
from phlo.config.process import get_process_settings
from phlo.config.project_database import project_database_url
from phlo.logging import get_logger
from phlo.metadata_schema.ledger import SchemaStateError, ensure_current
from phlo.project_records import keeps_records_in_a_file, open_records

if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import Path

logger = get_logger(__name__)


def _load_psycopg2() -> Any:
    try:
        import psycopg2
    except ImportError as exc:
        raise RuntimeError(
            "SchemaRegistry requires the runtime extra: install phlo[runtime]."
        ) from exc
    return psycopg2


# Importing psycopg2 is deferred to first attribute access so that importing
# this module never requires the runtime extra; only actual registry use does.
class _LazyPsycopg2:
    def __getattr__(self, name: str) -> Any:
        return getattr(_load_psycopg2(), name)


psycopg2 = _LazyPsycopg2()


def resolve_registry_db_url() -> str | None:
    """Resolve the registry database URL from environment variables."""
    settings = get_process_settings()
    return (
        settings.phlo_registry_db_url
        or settings.phlo_lineage_db_url
        or os.environ.get("DAGSTER_PG_DB_CONNECTION_STRING")
        or None
    )


def _canonical_schema_json(schema: NormalizedSchema) -> str:
    """Serialize a NormalizedSchema to canonical JSON (sorted keys, stable for hashing)."""
    data = {
        "fields": [
            {
                "name": f.name,
                "dtype": f.dtype,
                "nullable": f.nullable,
                "default": f.default,
            }
            for f in sorted(schema.fields, key=lambda f: f.name)
        ]
    }
    return json.dumps(data, sort_keys=True, separators=(",", ":"))


def _schema_hash(canonical_json: str) -> str:
    """Return a truncated SHA-256 hash of canonical schema JSON."""
    return hashlib.sha256(canonical_json.encode()).hexdigest()[:16]


def _normalized_connection_key(connection_string: str) -> str:
    """Hash the effective non-secret PostgreSQL target for initialization state."""
    parsed = urlsplit(connection_string.strip())
    if parsed.scheme in {"postgres", "postgresql"} and parsed.hostname:
        parameters = dict(parse_qsl(parsed.query, keep_blank_values=True))
        host = parameters.get("host") or parsed.hostname
        port = parameters.get("port") or parsed.port or 5432
        query_user = parameters.get("user")
        effective_user = query_user if query_user is not None else unquote(parsed.username or "")
        database = parameters.get("dbname") or unquote(parsed.path.strip("/")) or effective_user
        canonical = f"postgresql://{host.lower()}:{port}/{database}"
        return hashlib.sha256(canonical.encode()).hexdigest()
    return hashlib.sha256(connection_string.strip().encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class SchemaSnapshot:
    """Immutable record of a schema snapshot stored in the registry."""

    snapshot_id: str
    table_name: str
    schema_json: str
    schema_hash: str
    created_at: str | None = None
    run_id: str | None = None
    source: str | None = None


class _SqlSchemaRegistry:
    """The schema snapshots of a project's tables; a subclass says in which database."""

    _table = "schema_snapshots"
    _mark = "?"

    def _cursor(self) -> AbstractContextManager[Any]:
        """Open one transaction, with the table there."""
        raise NotImplementedError

    def snapshot_schema(
        self,
        table_name: str,
        schema: NormalizedSchema,
        *,
        run_id: str | None = None,
        source: str = "materialization",
    ) -> str:
        """Snapshot a schema. Returns snapshot_id.

        Rows are deduped by (table_name, schema_hash): re-snapshotting an
        unchanged schema upserts created_at/run_id/source and rotates the
        snapshot_id rather than inserting a second row.
        """
        canonical = _canonical_schema_json(schema)
        schema_hash = _schema_hash(canonical)
        snapshot_id = str(uuid.uuid4())

        with self._cursor() as cur:
            cur.execute(
                f"""
                    INSERT INTO {self._table}
                    (snapshot_id, table_name, schema, schema_hash, run_id, source, created_at)
                    VALUES ({", ".join([self._mark] * 6)}, NOW())
                    ON CONFLICT (table_name, schema_hash) DO UPDATE
                        SET created_at = NOW(),
                            snapshot_id = EXCLUDED.snapshot_id,
                            run_id = EXCLUDED.run_id,
                            source = EXCLUDED.source
                    RETURNING snapshot_id
                    """,
                (snapshot_id, table_name, canonical, schema_hash, run_id, source),
            )
            row = cur.fetchone()

        persisted_snapshot_id = row[0] if row else snapshot_id
        logger.info(
            "schema_snapshot_created",
            table_name=table_name,
            snapshot_id=persisted_snapshot_id,
        )
        return persisted_snapshot_id

    def get_latest_snapshots(self, table_name: str, limit: int = 2) -> list[SchemaSnapshot]:
        """Get most recent snapshots for a table."""
        with self._cursor() as cur:
            cur.execute(
                f"""
                    SELECT snapshot_id, table_name, schema, schema_hash,
                           created_at, run_id, source
                    FROM {self._table}
                    WHERE table_name = {self._mark}
                    ORDER BY created_at DESC
                    LIMIT {self._mark}
                    """,
                (table_name, limit),
            )
            rows = cur.fetchall()
        return [
            SchemaSnapshot(
                snapshot_id=r[0],
                table_name=r[1],
                schema_json=r[2] if isinstance(r[2], str) else json.dumps(r[2]),
                schema_hash=r[3],
                created_at=r[4] if isinstance(r[4], str | None) else r[4].isoformat(),
                run_id=r[5],
                source=r[6],
            )
            for r in rows
        ]


class SchemaRegistry(_SqlSchemaRegistry):
    """Schema snapshots in PostgreSQL."""

    _table = "phlo.schema_snapshots"
    _mark = "%s"
    _initialized_connections: set[str] = set()
    _initialization_lock = threading.Lock()

    def __init__(self, connection_string: str):
        self.connection_string = connection_string

    @contextmanager
    def _cursor(self) -> Generator[Any]:
        self._ensure_schema()
        with psycopg2.connect(self.connection_string) as conn:
            with conn.cursor() as cur:
                yield cur
            conn.commit()

    def _ensure_schema(self) -> None:
        # The flag is class-level on purpose: one successful initialization per
        # process covers every SchemaRegistry instance pointed at the same DB.
        # A concurrent-creator "already exists" error counts as initialized;
        # any other failure is only warned about, leaving the flag unset so
        # the next call retries setup before its first statement.
        connection_key = _normalized_connection_key(self.connection_string)
        with SchemaRegistry._initialization_lock:
            if connection_key in SchemaRegistry._initialized_connections:
                return
            try:
                self._setup_schema()
                SchemaRegistry._initialized_connections.add(connection_key)
            except SchemaStateError:
                # A schema this release cannot serve is never papered over.
                raise
            except Exception as e:
                if "already exists" in str(e).lower():
                    SchemaRegistry._initialized_connections.add(connection_key)
                else:
                    logger.warning("schema_registry_init_failed", error=str(e))

    def _setup_schema(self) -> None:
        from phlo.metadata_schema.core import SCHEMA_REGISTRY

        with closing(psycopg2.connect(self.connection_string)) as conn:
            ensure_current(conn, SCHEMA_REGISTRY)
        logger.info("schema_registry_setup_complete")


class FileSchemaRegistry(_SqlSchemaRegistry):
    """Schema snapshots in the project's records file."""

    def __init__(self, project_root: Path) -> None:
        self._root = project_root

    def _cursor(self) -> AbstractContextManager[Any]:
        return open_records(self._root, _FILE_TABLE)


# As sql/001_create_schema_registry.sql has it for PostgreSQL.
_FILE_TABLE = """
CREATE TABLE IF NOT EXISTS schema_snapshots (
  snapshot_id TEXT PRIMARY KEY, table_name TEXT NOT NULL, schema TEXT NOT NULL,
  schema_hash TEXT NOT NULL, created_at TEXT NOT NULL, run_id TEXT, source TEXT,
  UNIQUE (table_name, schema_hash)
)
"""


def project_schema_registry(project_root: Path) -> SchemaRegistry | FileSchemaRegistry:
    """The registry of one project.

    A database that the settings name comes first, then the records file of a
    project without containers, then the project's own PostgreSQL. That last one
    raises ``MissingSecretError`` when it has no password yet.
    """
    if db_url := resolve_registry_db_url():
        return SchemaRegistry(db_url)
    if keeps_records_in_a_file(project_root):
        return FileSchemaRegistry(project_root)
    return SchemaRegistry(project_database_url())


def deserialize_schema(schema_json: str) -> NormalizedSchema:
    """Deserialize a canonical schema JSON string back to NormalizedSchema."""
    data = json.loads(schema_json)
    fields = [
        FieldSpec(
            name=f["name"],
            dtype=f["dtype"],
            nullable=f.get("nullable", True),
            default=f.get("default"),
        )
        for f in data["fields"]
    ]
    return NormalizedSchema(fields=fields)
