"""Idempotency claim tests for operation_controls replay/execute helpers.

These tests cover the atomic claim-before-execution contract, stable 409
responses for pending and unknown outcomes, completed replay, backward-compatible
schema migration, and forced-concurrency coverage for both sync and async helpers.
"""

from __future__ import annotations

import asyncio
import json
import multiprocessing
import sqlite3
import subprocess
import sys
import threading
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import HTTPException
from process_test_support import process_audit_writer, process_idempotency_resolution

from phlo_api.api import operation_controls
from phlo_api.api.operation_controls import (
    IdempotencyConflict,
    MutationDeferred,
    MutationRejected,
    MutationSucceededAuditFailed,
    _idempotency_hash,
    _migrate_operations_schema,
    audit_operation,
    before_change,
    replay_or_execute,
    replay_or_execute_async,
    resolve_idempotency_claim,
)
from phlo_api.errors import BackendUnavailableError


def test_operation_controls_import_does_not_require_posix_lock_module() -> None:
    """The module imports and runs on platforms without fcntl."""
    probe = """
import sys


class _BlockPosixLock:
    def find_spec(self, name, path=None, target=None):
        if name == "fcntl":
            raise ImportError("fcntl is unavailable on this platform")
        return None


sys.meta_path.insert(0, _BlockPosixLock())
import phlo_api.api.operation_controls as controls

assert "fcntl" not in controls.__dict__
"""
    result = subprocess.run(
        [sys.executable, "-c", probe], capture_output=True, text=True, check=False
    )

    assert result.returncode == 0, result.stderr


def _audit_records(audit_dir: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for path in sorted(audit_dir.glob("operations.jsonl*")):
        if path.name == "operations.lock":
            continue
        records.extend(json.loads(line) for line in path.read_text(encoding="utf-8").splitlines())
    return records


def _assert_rotated_audit_is_complete(audit_dir: Path, expected_targets: set[str]) -> None:
    records = _audit_records(audit_dir)
    assert {record["target"] for record in records} == expected_targets
    assert len(records) == len(expected_targets)


def _seed_legacy_completed_row(
    tmp_path: Path,
    *,
    idempotency_key: str,
    operation: str,
    target: str,
    response: dict[str, Any],
) -> None:
    """Write a pre-migration completed row using the original (state-less) schema."""
    state_dir = tmp_path / ".phlo" / "state"
    state_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(state_dir / "operations.sqlite")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS operations(
            project TEXT NOT NULL,
            key_hash TEXT NOT NULL,
            operation TEXT NOT NULL,
            target TEXT NOT NULL,
            response_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            PRIMARY KEY(project, key_hash, operation, target)
        )
        """
    )
    now = datetime.now(UTC)
    expires_at = now + timedelta(hours=24)
    conn.execute(
        "INSERT INTO operations VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            str(tmp_path.resolve()),
            _idempotency_hash(idempotency_key),
            operation,
            target,
            json.dumps(response, sort_keys=True),
            now.isoformat(),
            expires_at.isoformat(),
        ),
    )
    conn.commit()
    conn.close()


def test_concurrent_idempotency_sync_executes_provider_once(monkeypatch, tmp_path: Path) -> None:
    """Two barrier-synchronised sync calls invoke the provider exactly once."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    barrier = threading.Barrier(2)
    provider_calls: list[int] = []
    provider_lock = threading.Lock()

    def execute() -> dict[str, Any]:
        with provider_lock:
            provider_calls.append(1)
        # Hold the claim long enough for the contender to observe pending state.
        threading.Event().wait(0.3)
        return {"ok": True, "run_id": "run-1"}

    results: dict[str, dict[str, Any]] = {}
    conflicts: dict[str, tuple[int, dict[str, Any]]] = {}
    integrity_errors: list[str] = []

    def worker(name: str) -> None:
        barrier.wait()
        try:
            results[name] = replay_or_execute(
                idempotency_key="same-key",
                operation="retry_failed_run",
                target="run-123",
                execute=execute,
            )
        except IdempotencyConflict as exc:
            conflicts[name] = (exc.status_code, exc.detail)
        except sqlite3.IntegrityError as exc:
            integrity_errors.append(f"{name}: {exc}")

    threads = [threading.Thread(target=worker, args=(name,)) for name in ("a", "b")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(provider_calls) == 1
    assert integrity_errors == []
    assert len(results) == 1
    assert len(conflicts) == 1
    winner = next(iter(results.values()))
    assert winner["run_id"] == "run-1"
    _status, detail = next(iter(conflicts.values()))
    assert _status == 409
    assert detail == {"error": "idempotency_in_progress"}


def test_concurrent_idempotency_async_executes_provider_once(monkeypatch, tmp_path: Path) -> None:
    """Two concurrent async calls invoke the provider exactly once."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    provider_calls: list[int] = []
    entered = asyncio.Event()
    release = asyncio.Event()

    async def execute() -> dict[str, Any]:
        provider_calls.append(1)
        entered.set()
        await release.wait()
        return {"ok": True, "run_id": "run-async-1"}

    async def caller() -> dict[str, Any]:
        return await replay_or_execute_async(
            idempotency_key="same-key",
            operation="retry_failed_run",
            target="run-456",
            execute=execute,
        )

    async def main() -> tuple[Any, Any]:
        first = asyncio.create_task(caller())
        await asyncio.wait_for(entered.wait(), timeout=5)
        try:
            second = await caller()
        except IdempotencyConflict as exc:
            second = exc
        finally:
            release.set()
        return await first, second

    r1, r2 = asyncio.run(main())

    assert len(provider_calls) == 1
    winners = [r for r in (r1, r2) if not isinstance(r, BaseException)]
    conflicts = [r for r in (r1, r2) if isinstance(r, IdempotencyConflict)]
    integrity_errors = [r for r in (r1, r2) if isinstance(r, sqlite3.IntegrityError)]
    assert integrity_errors == []
    assert len(winners) + len(conflicts) == 2
    assert 1 <= len(winners) <= 2
    assert all(winner["run_id"] == "run-async-1" for winner in winners)
    assert all(conflict.status_code == 409 for conflict in conflicts)
    assert all(conflict.detail == {"error": "idempotency_in_progress"} for conflict in conflicts)


def test_concurrent_idempotency_pending_409_has_retry_after(monkeypatch, tmp_path: Path) -> None:
    """A pending contender 409 carries a Retry-After header."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    barrier = threading.Barrier(2)
    release = threading.Event()

    def execute() -> dict[str, Any]:
        release.wait(1.0)
        return {"ok": True}

    captured: list[IdempotencyConflict] = []

    def worker(name: str) -> None:
        barrier.wait()
        try:
            replay_or_execute(
                idempotency_key="key-ra",
                operation="cancel_run",
                target="run-ra",
                execute=execute,
            )
        except IdempotencyConflict as exc:
            captured.append(exc)

    threads = [threading.Thread(target=worker, args=(name,)) for name in ("a", "b")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    release.set()
    pending_conflicts = [c for c in captured if c.detail == {"error": "idempotency_in_progress"}]
    assert len(pending_conflicts) == 1
    headers = pending_conflicts[0].headers or {}
    assert "retry-after" in {k.lower() for k in headers}


def test_idempotency_replays_completed_response_without_execution(
    monkeypatch, tmp_path: Path
) -> None:
    """A later identical call returns the stored result without provider execution."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    calls: list[str] = []

    def execute() -> dict[str, Any]:
        calls.append("ran")
        return {"ok": True, "run_id": "run-replay", "n": len(calls)}

    first = replay_or_execute(
        idempotency_key="replay-key",
        operation="materialize_asset",
        target="silver/orders",
        execute=execute,
    )
    second = replay_or_execute(
        idempotency_key="replay-key",
        operation="materialize_asset",
        target="silver/orders",
        execute=execute,
    )
    assert first == {"ok": True, "run_id": "run-replay", "n": 1}
    assert second == first
    assert calls == ["ran"]


@pytest.mark.parametrize("error", [RuntimeError("provider failed"), HTTPException(409, "conflict")])
def test_idempotency_outcome_unknown_after_provider_exception_sync(
    error, monkeypatch, tmp_path: Path
) -> None:
    """A sync provider exception leaves an unknown claim; retry does not invoke it."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    calls: list[str] = []

    def boom() -> dict[str, Any]:
        calls.append("boom")
        raise error

    with pytest.raises(type(error)):
        replay_or_execute(
            idempotency_key="boom-key",
            operation="retry_failed_run",
            target="run-boom",
            execute=boom,
        )

    def should_not_run() -> dict[str, Any]:
        calls.append("should-not-run")
        return {"ok": True}

    with pytest.raises(IdempotencyConflict) as info:
        replay_or_execute(
            idempotency_key="boom-key",
            operation="retry_failed_run",
            target="run-boom",
            execute=should_not_run,
        )
    assert info.value.status_code == 409
    assert info.value.detail == {"error": "idempotency_outcome_unknown"}
    assert calls == ["boom"]


@pytest.mark.parametrize("use_async", [False, True])
def test_a_failure_before_the_change_leaves_the_target_free(
    monkeypatch, tmp_path: Path, use_async: bool
) -> None:
    """A look that failed changed nothing, so the next attempt may run."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))

    def replay(key: str, execute):
        kwargs = {
            "idempotency_key": key,
            "operation": "branch.merge",
            "target": f"prod:{key}",
            "exclusion_target": "prod",
        }
        if use_async:

            async def execute_async():
                return execute()

            return asyncio.run(replay_or_execute_async(**kwargs, execute=execute_async))
        return replay_or_execute(**kwargs, execute=execute)

    def catalog_is_down() -> dict[str, Any]:
        with before_change():
            raise BackendUnavailableError("The catalog is down.")

    with pytest.raises(BackendUnavailableError, match="The catalog is down"):
        replay("first", catalog_is_down)
    assert replay("first", lambda: {"ok": True}) == {"ok": True}

    def failed_later() -> dict[str, Any]:
        with before_change():
            pass
        raise RuntimeError("the change was sent")

    with pytest.raises(RuntimeError):
        replay("second", failed_later)
    with pytest.raises(IdempotencyConflict):
        replay("third", lambda: {"ok": True})


def test_unresolved_claim_survives_expiry_until_safe_to_retry(monkeypatch, tmp_path: Path) -> None:
    """Expiry never re-invokes a provider until durable reconciliation permits it."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    calls: list[str] = []

    def boom() -> dict[str, Any]:
        calls.append("boom")
        raise RuntimeError("provider status unknown")

    with pytest.raises(RuntimeError):
        replay_or_execute(
            idempotency_key="expired-unknown",
            operation="retry_failed_run",
            target="run-expired",
            execute=boom,
        )

    database = tmp_path / ".phlo" / "state" / "operations.sqlite"
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("UPDATE operations SET expires_at = ?", ("2000-01-01T00:00:00+00:00",))

    with pytest.raises(IdempotencyConflict, match="idempotency_outcome_unknown"):
        replay_or_execute(
            idempotency_key="expired-unknown",
            operation="retry_failed_run",
            target="run-expired",
            execute=lambda: {"should": "not run"},
        )
    assert calls == ["boom"]

    resolve_idempotency_claim(
        idempotency_key="expired-unknown",
        operation="retry_failed_run",
        target="run-expired",
        resolution="safe_to_retry",
        resolved_by="operator@example.test",
        evidence={"provider_lookup": "mutation was not applied"},
    )
    resolve_idempotency_claim(
        idempotency_key="expired-unknown",
        operation="retry_failed_run",
        target="run-expired",
        resolution="safe_to_retry",
        resolved_by="operator@example.test",
        evidence={"provider_lookup": "mutation was not applied"},
    )
    assert replay_or_execute(
        idempotency_key="expired-unknown",
        operation="retry_failed_run",
        target="run-expired",
        execute=lambda: {"ok": True},
    ) == {"ok": True}

    with closing(sqlite3.connect(database)) as connection, connection:
        resolution = connection.execute(
            "SELECT resolution, resolved_by, evidence_json FROM idempotency_resolutions"
        ).fetchone()
    assert resolution == (
        "safe_to_retry",
        "operator@example.test",
        '{"provider_lookup": "mutation was not applied"}',
    )


def test_completed_claim_expires_and_can_execute_again(monkeypatch, tmp_path: Path) -> None:
    """Successful replay records retain their configured expiry behavior."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    calls: list[int] = []

    def execute() -> dict[str, Any]:
        calls.append(1)
        return {"call": len(calls)}

    replay_or_execute(
        idempotency_key="expired-completed",
        operation="retry_failed_run",
        target="run-completed",
        execute=execute,
    )
    with (
        closing(sqlite3.connect(tmp_path / ".phlo" / "state" / "operations.sqlite")) as connection,
        connection,
    ):
        connection.execute("UPDATE operations SET expires_at = ?", ("2000-01-01T00:00:00+00:00",))

    assert replay_or_execute(
        idempotency_key="expired-completed",
        operation="retry_failed_run",
        target="run-completed",
        execute=execute,
    ) == {"call": 2}
    assert calls == [1, 1]


def test_failed_resolution_remains_non_reinvokable(monkeypatch, tmp_path: Path) -> None:
    """A reconciliation result of failed remains a terminal provider outcome."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    with pytest.raises(RuntimeError):
        replay_or_execute(
            idempotency_key="failed-resolution",
            operation="cancel_run",
            target="run-failed",
            execute=lambda: (_ for _ in ()).throw(RuntimeError("provider unavailable")),
        )

    resolve_idempotency_claim(
        idempotency_key="failed-resolution",
        operation="cancel_run",
        target="run-failed",
        resolution="failed",
        resolved_by="operator@example.test",
        evidence={"provider_lookup": "request was rejected"},
    )

    with pytest.raises(IdempotencyConflict, match="idempotency_outcome_failed"):
        replay_or_execute(
            idempotency_key="failed-resolution",
            operation="cancel_run",
            target="run-failed",
            execute=lambda: {"should": "not run"},
        )


def test_resolution_is_idempotent_across_processes(monkeypatch, tmp_path: Path) -> None:
    """Concurrent reconcilers record one resolution and permit one new claim."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    with pytest.raises(RuntimeError):
        replay_or_execute(
            idempotency_key="process-resolution",
            operation="cancel_run",
            target="run-process",
            execute=lambda: (_ for _ in ()).throw(RuntimeError("provider unavailable")),
        )

    context = multiprocessing.get_context("spawn")
    barrier = context.Barrier(2)
    processes = [
        context.Process(target=process_idempotency_resolution, args=(str(tmp_path), barrier))
        for _ in range(2)
    ]
    for process in processes:
        process.start()
    for process in processes:
        process.join(timeout=10)
        assert process.exitcode == 0

    calls: list[str] = []
    assert replay_or_execute(
        idempotency_key="process-resolution",
        operation="cancel_run",
        target="run-process",
        execute=lambda: calls.append("ran") or {"ok": True},
    ) == {"ok": True}
    assert calls == ["ran"]

    with (
        closing(sqlite3.connect(tmp_path / ".phlo" / "state" / "operations.sqlite")) as connection,
        connection,
    ):
        assert connection.execute("SELECT COUNT(*) FROM idempotency_resolutions").fetchone() == (1,)


@pytest.mark.parametrize("error", [RuntimeError("provider failed"), HTTPException(409, "conflict")])
def test_idempotency_outcome_unknown_after_provider_exception_async(
    error, monkeypatch, tmp_path: Path
) -> None:
    """An async provider exception leaves an unknown claim; retry does not invoke it."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    calls: list[str] = []

    async def boom() -> dict[str, Any]:
        calls.append("boom")
        raise error

    with pytest.raises(type(error)):
        asyncio.run(
            replay_or_execute_async(
                idempotency_key="boom-async",
                operation="retry_failed_run",
                target="run-boom-async",
                execute=boom,
            )
        )

    async def should_not_run() -> dict[str, Any]:
        calls.append("should-not-run")
        return {"ok": True}

    with pytest.raises(IdempotencyConflict) as info:
        asyncio.run(
            replay_or_execute_async(
                idempotency_key="boom-async",
                operation="retry_failed_run",
                target="run-boom-async",
                execute=should_not_run,
            )
        )
    assert info.value.status_code == 409
    assert info.value.detail == {"error": "idempotency_outcome_unknown"}
    assert calls == ["boom"]


def test_idempotency_independent_for_different_keys_operations_targets(
    monkeypatch, tmp_path: Path
) -> None:
    """Different keys, operations, or targets remain independent."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    calls: list[str] = []

    def execute() -> dict[str, Any]:
        calls.append("x")
        return {"ok": True, "n": len(calls)}

    replay_or_execute(
        idempotency_key="k1", operation="retry_failed_run", target="run-1", execute=execute
    )
    replay_or_execute(
        idempotency_key="k2", operation="retry_failed_run", target="run-1", execute=execute
    )
    replay_or_execute(idempotency_key="k1", operation="cancel_run", target="run-1", execute=execute)
    replay_or_execute(
        idempotency_key="k1", operation="retry_failed_run", target="run-2", execute=execute
    )
    # Replaying the first identity does not execute again.
    replay_or_execute(
        idempotency_key="k1", operation="retry_failed_run", target="run-1", execute=execute
    )
    assert calls == ["x", "x", "x", "x"]


def test_idempotency_migrated_completed_rows_remain_replayable(monkeypatch, tmp_path: Path) -> None:
    """Existing completed rows remain replayable after schema initialisation/migration."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    legacy_response = {"legacy": True, "run_id": "run-old", "accepted": True}
    _seed_legacy_completed_row(
        tmp_path,
        idempotency_key="legacy-key",
        operation="materialize_asset",
        target="silver/orders",
        response=legacy_response,
    )

    calls: list[str] = []

    def execute() -> dict[str, Any]:
        calls.append("ran")
        return {"legacy": False}

    replayed = replay_or_execute(
        idempotency_key="legacy-key",
        operation="materialize_asset",
        target="silver/orders",
        execute=execute,
    )
    assert replayed == legacy_response
    assert calls == []


def test_idempotency_schema_migration_is_concurrency_safe(tmp_path: Path) -> None:
    """Concurrent first requests serialize migration of a legacy database."""
    _seed_legacy_completed_row(
        tmp_path,
        idempotency_key="legacy-concurrent",
        operation="cancel_run",
        target="run-legacy",
        response={"ok": True},
    )
    database = tmp_path / ".phlo" / "state" / "operations.sqlite"
    barrier = threading.Barrier(2)
    errors: list[BaseException] = []

    def migrate() -> None:
        connection = sqlite3.connect(database)
        connection.execute("PRAGMA busy_timeout = 5000")
        try:
            barrier.wait()
            _migrate_operations_schema(connection)
        except BaseException as exc:
            errors.append(exc)
        finally:
            connection.close()

    threads = [threading.Thread(target=migrate) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    with closing(sqlite3.connect(database)) as connection, connection:
        columns = {
            str(row[1]) for row in connection.execute("PRAGMA table_info(operations)").fetchall()
        }
    assert "state" in columns


def test_idempotency_migrated_completed_rows_replayable_async(monkeypatch, tmp_path: Path) -> None:
    """Async helper also replays migrated completed rows without execution."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    legacy_response = {"legacy": True, "run_id": "run-old-async"}
    _seed_legacy_completed_row(
        tmp_path,
        idempotency_key="legacy-async",
        operation="backfill_asset",
        target="gold/events",
        response=legacy_response,
    )

    calls: list[str] = []

    async def execute() -> dict[str, Any]:
        calls.append("ran")
        return {"legacy": False}

    replayed = asyncio.run(
        replay_or_execute_async(
            idempotency_key="legacy-async",
            operation="backfill_asset",
            target="gold/events",
            execute=execute,
        )
    )
    assert replayed == legacy_response
    assert calls == []


def test_audit_rotation_preserves_barrier_synchronised_thread_writes(
    monkeypatch, tmp_path: Path
) -> None:
    """Locked threshold check, rotation, and append retain every thread's JSONL record."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setenv("PHLO_API_AUDIT_MAX_BYTES", "250")
    monkeypatch.setenv("PHLO_API_AUDIT_MAX_FILES", "20")
    audit_operation(
        operation="seed",
        target="seed",
        dry_run=False,
        auth={"subject": "test", "scopes": []},
        result={"padding": "x" * 500},
    )
    barrier = threading.Barrier(8)

    def write(index: int) -> None:
        barrier.wait()
        audit_operation(
            operation="thread_write",
            target=str(index),
            dry_run=False,
            auth={"subject": "test", "scopes": []},
            result={"index": index},
        )

    threads = [threading.Thread(target=write, args=(index,)) for index in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    _assert_rotated_audit_is_complete(
        tmp_path / ".phlo" / "audit", {"seed", *(str(index) for index in range(8))}
    )


def test_audit_rotation_preserves_barrier_synchronised_process_writes(
    monkeypatch, tmp_path: Path
) -> None:
    """The owned lock also serializes independent process writers across rotation."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setenv("PHLO_API_AUDIT_MAX_BYTES", "250")
    monkeypatch.setenv("PHLO_API_AUDIT_MAX_FILES", "20")
    audit_operation(
        operation="seed",
        target="seed",
        dry_run=False,
        auth={"subject": "test", "scopes": []},
        result={"padding": "x" * 500},
    )
    context = multiprocessing.get_context("spawn")
    barrier = context.Barrier(4)
    processes = [
        context.Process(target=process_audit_writer, args=(str(tmp_path), barrier, index))
        for index in range(4)
    ]
    for process in processes:
        process.start()
    for process in processes:
        process.join(timeout=10)
        assert process.exitcode == 0

    _assert_rotated_audit_is_complete(
        tmp_path / ".phlo" / "audit", {"seed", *(str(index) for index in range(4))}
    )


def test_audit_rotation_remains_valid_after_restart(monkeypatch, tmp_path: Path) -> None:
    """A fresh writer can append valid JSONL after a durable rotation."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setenv("PHLO_API_AUDIT_MAX_BYTES", "1")
    audit_operation(
        operation="before_restart",
        target="before",
        dry_run=False,
        auth={"subject": "test", "scopes": []},
    )
    audit_operation(
        operation="after_restart",
        target="after",
        dry_run=False,
        auth={"subject": "test", "scopes": []},
    )
    _assert_rotated_audit_is_complete(tmp_path / ".phlo" / "audit", {"before", "after"})


def test_post_provider_audit_partial_outcome_is_unknown_and_never_replays(
    monkeypatch, tmp_path: Path
) -> None:
    """A failed audit after success returns the partial outcome and freezes the identity."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    calls: list[str] = []

    def execute() -> dict[str, Any]:
        calls.append("provider")
        return {"run_id": "run-1"}

    def fail_audit(_result: dict[str, Any]) -> None:
        raise OSError("disk unavailable")

    with pytest.raises(MutationSucceededAuditFailed) as failure:
        replay_or_execute(
            idempotency_key="audit-failure-key",
            operation="materialize_asset",
            target="silver/orders",
            execute=execute,
            audit=fail_audit,
        )
    assert failure.value.detail == {
        "error": "mutation_succeeded_audit_failed",
        "mutation": {"operation": "materialize_asset", "target": "silver/orders"},
    }
    with pytest.raises(IdempotencyConflict) as retry:
        replay_or_execute(
            idempotency_key="audit-failure-key",
            operation="materialize_asset",
            target="silver/orders",
            execute=execute,
        )
    assert retry.value.detail == {"error": "idempotency_outcome_unknown"}
    assert calls == ["provider"]


def test_local_rate_limit_capacity_preserves_live_limits_and_expires(monkeypatch) -> None:
    """Many new subjects cannot evict a live principal and reset its allowance."""
    from fastapi import HTTPException

    from phlo_api.api import operation_controls as controls

    monkeypatch.delenv("PHLO_API_OPERATION_CONTROLS_DB_URL", raising=False)
    monkeypatch.setenv("PHLO_API_RATE_LIMIT_MUTATION", "1")
    # The boundary logic is independent of the production cap; a small cap keeps
    # the test fast without weakening what it proves.
    monkeypatch.setattr(controls, "RATE_BUCKET_CAP", 32)
    controls._RATE_LIMITS.clear()
    clock = [100.0]
    monkeypatch.setattr(controls, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    try:
        for index in range(controls.RATE_BUCKET_CAP):
            controls.enforce_rate_limit(str(index), "bounded")
        with pytest.raises(HTTPException) as capacity:
            controls.enforce_rate_limit("overflow", "bounded")
        assert capacity.value.status_code == 429
        with pytest.raises(HTTPException):
            controls.enforce_rate_limit("0", "bounded")
        assert len(controls._RATE_LIMITS) == controls.RATE_BUCKET_CAP
        clock[0] += 60.001
        controls.enforce_rate_limit("overflow", "bounded")
        assert len(controls._RATE_LIMITS) == 1
    finally:
        controls._RATE_LIMITS.clear()


@pytest.mark.parametrize("use_async", [False, True])
@pytest.mark.parametrize("rejection", [MutationRejected, MutationDeferred])
def test_rejection_retry_policy_preserves_key_binding(
    monkeypatch, tmp_path, use_async, rejection
) -> None:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))

    def replay(target, execute):
        kwargs = {
            "idempotency_key": "bound-key",
            "operation": "maintenance.apply",
            "target": target,
            "exclusion_target": target,
        }
        if use_async:

            async def execute_async():
                return execute()

            return asyncio.run(replay_or_execute_async(**kwargs, execute=execute_async))
        return replay_or_execute(**kwargs, execute=execute)

    def refused():
        raise rejection(status_code=409, detail="Not submitted")

    with pytest.raises(rejection):
        replay("full-plan-id", refused)
    with pytest.raises(IdempotencyConflict) as rebound:
        replay("different-plan-id", lambda: pytest.fail("Rebound key executed"))
    assert rebound.value.detail == {"error": "idempotency_key_conflict"}
    if rejection is MutationDeferred:
        assert replay("full-plan-id", lambda: {"ok": True}) == {"ok": True}
        assert replay("full-plan-id", lambda: pytest.fail("Executed twice")) == {"ok": True}
    else:
        with pytest.raises(IdempotencyConflict) as failed:
            replay("full-plan-id", lambda: pytest.fail("Rejected mutation retried"))
        assert failed.value.detail == {"error": "idempotency_outcome_failed"}


def test_a_missing_orchestrator_does_not_lock_the_run(monkeypatch, tmp_path) -> None:
    """Nothing was started, so the same run may be asked for again once there is one."""
    from phlo_api.observatory_api import dagster

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))

    class Launcher:
        async def terminate(self, **_kwargs):
            return SimpleNamespace(
                to_dict=lambda: {
                    "operation": "cancel_run",
                    "dry_run": False,
                    "accepted": True,
                    "status": "CANCELING",
                    "message": "Asked to stop.",
                }
            )

    def missing():
        raise ImportError("Orchestrator run operations needs a provider")

    async def execute():
        return (await dagster.cancel_run("run-1", dagster.CancelRunRequest())).model_dump()

    def cancel(key: str):
        return asyncio.run(
            replay_or_execute_async(
                idempotency_key=key,
                operation="cancel_run",
                target="run-1",
                exclusion_target="run-1",
                execute=execute,
            )
        )

    monkeypatch.setattr(dagster, "_dagster_operations", missing)
    with pytest.raises(HTTPException) as refused:
        cancel("first")
    assert refused.value.status_code == 503
    monkeypatch.setattr(dagster, "_dagster_operations", Launcher)
    assert cancel("second")["accepted"]


@pytest.mark.parametrize("use_async", [False, True])
def test_local_unknown_excludes_other_keys_and_payloads(monkeypatch, tmp_path, use_async) -> None:
    """Uncertainty fences a resource, not just one actor's request digest."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))

    def replay(**kwargs):
        if use_async:
            execute = kwargs["execute"]

            async def execute_async():
                return execute()

            return asyncio.run(replay_or_execute_async(**{**kwargs, "execute": execute_async}))
        return replay_or_execute(**kwargs)

    def lost_response():
        raise TimeoutError("Provider response lost")

    with pytest.raises(TimeoutError):
        replay(
            idempotency_key="first",
            operation="merge",
            target="actor-a:payload-a",
            exclusion_target="prod:main",
            execute=lost_response,
        )
    with pytest.raises(IdempotencyConflict) as conflict:
        replay(
            idempotency_key="second",
            operation="merge",
            target="actor-b:payload-b",
            exclusion_target="prod:main",
            execute=lambda: pytest.fail("Repeated uncertain effect"),
        )
    assert conflict.value.detail == {"error": "operation_unknown"}
    with pytest.raises(IdempotencyConflict) as binding:
        replay(
            idempotency_key="first",
            operation="merge",
            target="actor-a:changed-payload",
            exclusion_target="staging:main",
            execute=lambda: pytest.fail("Rebound key"),
        )
    assert binding.value.detail == {"error": "idempotency_key_conflict"}


def test_multiworker_local_startup_warns(monkeypatch, caplog) -> None:
    from phlo_api.api.operation_controls import initialize_operation_controls

    monkeypatch.delenv("PHLO_API_OPERATION_CONTROLS_DB_URL", raising=False)
    monkeypatch.setenv("WEB_CONCURRENCY", "2")
    initialize_operation_controls()
    assert "one worker and one replica" in caplog.text


def test_configured_shared_store_never_falls_back_on_outage(monkeypatch, tmp_path) -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from phlo.plugins.observatory_settings import StorageUnavailableError

    from phlo_api.main import _storage_error_handler

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setenv(
        "PHLO_API_OPERATION_CONTROLS_DB_URL", "postgresql://secret:password@127.0.0.1:1/missing"
    )
    monkeypatch.setenv("PHLO_API_OPERATION_CONTROLS_NAMESPACE", "outage-proof")
    app = FastAPI()
    app.add_exception_handler(StorageUnavailableError, _storage_error_handler)

    @app.post("/mutate")
    def mutate():
        return replay_or_execute(
            idempotency_key="outage",
            operation="launch",
            target="job",
            execute=lambda: pytest.fail("Provider ran without shared storage"),
        )

    response = TestClient(app).post("/mutate")
    assert response.status_code == 503
    assert "password" not in response.text
    assert "secret" not in response.text
    assert not (tmp_path / ".phlo" / "state" / "operations.sqlite").exists()


@pytest.mark.parametrize("state", ["pending", "unknown"])
@pytest.mark.parametrize("identity", ["outcome-target", "resource-exclusion"])
def test_reclamation_guard_refuses_unresolved_outcomes_and_exclusions(
    tmp_path, monkeypatch, state, identity
):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    claim = operation_controls._claim_idempotency_key(
        key_hash="retained",
        operation="write",
        target="outcome-target",
        exclusion_target="resource-exclusion",
    )
    assert claim.claimed
    if state == "unknown":
        operation_controls._fail_idempotency_claim(
            key_hash="retained", operation="write", target="outcome-target"
        )
    with (
        pytest.raises(IdempotencyConflict, match="reclamation_requires_resolved_mutations"),
        operation_controls.reclamation_guard([("write", identity)]),
    ):
        pytest.fail("Unresolved inputs were disposed")
    conn = operation_controls._idempotency_connection()
    try:
        assert (
            conn.execute("SELECT state FROM operations WHERE key_hash='retained'").fetchone()[0]
            == state
        )
    finally:
        conn.close()


def test_reclamation_guard_serializes_competing_claim_before_provider_io(tmp_path, monkeypatch):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    started, provider = threading.Event(), threading.Event()
    errors = []

    def launch():
        started.set()
        try:
            replay_or_execute(
                idempotency_key="new",
                operation="write",
                target="new-outcome",
                exclusion_target="resource",
                execute=lambda: provider.set() or {"ok": True},
            )
        except Exception as exc:
            errors.append(exc)

    with operation_controls.reclamation_guard([("write", "resource")]):
        thread = threading.Thread(target=launch)
        thread.start()
        assert started.wait(1)
        assert not provider.wait(0.2)
    thread.join(3)
    assert not thread.is_alive() and not errors
    assert provider.is_set()


def test_reclamation_guard_never_falls_back_when_shared_evidence_is_unavailable(
    tmp_path, monkeypatch
):
    from phlo.plugins.observatory_settings import StorageUnavailableError

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setenv("PHLO_API_OPERATION_CONTROLS_DB_URL", "postgresql://127.0.0.1:1/missing")
    monkeypatch.setenv("PHLO_API_OPERATION_CONTROLS_NAMESPACE", "reclaim-outage")
    with (
        pytest.raises(StorageUnavailableError),
        operation_controls.reclamation_guard([("write", "resource")]),
    ):
        pytest.fail("Storage outage authorized disposal")
    assert not (tmp_path / ".phlo/state/operations.sqlite").exists()


@pytest.mark.parametrize(
    "created,now,allowed",
    [
        ("2024-10-01T12:00:00+00:00", "2025-10-01T11:59:59.999999+00:00", False),
        ("2024-10-01T12:00:00+00:00", "2025-10-01T12:00:00+00:00", True),
        ("2024-02-29T12:00:00+00:00", "2025-03-01T11:59:59.999999+00:00", False),
        ("2024-02-29T12:00:00+00:00", "2025-03-01T12:00:00+00:00", True),
    ],
)
def test_payload_retention_calendar_anniversary_is_inclusive_and_conservative_on_leap_day(
    monkeypatch, created, now, allowed
):
    from phlo.plugins.observatory_settings import OperationalSettings

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromisoformat(now)

    monkeypatch.setattr(operation_controls, "datetime", Clock)
    monkeypatch.setattr(
        operation_controls,
        "get_operational_settings",
        lambda: OperationalSettings(**{"audit.retention_years": 1}),
    )
    if allowed:
        operation_controls.validate_payload_retention(created)
    else:
        with pytest.raises(IdempotencyConflict, match="retention_minimum_not_elapsed") as rejected:
            operation_controls.validate_payload_retention(created)
        expected_date = (
            "2025-03-01T12:00:00+00:00" if "02-29" in created else "2025-10-01T12:00:00+00:00"
        )
        assert expected_date in rejected.value.detail["message"]
        assert "1 calendar year" in rejected.value.detail["message"]


@pytest.mark.parametrize("created", ["not-a-date", "2024-01-01T00:00:00", None])
def test_payload_retention_malformed_dates_fail_closed_even_without_minimum(monkeypatch, created):
    from phlo.plugins.observatory_settings import OperationalSettings, StorageUnavailableError

    monkeypatch.setattr(
        operation_controls, "get_operational_settings", lambda: OperationalSettings()
    )
    with pytest.raises(StorageUnavailableError):
        operation_controls.validate_payload_retention(created)
