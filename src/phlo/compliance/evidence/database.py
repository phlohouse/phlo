"""What the project's database holds for an auditor: the signed audit log and the run records.

``python -m phlo.compliance.evidence.database`` prints it as one line of JSON. That is how
``phlo compliance export-evidence`` reads a database that only the stack's own services
reach, as in production: it runs this inside the API's container. Nothing is changed, and a
table that is not there yet counts as an empty one.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from phlo.compliance.audit.sealed import SealedAuditRecord, check_chain
from phlo.compliance.audit.store import _PAGE
from phlo.config.env import project_env_value
from phlo.run_evidence.store import SQLiteRunEvidenceStore
from phlo.run_evidence.transfer import _TABLES

RUN_TABLES = _TABLES

# signed_audit, chains, signatures and runs, all ready for JSON.
Evidence = dict[str, Any]


def nothing() -> Evidence:
    """The evidence of a project that has none."""
    return {"signed_audit": [], "chains": [], "signatures": [], "runs": {}}


def read_database(dsn: str, project_id: str | None, *, runs_dsn: str | None = None) -> Evidence:
    """Read the signed log, and the run records, which can be in a database of their own.

    Each database is read in one snapshot, so that its records belong together.
    """
    if runs_dsn == dsn:
        runs_dsn = None
    with _snapshot(dsn) as cursor:
        records, chains = _signed_audit(cursor)
        runs = {} if runs_dsn else _runs(cursor, "%s", "phlo.", project_id)
    if runs_dsn:
        with _snapshot(runs_dsn) as cursor:
            runs = _runs(cursor, "%s", "phlo.", project_id)
    return {
        "signed_audit": records,
        "chains": chains,
        "signatures": _signatures(),
        "runs": runs,
    }


@contextmanager
def _snapshot(dsn: str) -> Generator[Any]:
    import psycopg2

    connection = psycopg2.connect(dsn, connect_timeout=5)
    try:
        connection.set_session(isolation_level="REPEATABLE READ", readonly=True)
        with connection.cursor() as cursor:
            yield cursor
    finally:
        connection.close()


def read_local_runs(path: Path, project_id: str | None) -> dict[str, list[dict[str, Any]]]:
    """The run records that a project without a database keeps in a file."""
    if not path.is_file():
        return {}
    connection = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=5)
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("BEGIN")
        return _runs(connection.cursor(), "?", "", project_id)
    finally:
        connection.close()


def _signatures() -> list[dict[str, Any]]:
    """What people signed. Signing needs the shared database, so without it there is none."""
    from phlo.identity.authority import IdentityAuthority
    from phlo.plugins.observatory_settings import ObservatorySettingsStorageConfig

    if ObservatorySettingsStorageConfig().observatory_settings_backend != "postgres":
        return []
    return IdentityAuthority().every_signature()


def _exists(cursor: Any, placeholder: str, table: str) -> bool:
    if placeholder == "?":
        cursor.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,))
        return cursor.fetchone() is not None
    cursor.execute("SELECT to_regclass(%s) IS NOT NULL", (table,))
    return bool(cursor.fetchone()[0])


def _runs(
    cursor: Any, placeholder: str, prefix: str, project_id: str | None
) -> dict[str, list[dict[str, Any]]]:
    found: dict[str, list[dict[str, Any]]] = {}
    for table in RUN_TABLES:
        if not _exists(cursor, placeholder, f"{prefix}{table}"):
            continue
        where = f" WHERE project_id = {placeholder}" if project_id else ""
        cursor.execute(
            f"SELECT * FROM {prefix}{table}{where}",  # reason: fixed table names, bound value
            (project_id,) if project_id else (),
        )
        rows = [
            SQLiteRunEvidenceStore._row_dict(cursor, row, table=table) for row in cursor.fetchall()
        ]
        for row in rows:
            # A counter private to each store; records are named by their own ids.
            row.pop("id", None)
        if rows:
            # Dates and amounts become text here, the same way whichever store held them.
            found[table] = json.loads(json.dumps(rows, default=str))
    return found


def _signed_audit(cursor: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Every record of the signed log, and for each of its chains whether it is intact."""
    if not _exists(cursor, "%s", "compliance_audit_log"):
        return [], []
    key = (project_env_value("PHLO_AUDIT_HMAC_KEY") or "").strip()
    cursor.execute("SELECT DISTINCT surface FROM compliance_audit_log ORDER BY surface")
    records: list[dict[str, Any]] = []
    chains: list[dict[str, Any]] = []
    for (surface,) in cursor.fetchall():
        log = _log_of(cursor, surface)
        records += log
        chains.append({"surface": surface, "records": len(log), **_is_intact(surface, log, key)})
    return records, chains


def _log_of(cursor: Any, surface: str) -> list[dict[str, Any]]:
    log: list[dict[str, Any]] = []
    after = None
    while True:
        cursor.execute(
            "SELECT sequence_number, sealed_at, previous_hash, record_hash, event_data "
            "FROM compliance_audit_log WHERE surface = %s AND (%s IS NULL OR sequence_number > %s) "
            "ORDER BY sequence_number LIMIT %s",
            (surface, after, after, _PAGE),
        )
        page = cursor.fetchall()
        log += [
            {
                "surface": surface,
                "sequence_number": number,
                "sealed_at": sealed_at.isoformat(),
                "previous_hash": previous,
                "record_hash": own,
                "event": _decoded(event),
            }
            for number, sealed_at, previous, own, event in page
        ]
        if len(page) < _PAGE:
            return log
        after = page[-1][0]


def _decoded(event: Any) -> Any:
    """The event of a record, or what somebody put in its place."""
    try:
        return json.loads(event) if isinstance(event, str) else event
    except ValueError:
        return event


def _is_intact(surface: str, log: list[dict[str, Any]], key: str) -> dict[str, Any]:
    """Whether nobody changed the log; ``intact`` is None when there is no key to tell with."""
    from phlo.audit.events import CanonicalAuditEvent

    if not key:
        return {"intact": None, "problem": "PHLO_AUDIT_HMAC_KEY is not set, so it was not checked"}
    try:
        checked = check_chain(
            surface,
            (
                SealedAuditRecord(
                    sequence_number=record["sequence_number"],
                    sealed_at=record["sealed_at"],
                    previous_hash=record["previous_hash"],
                    record_hash=record["record_hash"],
                    event=CanonicalAuditEvent(**record["event"]),
                )
                for record in log
            ),
            key.encode(),
        )
    except (AttributeError, TypeError, ValueError) as exc:
        return {"intact": False, "problem": f"A record is no longer an audit event: {exc}"}
    return {"intact": checked.valid, "problem": checked.error_message}


def main() -> None:
    """Print what this process's own database holds."""
    from phlo.capabilities.runtime import configured_project_id
    from phlo.cli import show
    from phlo.config.process import get_process_settings

    settings = get_process_settings()
    dsn = settings.api_database_url
    if not dsn:
        raise SystemExit("PHLO_API_DB_URL or PHLO_RUN_EVIDENCE_DB_URL is required.")
    show.raw(
        json.dumps(
            read_database(dsn, configured_project_id(), runs_dsn=settings.phlo_run_evidence_db_url)
        )
    )


if __name__ == "__main__":
    main()
