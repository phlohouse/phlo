"""Audit store implementations.

Provides Postgres-based audit store and basic in-memory store for testing.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime
from typing import TYPE_CHECKING, Any

from phlo.audit.events import AuditEventSink
from phlo.compliance.audit.sealed import AuditStore

# The fields of an event that a search asks for by their exact value.
_EXACT = ("event_type", "decision", "actor_subject", "action", "resource_id")

if TYPE_CHECKING:
    from phlo.audit.events import CanonicalAuditEvent
    from phlo.compliance.audit.sealed import (
        AuditSearch,
        ChainVerificationResult,
        SealedAuditRecord,
    )


def _decode_event_data(data: Any) -> dict[str, Any]:
    """Decode JSON returned by psycopg across text and JSONB adapters."""
    return data if isinstance(data, dict) else json.loads(data)


def _is_wanted(record: SealedAuditRecord, wanted: AuditSearch) -> bool:
    event, sealed_at = record.event, datetime.fromisoformat(record.sealed_at)
    return (
        (wanted.since is None or sealed_at >= wanted.since)
        and (wanted.until is None or sealed_at < wanted.until)
        and all(getattr(wanted, name) in (None, getattr(event, name)) for name in _EXACT)
        and (not wanted.signed_only or isinstance(event.attributes.get("signature_id"), str))
        and (
            wanted.text is None
            or wanted.text.casefold() in json.dumps(event.to_dict(), ensure_ascii=False).casefold()
        )
    )


def _where(surface: str, wanted: AuditSearch) -> tuple[str, list[Any]]:
    """The same as :func:`_is_wanted` in SQL, so the database looks through the whole log."""
    terms = ["surface = %s"]
    params: list[Any] = [surface]
    if wanted.since is not None:
        terms.append("sealed_at >= %s")
        params.append(wanted.since)
    if wanted.until is not None:
        terms.append("sealed_at < %s")
        params.append(wanted.until)
    for name in _EXACT:
        if (value := getattr(wanted, name)) is not None:
            terms.append(f"event_data->>'{name}' = %s")
            params.append(value)
    if wanted.signed_only:
        terms.append("jsonb_typeof(event_data->'attributes'->'signature_id') = 'string'")
    if wanted.text is not None:
        terms.append("strpos(lower(event_data::text), lower(%s)) > 0")
        params.append(wanted.text)
    return " AND ".join(terms), params


class InMemoryAuditStore(AuditStore):
    """In-memory audit store for testing.

    Not suitable for production use.
    """

    is_durable = False

    def __init__(self) -> None:
        self._records: dict[str, list[SealedAuditRecord]] = {}
        self._lock = threading.Lock()

    def append(self, record: SealedAuditRecord) -> None:
        """Append a sealed record to the store, grouped by event surface."""
        surface = record.event.surface or "unknown"
        with self._lock:
            if surface not in self._records:
                self._records[surface] = []
            self._records[surface].append(record)

    def get_last(self, surface: str) -> SealedAuditRecord | None:
        """Return the most recent sealed record for ``surface``, or None."""
        with self._lock:
            records = self._records.get(surface, [])
            return records[-1] if records else None

    def query(
        self,
        surface: str,
        after: int | None = None,
        before: int | None = None,
        limit: int = 1000,
    ) -> list[SealedAuditRecord]:
        """Return stored records matching the given filters."""
        with self._lock:
            records = self._records.get(surface, [])
            filtered = [
                r
                for r in records
                if (after is None or r.sequence_number > after)
                and (before is None or r.sequence_number < before)
            ]
            return filtered[:limit]

    def search(
        self,
        surface: str,
        wanted: AuditSearch,
        *,
        after: int | None = None,
        before: int | None = None,
        limit: int = 1000,
        newest_first: bool = False,
    ) -> list[SealedAuditRecord]:
        """Return the records that ``wanted`` describes."""
        with self._lock:
            found = [
                record
                for record in self._records.get(surface, [])
                if (after is None or record.sequence_number > after)
                and (before is None or record.sequence_number < before)
                and _is_wanted(record, wanted)
            ]
        return (found[::-1] if newest_first else found)[:limit]

    def count(self, surface: str, wanted: AuditSearch) -> int:
        """Return how many records ``wanted`` describes."""
        with self._lock:
            return sum(_is_wanted(record, wanted) for record in self._records.get(surface, []))

    def named(self, surface: str, wanted: AuditSearch) -> tuple[list[str], list[str]]:
        """Return who and what the records that ``wanted`` describes name."""
        with self._lock:
            events = [
                record.event
                for record in self._records.get(surface, [])
                if _is_wanted(record, wanted)
            ]
        return sorted({event.actor_subject for event in events}), sorted(
            {event.action for event in events}
        )

    def verify_chain(
        self,
        surface: str,
        hmac_key: bytes | None = None,
    ) -> ChainVerificationResult:
        """Verify the hash chain integrity of records for ``surface``."""
        from phlo.compliance.audit.sealed import (
            GENESIS_HASH,
            ChainVerificationResult,
            compute_record_hash,
        )

        with self._lock:
            records = self._records.get(surface, [])
            if not records:
                return ChainVerificationResult(
                    valid=True,
                    surface=surface,
                    total_records=0,
                )

            expected_prev = GENESIS_HASH
            for record in records:
                if record.previous_hash != expected_prev:
                    return ChainVerificationResult(
                        valid=False,
                        surface=surface,
                        total_records=len(records),
                        first_invalid_sequence=record.sequence_number,
                        error_message=f"Previous hash mismatch at sequence {record.sequence_number}",
                    )
                expected_hash = compute_record_hash(
                    record.event,
                    record.sequence_number,
                    record.previous_hash,
                    hmac_key=hmac_key,
                )
                if record.record_hash != expected_hash:
                    return ChainVerificationResult(
                        valid=False,
                        surface=surface,
                        total_records=len(records),
                        first_invalid_sequence=record.sequence_number,
                        error_message=f"Record hash mismatch at sequence {record.sequence_number}",
                    )
                expected_prev = record.record_hash

            return ChainVerificationResult(
                valid=True,
                surface=surface,
                total_records=len(records),
                verified_hashes=[r.record_hash for r in records],
            )


class PostgresAuditStore(AuditStore):
    """PostgreSQL-based audit store.

    Uses the metadata Postgres database for storage.
    Table: compliance_audit_log (append-only).
    """

    is_durable = True

    def __init__(self, connection) -> None:
        """Initialize the store with a psycopg2 connection or pool."""
        self._conn = connection
        self._ensure_table()

    def _ensure_table(self) -> None:
        """Bring the audit log table up to this release's schema."""
        from phlo.metadata_schema.core import COMPLIANCE_AUDIT
        from phlo.metadata_schema.ledger import ensure_current

        ensure_current(self._conn, COMPLIANCE_AUDIT)

    def append_event(self, event: CanonicalAuditEvent, hmac_key: bytes) -> SealedAuditRecord:
        """Seal and append one event under a PostgreSQL cross-process lock."""
        from phlo.compliance.audit.sealed import GENESIS_HASH, SealedAuditRecord

        surface = event.surface or "unknown"
        cursor = self._conn.cursor()
        try:
            cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"audit:{surface}",))
            cursor.execute(
                """
                SELECT sequence_number, record_hash
                FROM compliance_audit_log
                WHERE surface = %s
                ORDER BY sequence_number DESC
                LIMIT 1
                """,
                (surface,),
            )
            last = cursor.fetchone()
            sequence_number = last[0] + 1 if last else 1
            previous_hash = last[1] if last else GENESIS_HASH
            record = SealedAuditRecord.seal(
                event,
                sequence_number,
                previous_hash,
                hmac_key=hmac_key,
            )
            cursor.execute(
                """
                INSERT INTO compliance_audit_log
                (surface, sequence_number, sealed_at, previous_hash, record_hash, event_data)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    surface,
                    record.sequence_number,
                    record.sealed_at,
                    record.previous_hash,
                    record.record_hash,
                    json.dumps(event.to_dict()),
                ),
            )
            self._conn.commit()
            return record
        except Exception:
            self._conn.rollback()
            raise
        finally:
            cursor.close()

    def append(self, record: SealedAuditRecord) -> None:
        """Persist a sealed record to the append-only audit table."""
        event_data = json.dumps(record.event.to_dict())
        cursor = self._conn.cursor()
        try:
            cursor.execute(
                """
                INSERT INTO compliance_audit_log
                (surface, sequence_number, sealed_at, previous_hash, record_hash, event_data)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    record.event.surface,
                    record.sequence_number,
                    record.sealed_at,
                    record.previous_hash,
                    record.record_hash,
                    event_data,
                ),
            )
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise
        finally:
            cursor.close()

    def get_last(self, surface: str) -> SealedAuditRecord | None:
        """Return the newest stored record for ``surface``, or None."""
        from phlo.audit.events import CanonicalAuditEvent

        cursor = self._conn.cursor()
        try:
            cursor.execute(
                """
                SELECT sequence_number, sealed_at, previous_hash, record_hash, event_data
                FROM compliance_audit_log
                WHERE surface = %s
                ORDER BY sequence_number DESC
                LIMIT 1
                """,
                (surface,),
            )
            row = cursor.fetchone()
        except Exception:
            self._conn.rollback()
            raise
        finally:
            cursor.close()

        if not row:
            return None

        from phlo.compliance.audit.sealed import SealedAuditRecord

        event = CanonicalAuditEvent(**_decode_event_data(row[4]))
        return SealedAuditRecord(
            sequence_number=row[0],
            sealed_at=row[1].isoformat() if hasattr(row[1], "isoformat") else str(row[1]),
            previous_hash=row[2],
            record_hash=row[3],
            event=event,
        )

    def query(
        self,
        surface: str,
        after: int | None = None,
        before: int | None = None,
        limit: int = 1000,
    ) -> list[SealedAuditRecord]:
        """Return stored records matching the given filters."""
        from phlo.compliance.audit.sealed import AuditSearch

        return self.search(surface, AuditSearch(), after=after, before=before, limit=limit)

    def search(
        self,
        surface: str,
        wanted: AuditSearch,
        *,
        after: int | None = None,
        before: int | None = None,
        limit: int = 1000,
        newest_first: bool = False,
    ) -> list[SealedAuditRecord]:
        """Return the records that ``wanted`` describes."""
        from phlo.audit.events import CanonicalAuditEvent
        from phlo.compliance.audit.sealed import SealedAuditRecord

        where, params = _where(surface, wanted)
        if after is not None:
            where += " AND sequence_number > %s"
            params.append(after)
        if before is not None:
            where += " AND sequence_number < %s"
            params.append(before)
        rows = self._rows(
            "SELECT sequence_number, sealed_at, previous_hash, record_hash, event_data "
            f"FROM compliance_audit_log WHERE {where} "
            f"ORDER BY sequence_number {'DESC' if newest_first else 'ASC'} LIMIT %s",
            [*params, limit],
        )
        return [
            SealedAuditRecord(
                sequence_number=row[0],
                sealed_at=row[1].isoformat() if hasattr(row[1], "isoformat") else str(row[1]),
                previous_hash=row[2],
                record_hash=row[3],
                event=CanonicalAuditEvent(**_decode_event_data(row[4])),
            )
            for row in rows
        ]

    def count(self, surface: str, wanted: AuditSearch) -> int:
        """Return how many records ``wanted`` describes."""
        where, params = _where(surface, wanted)
        return self._rows(f"SELECT count(*) FROM compliance_audit_log WHERE {where}", params)[0][0]

    def named(self, surface: str, wanted: AuditSearch) -> tuple[list[str], list[str]]:
        """Return who and what the records that ``wanted`` describes name."""
        where, params = _where(surface, wanted)
        pairs = self._rows(
            "SELECT DISTINCT event_data->>'actor_subject', event_data->>'action' "
            f"FROM compliance_audit_log WHERE {where}",
            params,
        )
        return sorted({who for who, _ in pairs if who}), sorted({what for _, what in pairs if what})

    def _rows(self, sql: str, params: list[Any]) -> list[Any]:
        cursor = self._conn.cursor()
        try:
            cursor.execute(sql, tuple(params))
            return cursor.fetchall()
        except Exception:
            self._conn.rollback()
            raise
        finally:
            cursor.close()

    def verify_chain(
        self,
        surface: str,
        hmac_key: bytes | None = None,
    ) -> ChainVerificationResult:
        """Verify the hash chain integrity of all stored records."""
        from phlo.compliance.audit.sealed import (
            GENESIS_HASH,
            ChainVerificationResult,
            compute_record_hash,
        )

        records = self.query(surface, limit=100000)
        if not records:
            return ChainVerificationResult(
                valid=True,
                surface=surface,
                total_records=0,
            )

        expected_prev = GENESIS_HASH
        for record in records:
            if record.previous_hash != expected_prev:
                return ChainVerificationResult(
                    valid=False,
                    surface=surface,
                    total_records=len(records),
                    first_invalid_sequence=record.sequence_number,
                    error_message=f"Previous hash mismatch at sequence {record.sequence_number}",
                )
            expected_hash = compute_record_hash(
                record.event,
                record.sequence_number,
                record.previous_hash,
                hmac_key=hmac_key,
            )
            if record.record_hash != expected_hash:
                return ChainVerificationResult(
                    valid=False,
                    surface=surface,
                    total_records=len(records),
                    first_invalid_sequence=record.sequence_number,
                    error_message=f"Record hash mismatch at sequence {record.sequence_number}",
                )
            expected_prev = record.record_hash

        return ChainVerificationResult(
            valid=True,
            surface=surface,
            total_records=len(records),
            verified_hashes=[r.record_hash for r in records],
        )


class PostgresAuditSink(AuditEventSink):
    """Durable audit sink that seals each event into the metadata audit log.

    Each write opens its own short connection, so a sink failure never leaves
    a shared connection in a broken state. A missing HMAC key fails the write
    rather than sealing with a known development key.
    """

    is_durable = True

    def __init__(self, dsn: str, hmac_key: bytes | None) -> None:
        self._dsn = dsn
        self._hmac_key = hmac_key

    def write(self, event: CanonicalAuditEvent) -> None:
        """Seal and append one event; raise when it cannot be persisted."""
        if not self._hmac_key:
            raise RuntimeError("PHLO_AUDIT_HMAC_KEY is required to seal audit records")
        import psycopg2

        connection = psycopg2.connect(self._dsn, connect_timeout=5)
        try:
            PostgresAuditStore(connection).append_event(event, self._hmac_key)
        finally:
            connection.close()


def durable_audit_sink() -> PostgresAuditSink | None:
    """Return the durable sink for this process, or None without a metadata database."""
    from phlo.config.process import get_process_settings

    settings = get_process_settings()
    dsn = (settings.api_database_url or "").strip()
    if not dsn:
        return None
    key = (settings.phlo_audit_hmac_key or "").strip()
    return PostgresAuditSink(dsn, key.encode() if key else None)
