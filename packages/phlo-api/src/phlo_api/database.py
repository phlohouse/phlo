"""What the API keeps in phlo's own database, and who asks for it.

The tables are the API's component of phlo's metadata schema. Several parts of the API keep
things there: problems, what people asked of the lakehouse, and what each person has read.
"""

from __future__ import annotations

import base64
import hashlib
import json
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

import psycopg2
from fastapi import HTTPException, Request
from phlo.config.process import get_process_settings

from phlo_api.api.authentication import get_request_principal, name_of
from phlo_api.errors import BackendUnavailableError
from phlo_api.v1_contract import Environment


def connection_to_database():
    dsn = get_process_settings().api_database_url
    if not dsn:
        raise BackendUnavailableError("phlo's database is unavailable.")
    try:
        return psycopg2.connect(dsn)
    except psycopg2.Error as exc:
        raise BackendUnavailableError("phlo's database is unavailable.") from exc


@contextmanager
def transaction() -> Generator[Any, None, None]:
    connection = connection_to_database()
    try:
        yield connection
        connection.commit()
    except psycopg2.Error as exc:
        connection.rollback()
        raise BackendUnavailableError("phlo's database is unavailable.") from exc
    except BaseException:
        connection.rollback()
        raise
    finally:
        connection.close()


def initialize_database() -> None:
    """Bring the API's tables in the configured phlo database up to date.

    Applies pending additive steps; refuses (``MigrationRequired``) when a step
    that needs stopped writers is pending, so the API never serves an old shape.
    """
    from phlo.metadata_schema.ledger import ensure_current

    from phlo_api.metadata_schema import API

    with transaction() as connection:
        ensure_current(connection, API)


def actor_of(request: Request) -> str:
    principal = get_request_principal(request)
    if principal is None:
        raise HTTPException(status_code=401, detail="Authentication required.")
    return principal.subject


def own_names(request: Request) -> list[str]:
    """What the caller can be called where a person is named: their id, or their email."""
    actor = actor_of(request)
    principal = get_request_principal(request)
    email = principal.email if principal is not None else None
    return [actor, *([email] if email and email != actor else [])]


def own_groups(request: Request) -> tuple[str, ...]:
    """The groups that the caller is in."""
    principal = get_request_principal(request)
    return tuple(principal.groups) if principal is not None else ()


def encode_cursor(env: Environment, kind: str, timestamp: datetime, identity: str) -> str:
    payload = json.dumps(
        {"env": env, "kind": kind, "at": timestamp.astimezone(UTC).isoformat(), "id": identity},
        separators=(",", ":"),
    ).encode()
    return base64.urlsafe_b64encode(payload).decode().rstrip("=")


def decode_cursor(cursor: str | None, env: Environment, kind: str) -> tuple[datetime, str] | None:
    if cursor is None:
        return None
    if len(cursor) > 1024:
        raise HTTPException(status_code=400, detail="Invalid or cross-environment cursor.")
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        payload = json.loads(raw)
        if payload["env"] != env or payload["kind"] != kind:
            raise ValueError
        timestamp = datetime.fromisoformat(payload["at"])
        identity = payload["id"]
        if timestamp.tzinfo is None or not isinstance(identity, str) or not identity:
            raise ValueError
        return timestamp, identity
    except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail="Invalid or cross-environment cursor.") from exc


def remember_name(cursor: Any, subject: str, name: str | None) -> None:
    if name:
        cursor.execute(
            "INSERT INTO phlo.person(subject,name) VALUES (%s,%s) ON CONFLICT (subject)"
            " DO UPDATE SET name=EXCLUDED.name WHERE phlo.person.name<>EXCLUDED.name",
            (subject, name),
        )


def replayed(
    cursor: Any,
    env: Environment,
    request: Request,
    action_target: str,
    key: str,
    payload: dict[str, Any],
) -> dict[str, Any] | None:
    if not key.strip():
        raise HTTPException(status_code=422, detail="Idempotency-Key cannot be blank.")
    actor = actor_of(request)
    remember_name(cursor, actor, name_of(get_request_principal(request)))
    digest = digest_of(payload)
    cursor.execute(
        "INSERT INTO phlo.api_command(env,actor,action_target,key,payload_sha256) VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
        (env, actor, action_target, key, digest),
    )
    cursor.execute(
        "SELECT payload_sha256,result FROM phlo.api_command WHERE env=%s AND actor=%s AND action_target=%s AND key=%s FOR UPDATE",
        (env, actor, action_target, key),
    )
    old_digest, result = cursor.fetchone()
    if old_digest != digest:
        raise HTTPException(
            status_code=409, detail="Idempotency key was reused with different input."
        )
    return result


def keep_result(
    cursor: Any, env: Environment, actor: str, action_target: str, key: str, result: dict[str, Any]
) -> None:
    cursor.execute(
        "UPDATE phlo.api_command SET result=%s WHERE env=%s AND actor=%s AND action_target=%s AND key=%s",
        (json.dumps(result, default=str), env, actor, action_target, key),
    )


def digest_of(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()
