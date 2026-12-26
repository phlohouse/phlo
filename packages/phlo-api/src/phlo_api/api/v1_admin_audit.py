"""Read-only access to the durable, tamper-evident compliance audit trail."""

from __future__ import annotations

import json
from collections.abc import Generator
from contextlib import contextmanager
from typing import Annotated

import psycopg2
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from phlo.compliance.audit.sealed import (
    GENESIS_HASH,
    AuditSearch,
    AuditStore,
    compute_record_hash,
)
from phlo.compliance.audit.store import PostgresAuditStore
from phlo.config.process import get_process_settings
from phlo.security.mode import audit_enabled
from pydantic import AwareDatetime, ConfigDict, Field, StringConstraints

from phlo_api.errors import BackendUnavailableError
from phlo_api.v1_contract import WireModel

router = APIRouter(tags=["v1 admin audit"])

Surface = Annotated[
    str,
    StringConstraints(min_length=1, max_length=255, pattern=r"^[A-Za-z0-9_.:-]+$"),
]
Sequence = Annotated[int, Query(ge=0)]
PageLimit = Annotated[int, Query(ge=1, le=500)]
ExportLimit = Annotated[int, Query(ge=1, le=5000)]
FilterValue = Annotated[str | None, Query(min_length=1, max_length=512)]
SearchValue = Annotated[str | None, Query(min_length=1, max_length=200)]

_QUERY_BATCH_SIZE = 1000


class AuditEventView(WireModel):
    model_config = ConfigDict(extra="allow")
    event_type: str
    surface: str
    actor_subject: str
    action: str


class AuditRecord(WireModel):
    sequence_number: int = Field(ge=1)
    sealed_at: str
    previous_hash: str
    record_hash: str
    event: AuditEventView


class AuditRecordPage(WireModel):
    surface: str
    # The newest first.
    items: list[AuditRecord]
    # Give this as ``before`` for the older ones, or nothing when there are none.
    next_before: int | None
    # How many events the search finds in the whole log.
    total: int = Field(ge=0)
    # Everyone and everything in the days asked for, whoever and whatever the search is about.
    actors: list[str]
    actions: list[str]
    # Whether what happens now is written down here.
    recording: bool


class AuditChainVerification(WireModel):
    surface: str
    valid: bool
    total_records: int = Field(ge=0)
    first_invalid_sequence: int | None = None
    error_message: str | None = None


@contextmanager
def _audit_store() -> Generator[AuditStore, None, None]:
    dsn = get_process_settings().api_database_url
    if not dsn:
        raise BackendUnavailableError("Durable audit storage is unavailable.")
    connection = None
    try:
        connection = psycopg2.connect(dsn)
        yield PostgresAuditStore(connection)
    except BackendUnavailableError:
        raise
    except Exception as exc:
        raise BackendUnavailableError("Durable audit storage is unavailable.") from exc
    finally:
        if connection is not None:
            connection.close()


def _search(
    event_type: FilterValue = None,
    decision: FilterValue = None,
    actor_subject: FilterValue = None,
    action: FilterValue = None,
    resource_id: FilterValue = None,
    search: SearchValue = None,
    since: AwareDatetime | None = None,
    until: AwareDatetime | None = None,
    signed_only: bool = False,
) -> AuditSearch:
    if since is not None and until is not None and since >= until:
        raise HTTPException(status_code=422, detail="since must precede until")
    return AuditSearch(
        since=since,
        until=until,
        event_type=event_type,
        decision=decision,
        actor_subject=actor_subject,
        action=action,
        resource_id=resource_id,
        signed_only=signed_only,
        text=search,
    )


Wanted = Annotated[AuditSearch, Depends(_search)]


@router.get("/admin/audit/records", response_model=AuditRecordPage)
def v1_admin_audit_records(
    surface: Surface,
    wanted: Wanted,
    before: Sequence | None = None,
    limit: PageLimit = 100,
) -> AuditRecordPage:
    """Search the audit records: who did what, and when. The newest come first."""
    with _audit_store() as store:
        # One more than asked for says whether there are older ones.
        found = store.search(surface, wanted, before=before, limit=limit + 1, newest_first=True)
        actors, actions = store.named(surface, AuditSearch(since=wanted.since, until=wanted.until))
        total = store.count(surface, wanted)
    page = found[:limit]
    return AuditRecordPage(
        surface=surface,
        items=[AuditRecord.model_validate(record.to_dict()) for record in page],
        next_before=page[-1].sequence_number if len(found) > limit else None,
        total=total,
        actors=actors,
        actions=actions,
        recording=audit_enabled(),
    )


@router.get("/admin/audit/verify", response_model=AuditChainVerification)
def v1_admin_audit_verify(surface: Surface) -> AuditChainVerification:
    """Check that nobody changed the audit records."""
    expected_previous = GENESIS_HASH
    cursor: int | None = None
    total = 0
    first_invalid_sequence: int | None = None
    error_message: str | None = None
    with _audit_store() as store:
        while True:
            records = store.query(surface, after=cursor, limit=_QUERY_BATCH_SIZE)
            if not records:
                break
            for record in records:
                total += 1
                if first_invalid_sequence is None and record.sequence_number != total:
                    first_invalid_sequence = record.sequence_number
                    error_message = "Sequence gap."
                elif first_invalid_sequence is None and record.previous_hash != expected_previous:
                    first_invalid_sequence = record.sequence_number
                    error_message = "Previous hash mismatch."
                elif first_invalid_sequence is None and record.record_hash != compute_record_hash(
                    record.event, record.sequence_number, record.previous_hash
                ):
                    first_invalid_sequence = record.sequence_number
                    error_message = "Record hash mismatch."
                expected_previous = record.record_hash
                cursor = record.sequence_number
            if len(records) < _QUERY_BATCH_SIZE:
                break
        return AuditChainVerification(
            surface=surface,
            valid=first_invalid_sequence is None,
            total_records=total,
            first_invalid_sequence=first_invalid_sequence,
            error_message=error_message,
        )


@router.get(
    "/admin/audit/export",
    response_class=StreamingResponse,
    responses={200: {"content": {"application/x-ndjson": {"schema": {"type": "string"}}}}},
)
def v1_admin_audit_export(
    surface: Surface,
    wanted: Wanted,
    after: Sequence | None = None,
    before: Sequence | None = None,
    limit: ExportLimit = 1000,
) -> StreamingResponse:
    """Download the audit records that a search finds, the oldest first."""
    with _audit_store() as store:
        found = store.search(surface, wanted, after=after, before=before, limit=limit + 1)
    records = found[:limit]
    body = "".join(
        f"{json.dumps(record.to_dict(), sort_keys=True, separators=(',', ':'))}\n"
        for record in records
    )
    return StreamingResponse(
        iter([body]),
        media_type="application/x-ndjson",
        headers={
            "Content-Disposition": f'attachment; filename="audit-{surface}.jsonl"',
            "X-Audit-Next-After": str(records[-1].sequence_number) if len(found) > limit else "",
        },
    )
