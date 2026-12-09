"""Tests for required durable audit delivery.

Required events must reach at least one successful durable replica sink;
logging-only and memory-backed sinks do not qualify, sink failure propagates
(fail closed for allowed mutations), and development logging stays
best-effort.
"""

from __future__ import annotations

import pytest

from phlo.audit.events import (
    AuditEventEmitter,
    AuditPersistenceError,
    CanonicalAuditEvent,
    LoggingAuditSink,
)
from phlo.capabilities.interfaces import AuthPrincipal, ResourceRef
from phlo.compliance.audit import InMemoryAuditStore, TamperEvidentAuditSink
from phlo.security.enforcement import enforce
from tests.support import stubbed_enforcement_context


class DurableSink:
    is_durable = True

    def __init__(self) -> None:
        self.events: list[CanonicalAuditEvent] = []

    def write(self, event: CanonicalAuditEvent) -> None:
        self.events.append(event)


class FailingDurableSink:
    is_durable = True

    def write(self, event: CanonicalAuditEvent) -> None:
        raise RuntimeError("database unavailable")


def _event() -> CanonicalAuditEvent:
    return CanonicalAuditEvent(event_type="authorization", surface="phlo-api")


def test_required_delivery_appends_to_durable_sink() -> None:
    emitter = AuditEventEmitter("phlo-api")
    sink = DurableSink()
    emitter.add_sink(sink)
    event = _event()

    emitter.emit(event, require_durable=True)

    assert sink.events == [event]


def test_required_delivery_rejects_logging_only_configuration() -> None:
    emitter = AuditEventEmitter("phlo-api")
    emitter.add_sink(LoggingAuditSink())

    with pytest.raises(AuditPersistenceError, match="no durable audit sink"):
        emitter.emit(_event(), require_durable=True)


def test_required_delivery_propagates_durable_sink_failure() -> None:
    emitter = AuditEventEmitter("phlo-api")
    emitter.add_sink(FailingDurableSink())

    with pytest.raises(AuditPersistenceError, match="durable audit persistence failed"):
        emitter.emit(_event(), require_durable=True)


def test_required_delivery_accepts_one_successful_durable_replica() -> None:
    emitter = AuditEventEmitter("phlo-api")
    sink = DurableSink()
    emitter.add_sink(FailingDurableSink())
    emitter.add_sink(sink)
    event = _event()

    emitter.emit(event, require_durable=True)

    assert sink.events == [event]


def test_development_logging_remains_best_effort() -> None:
    emitter = AuditEventEmitter("phlo-api")
    emitter.add_sink(FailingDurableSink())

    emitter.emit(_event())


def test_memory_backed_audit_sink_cannot_satisfy_durable_delivery() -> None:
    emitter = AuditEventEmitter("phlo-api")
    emitter.add_sink(TamperEvidentAuditSink(InMemoryAuditStore()))

    with pytest.raises(AuditPersistenceError, match="no durable audit sink"):
        emitter.emit(_event(), require_durable=True)


def test_required_audit_failure_fails_closed_for_allowed_mutation() -> None:
    emitter = AuditEventEmitter("core")
    emitter.add_sink(FailingDurableSink())

    with stubbed_enforcement_context(emitter=emitter):
        result = enforce(
            principal=AuthPrincipal(subject="operator", principal_type="user", groups=()),
            action="dataset.delete",
            resource=ResourceRef(resource_type="dataset", resource_id="orders"),
            surface="phlo-api",
            require_durable_audit=True,
        )

    assert result.variant == "error"
    assert result.reason_code == "audit_persistence_failed"


def test_postgres_audit_sink_refuses_to_seal_without_a_key() -> None:
    from phlo.compliance.audit.store import PostgresAuditSink

    with pytest.raises(RuntimeError, match="PHLO_AUDIT_HMAC_KEY"):
        PostgresAuditSink("postgresql://unused", None).write(_event())


def test_opt_in_audit_adds_the_durable_sink(monkeypatch) -> None:
    from phlo.compliance.audit import store
    from phlo.security import enforcement, mode

    sink = DurableSink()
    monkeypatch.setattr(store, "durable_audit_sink", lambda: sink)
    monkeypatch.setattr(mode, "audit_enabled", lambda: True)
    enforcement.EnforcementContext.reset_instance()
    try:
        emitter = enforcement.EnforcementContext.get_instance().audit_emitter
        emitter.emit(_event(), require_durable=True)
    finally:
        enforcement.EnforcementContext.reset_instance()
    assert len(sink.events) == 1


def test_audit_off_keeps_logging_only(monkeypatch) -> None:
    from phlo.security import enforcement, mode

    monkeypatch.setattr(mode, "audit_enabled", lambda: False)
    enforcement.EnforcementContext.reset_instance()
    try:
        emitter = enforcement.EnforcementContext.get_instance().audit_emitter
        with pytest.raises(AuditPersistenceError, match="no durable audit sink"):
            emitter.emit(_event(), require_durable=True)
    finally:
        enforcement.EnforcementContext.reset_instance()
