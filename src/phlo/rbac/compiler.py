"""Governance backend compiler interface and implementations.

This module provides the base compiler interface for converting canonical
RBAC policies into backend-native artifacts.
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass

from phlo.capabilities.interfaces import AccessPolicy, GovernanceBackend
from phlo.rbac.models import (
    BackendArtifact,
    CanonicalRBAC,
    PolicyChange,
    PolicyEffect,
    PolicyRule,
    SyncPlan,
    VerifyResult,
)

_SQL_IDENTIFIER_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_.]*$")
_SQL_RESOURCE_PATTERN_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_.%*]*$")
_SQL_PRIVILEGE_RE = re.compile(r"^[A-Z][A-Z ]*$")


def _validate_sql_identifier(value: str, label: str) -> str:
    """Validate that *value* is a safe SQL identifier (no wildcards)."""
    if not _SQL_IDENTIFIER_RE.match(value):
        raise ValueError(f"Unsafe {label}: {value!r}")
    return value


def _validate_sql_resource_pattern(value: str, label: str = "resource_pattern") -> str:
    """Validate a resource pattern that may contain wildcards.

    Wildcards (``%``, ``*``) are only permitted in the final dot-separated segment.
    """
    if value in {"*", "%"}:
        return value
    if not _SQL_RESOURCE_PATTERN_RE.match(value):
        raise ValueError(f"Unsafe {label}: {value!r}")
    segments = value.split(".")
    for segment in segments[:-1]:
        if "%" in segment or "*" in segment:
            raise ValueError(f"Wildcards only allowed in final segment of {label}: {value!r}")
    return value


def _validate_sql_privilege(value: str) -> str:
    """Validate that *value* is a safe SQL privilege keyword (e.g. ``SELECT``, ``ALL PRIVILEGES``)."""
    if not _SQL_PRIVILEGE_RE.match(value):
        raise ValueError(f"Unsafe privilege: {value!r}")
    return value


@dataclass
class CompilerContext:
    """Context passed to compilers during planning and apply."""

    backend_name: str
    managed_prefix: str = "phlo_"
    # The folders that hold tables, as `<root>/<schema>/<table>`: one for each table store.
    table_roots: tuple[str, ...] = ("s3://lake/warehouse",)


def project_context(backend_name: str) -> CompilerContext:
    """What a compiler needs to know of the project: where its table stores keep their files."""
    from phlo.capabilities.interfaces import TableFolderStore
    from phlo.capabilities.registry import get_capability_registry

    stores = [spec.provider for spec in get_capability_registry().list("table_store")]
    roots = {
        store.table_root().replace("s3a://", "s3://").rstrip("/")
        for store in stores
        if isinstance(store, TableFolderStore)
    }
    in_buckets = tuple(sorted(root for root in roots if root.startswith("s3://")))
    if not in_buckets:
        return CompilerContext(backend_name=backend_name)
    return CompilerContext(backend_name=backend_name, table_roots=in_buckets)


# How the API names what a route is for, such as `env=sandbox|table_name=silver.orders`.
# No table, bucket or branch is called that, so these policies grant nothing elsewhere.
_API_RESOURCE = re.compile(r"[a-z_]+=")
# How a command names itself, such as `cli:services.start` or `dbt:dbt.run`. The command
# checks these policies, and nothing that a service keeps has a colon in its name.
_COMMAND = re.compile(r"[a-z_*]+:")


class GovernanceCompiler(ABC):
    """Abstract base class for governance backend compilers.

    Each compiler converts canonical RBAC policies into backend-native
    artifacts (SQL grants, IAM policies, Hasura permissions, etc.).
    """

    def __init__(self, backend: GovernanceBackend | None = None):
        """Initialize the compiler with an optional backend for apply and verify."""
        self._backend = backend

    @property
    @abstractmethod
    def backend_name(self) -> str:
        """Return the name of the backend this compiler targets."""

    @abstractmethod
    def supports_action(self, action: str) -> bool:
        """Return True when this compiler handles the canonical action (e.g. "table.read")."""

    def policy_applicability(self, action: str, resource_type: str) -> str:
        """Return whether this backend can compile a policy pair."""
        return "backend" if self.supports_action(action) else "unsupported"

    def applicability_of(self, policy: PolicyRule) -> str:
        """Return who enforces a policy. One that names an API route or a command is theirs."""
        pattern = policy.resource_id_pattern
        if _API_RESOURCE.match(pattern) or _COMMAND.match(pattern):
            return "surface"
        if (policy.resource_type, pattern) == ("project",) * 2:
            return "surface"
        return self.policy_applicability(policy.action, policy.resource_type)

    def takes_no_rules(self) -> str | None:
        """Why this service cannot hold rules of its own at all, or None when it can."""
        return None

    def left_to_do(self) -> tuple[str, ...]:
        """What someone still has to do before changed rules count."""
        ask = getattr(self._backend, "left_to_do", None)
        return tuple(ask()) if callable(ask) else ()

    def wanted(
        self, rbac: CanonicalRBAC, context: CompilerContext
    ) -> tuple[list[BackendArtifact], tuple[str, ...]]:
        """What this service should hold now, and what the rules name that it does not have.

        A rule for a table that lives in another service is not this one's to keep.
        """
        artifacts = self.compile(rbac, context)
        ask = getattr(self._backend, "not_here", None)
        if not callable(ask):
            return artifacts, ()
        resources = {str(artifact.metadata.get("resource", "")) for artifact in artifacts}
        absent = {name: why for name in sorted(resources) if (why := ask(name))}
        kept = [
            artifact
            for artifact in artifacts
            if str(artifact.metadata.get("resource", "")) not in absent
        ]
        return kept, tuple(absent.values())

    @abstractmethod
    def compile(
        self,
        rbac: CanonicalRBAC,
        context: CompilerContext,
    ) -> list[BackendArtifact]:
        """Compile the canonical RBAC model into artifacts describing desired backend state."""

    def plan(
        self,
        rbac: CanonicalRBAC,
        context: CompilerContext,
    ) -> SyncPlan:
        """Create a sync plan by comparing desired vs actual state."""
        desired, notes = self.wanted(rbac, context)
        current = self.read_current_state(context)

        desired_by_name = {a.name: a for a in desired}
        current_by_name = {a.name: a for a in current}

        changes: list[PolicyChange] = []

        for name, artifact in desired_by_name.items():
            if name not in current_by_name:
                changes.append(
                    PolicyChange(
                        change_type="create",
                        backend=self.backend_name,
                        artifact=artifact,
                    )
                )

        for name, artifact in current_by_name.items():
            if name not in desired_by_name:
                changes.append(
                    PolicyChange(
                        change_type="delete",
                        backend=self.backend_name,
                        artifact=artifact,
                    )
                )

        return SyncPlan(
            version_hash=rbac.version_hash or "",
            backend=self.backend_name,
            changes=tuple(changes),
            notes=notes,
        )

    def apply(
        self,
        plan: SyncPlan,
        context: CompilerContext,
    ) -> tuple[list[str], list[str]]:
        """Apply the planned changes; return the names applied and the errors."""
        applied: list[str] = []
        errors: list[str] = []

        for change in plan.changes:
            try:
                self._apply_generic_policy_change(change)
                applied.append(change.artifact.name)
            except Exception as e:
                errors.append(f"Failed to apply {change.artifact.name}: {e}")

        return applied, errors

    def verify(
        self,
        rbac: CanonicalRBAC,
        context: CompilerContext,
    ) -> VerifyResult:
        """Verify backend state matches desired state."""
        desired, notes = self.wanted(rbac, context)
        current = self.read_current_state(context)

        desired_by_name = {d.name: d for d in desired}
        current_by_name = {c.name: c for c in current}

        missing = [desired_by_name[n] for n in desired_by_name if n not in current_by_name]
        extra = [current_by_name[n] for n in current_by_name if n not in desired_by_name]

        return VerifyResult(
            backend=self.backend_name,
            in_sync=len(missing) == 0 and len(extra) == 0,
            missing=tuple(missing),
            extra=tuple(extra),
            mismatched=(),
            notes=notes,
        )

    @abstractmethod
    def read_current_state(
        self,
        context: CompilerContext,
    ) -> list[BackendArtifact]:
        """Read the artifacts currently managed on the backend."""

    def _matches_managed(
        self,
        name: str,
        context: CompilerContext,
    ) -> bool:
        """Check if an artifact name is managed by phlo."""
        return name.startswith(context.managed_prefix)

    def _artifact_equivalent(
        self,
        desired: BackendArtifact,
        current: BackendArtifact,
    ) -> bool:
        """Return whether a same-named observed artifact satisfies the
        desired one. The default compares rendered statement content;
        compilers may add binding checks (e.g. group attachment)."""
        return desired.statement == current.statement

    def _apply_generic_policy_change(
        self,
        change: PolicyChange,
    ) -> None:
        """Apply a change through the generic governance backend protocol."""
        if self._backend is None:
            raise RuntimeError(f"No {self.backend_name} governance backend registered")

        if change.change_type == "create":
            self._backend.apply_policy(policy=self._artifact_to_access_policy(change.artifact))
            return

        if change.change_type == "delete":
            self._backend.revoke_policy(policy_id=change.artifact.name)

    def _artifact_to_access_policy(self, artifact: BackendArtifact) -> AccessPolicy:
        """Convert a backend artifact into the generic governance policy shape."""
        action = artifact.metadata.get("permission_type") or artifact.metadata.get(
            "privilege", "SELECT"
        )
        resource = artifact.metadata.get("resource") or artifact.metadata.get(
            "table", artifact.name
        )
        effect = "DENY" if artifact.metadata.get("effect") == "deny" else "ALLOW"

        return AccessPolicy(
            policy_id=artifact.name,
            principal=artifact.metadata.get("role", artifact.name),
            table_pattern=resource,
            action=action,
            effect=effect,
            columns=None,
            row_filter=None,
            data_masking=None,
        )

    def _ensure_supported_policy_effect(self, policy: PolicyRule) -> None:
        """Fail loudly when the canonical model uses unsupported effects or ABAC constraints."""
        if policy.effect != PolicyEffect.ALLOW:
            raise ValueError(
                f"Backend {self.backend_name!r} does not support canonical "
                f"{policy.effect.value!r} policies. Policy: {policy.policy_id}"
            )
        if policy.principal_attributes or policy.resource_attributes:
            raise ValueError(
                f"Backend {self.backend_name!r} cannot enforce attribute-scoped policy "
                f"{policy.policy_id!r} as an unconditional grant."
            )
