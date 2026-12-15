"""Contract for the read-only security advisor: check results and the provider seam.

Provider packages build ``AdvisorCheck`` results from the project facts in
``AdvisorContext``; nothing here reads files or contacts a service. The runner
that gathers facts and renders the report lives in
``phlo.cli.commands.security_advisor``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol

# PHLO_ENVIRONMENT values that mean a developer's own stack.
DEVELOPMENT_ENVIRONMENTS = frozenset({"", "dev", "development", "local", "test"})


class AdvisorState(StrEnum):
    """Outcome of one check: ``info`` and ``warn`` mean the option is left off."""

    OK = "ok"
    INFO = "info"
    WARN = "warn"
    NOT_APPLICABLE = "not_applicable"


@dataclass(frozen=True)
class AdvisorCheck:
    """One advisor result with the exact way to turn the option on."""

    id: str
    state: AdvisorState
    message: str
    fix: str | None = None
    details: dict[str, Any] = field(default_factory=dict)
    source: str = "core"

    def to_payload(self) -> dict[str, Any]:
        """Return a JSON-serializable dict describing this check."""
        payload: dict[str, Any] = {
            "id": self.id,
            "state": self.state.value,
            "message": self.message,
            "source": self.source,
        }
        if self.fix:
            payload["fix"] = self.fix
        if self.details:
            payload["details"] = self.details
        return payload


def ok(check_id: str, message: str, *, source: str = "core") -> AdvisorCheck:
    """Build a passing result."""
    return AdvisorCheck(check_id, AdvisorState.OK, message, source=source)


def not_applicable(check_id: str, message: str, *, source: str = "core") -> AdvisorCheck:
    """Build a result for a check whose service is not part of this stack."""
    return AdvisorCheck(check_id, AdvisorState.NOT_APPLICABLE, message, source=source)


def finding(
    check_id: str,
    severity: AdvisorState,
    message: str,
    fix: str | None = None,
    *,
    details: dict[str, Any] | None = None,
    source: str = "core",
) -> AdvisorCheck:
    """Build a result for an option left off, at ``info`` or ``warn`` severity."""
    if severity not in (AdvisorState.INFO, AdvisorState.WARN):
        raise ValueError("a finding is info or warn")
    return AdvisorCheck(check_id, severity, message, fix, details or {}, source)


@dataclass(frozen=True)
class AdvisorContext:
    """Read-only facts about the project that checks inspect."""

    project_root: Path
    phlo_dir: Path
    services: frozenset[str]
    compose: Mapping[str, Any]
    env: Mapping[str, str]
    exposed_ports: Mapping[str, tuple[str, ...]]
    regulated: bool
    project: Mapping[str, Any]
    secrets_path: Path

    @property
    def exposed(self) -> bool:
        """Return whether any host port is published beyond loopback."""
        return bool(self.exposed_ports)

    def severity_by_exposure(self) -> AdvisorState:
        """Return ``warn`` when host ports are reachable from the network, else ``info``."""
        return AdvisorState.WARN if self.exposed else AdvisorState.INFO

    @property
    def hardening_expected(self) -> bool:
        """Whether the project says it needs hardening: regulated mode, or a
        PHLO_ENVIRONMENT that is not a development one (for example production)."""
        environment = str(self.env.get("PHLO_ENVIRONMENT", "development")).strip().lower()
        return self.regulated or environment not in DEVELOPMENT_ENVIRONMENTS

    def severity_for_gap(self) -> AdvisorState:
        """Severity of a security option left off: ``warn`` when it matters here.

        That is when host ports are reachable from the network, or the project
        is regulated or not a development environment. On a developer's own
        loopback stack the option stays ``info``: hardening is opt-in.
        """
        return AdvisorState.WARN if self.exposed or self.hardening_expected else AdvisorState.INFO


class SecurityAdvisorProvider(Protocol):
    """Provider-owned checks; must be read-only and must not contact a live service."""

    def advise(self, context: AdvisorContext) -> Sequence[AdvisorCheck]: ...


__all__ = [
    "DEVELOPMENT_ENVIRONMENTS",
    "AdvisorCheck",
    "AdvisorContext",
    "AdvisorState",
    "SecurityAdvisorProvider",
    "finding",
    "not_applicable",
    "ok",
]
