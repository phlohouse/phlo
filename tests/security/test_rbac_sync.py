"""Tests for RBAC sync controller.

Drives SyncController with fake loaders and compilers to pin plan, sync,
and verify behavior: dry-run applies nothing, apply errors are
reported rather than raised, and unknown backends are refused.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest

from phlo.rbac.compiler import CompilerContext, GovernanceCompiler, project_context
from phlo.rbac.models import (
    BackendArtifact,
    CanonicalRBAC,
    PoliciesConfig,
    PolicyChange,
    RolesConfig,
    SyncPlan,
    VerifyResult,
)
from phlo.rbac.sync import SyncController

if TYPE_CHECKING:
    from pathlib import Path


def _make_rbac() -> CanonicalRBAC:
    roles = RolesConfig.from_dict({"version": 1, "roles": {"admin": {"inherits": []}}})
    policies = PoliciesConfig.from_dict(
        {
            "version": 1,
            "policies": [
                {
                    "policy_id": "p1",
                    "effect": "allow",
                    "principal": {"roles": ["admin"]},
                    "action": "table.read",
                    "resource": {"type": "table", "id_pattern": "*"},
                },
            ],
        }
    )
    return CanonicalRBAC.from_configs(roles, policies)


_ARTIFACT = BackendArtifact(
    backend="fake",
    artifact_type="grant",
    name="phlo_admin_grant",
    statement="GRANT SELECT ON *",
)
_CHANGE = PolicyChange(
    change_type="create",
    backend="fake",
    artifact=_ARTIFACT,
)


class _FakeLoader:
    def __init__(self, rbac: CanonicalRBAC) -> None:
        self._rbac = rbac

    def load(self) -> CanonicalRBAC:
        return self._rbac

    def validate(self) -> tuple[bool, list[str]]:
        return True, []


class _FakeCompiler(GovernanceCompiler):
    """Minimal compiler for injection via constructor."""

    def __init__(
        self,
        *,
        plan_result: SyncPlan | None = None,
        plan_error: Exception | None = None,
        apply_result: tuple[list[str], list[str]] | None = None,
        apply_error: Exception | None = None,
        verify_result: VerifyResult | None = None,
        verify_error: Exception | None = None,
    ) -> None:
        super().__init__(backend=None)
        self._plan_result = plan_result
        self._plan_error = plan_error
        self._apply_result = apply_result or ([], [])
        self._apply_error = apply_error
        self._verify_result = verify_result
        self._verify_error = verify_error
        self.plan_called = False
        self.apply_called = False

    @property
    def backend_name(self) -> str:
        return "fake"

    def supports_action(self, action: str) -> bool:
        return True

    def compile(self, rbac: CanonicalRBAC, context: CompilerContext) -> list[BackendArtifact]:
        return []

    def read_current_state(self, context: CompilerContext) -> list[BackendArtifact]:
        return []

    def plan(self, rbac: CanonicalRBAC, context: CompilerContext) -> SyncPlan:
        self.plan_called = True
        if self._plan_error:
            raise self._plan_error
        if self._plan_result is not None:
            return self._plan_result
        return SyncPlan(version_hash="abc", backend="fake", changes=())

    def apply(self, plan: SyncPlan, context: CompilerContext) -> tuple[list[str], list[str]]:
        self.apply_called = True
        if self._apply_error:
            raise self._apply_error
        return self._apply_result

    def verify(self, rbac: CanonicalRBAC, context: CompilerContext) -> VerifyResult:
        if self._verify_error:
            raise self._verify_error
        if self._verify_result is not None:
            return self._verify_result
        return VerifyResult(backend="fake", in_sync=True)


# -------------------------------------------------------------------
# Tests
# -------------------------------------------------------------------


def test_plan_returns_plans_from_compilers() -> None:
    rbac = _make_rbac()
    plan = SyncPlan(version_hash="h1", backend="fake", changes=(_CHANGE,))
    compiler = _FakeCompiler(plan_result=plan)
    ctrl = SyncController(loader=_FakeLoader(rbac), compilers={"fake": compiler})

    result = ctrl.plan(backends=["fake"])

    assert "fake" in result
    assert result["fake"] is plan
    assert compiler.plan_called


def test_unknown_backend_is_refused() -> None:
    ctrl = SyncController(loader=_FakeLoader(_make_rbac()), compilers={})

    for act in (ctrl.plan, ctrl.sync, ctrl.verify):
        with pytest.raises(ValueError, match="Unknown backend 'nonexistent'"):
            act(backends=["nonexistent"])


def test_plan_keeps_the_error_of_a_backend_that_fails() -> None:
    compiler = _FakeCompiler(plan_error=RuntimeError("connection lost"))
    ctrl = SyncController(loader=_FakeLoader(_make_rbac()), compilers={"fake": compiler})

    assert ctrl.plan(backends=["fake"])["fake"].errors == ("connection lost",)


def test_sync_applies_changes() -> None:
    rbac = _make_rbac()
    plan = SyncPlan(version_hash="h1", backend="fake", changes=(_CHANGE,))
    compiler = _FakeCompiler(
        plan_result=plan,
        apply_result=(["phlo_admin_grant"], []),
    )
    ctrl = SyncController(loader=_FakeLoader(rbac), compilers={"fake": compiler})

    result = ctrl.sync(backends=["fake"])

    assert result["fake"].success is True
    assert result["fake"].applied_count == 1
    assert result["fake"].failed_count == 0
    assert compiler.apply_called


def test_sync_dry_run_does_not_apply() -> None:
    rbac = _make_rbac()
    plan = SyncPlan(version_hash="h1", backend="fake", changes=(_CHANGE,))
    compiler = _FakeCompiler(plan_result=plan)
    ctrl = SyncController(loader=_FakeLoader(rbac), compilers={"fake": compiler})

    result = ctrl.sync(backends=["fake"], dry_run=True)

    assert result["fake"].success is True
    assert result["fake"].applied_count == 0
    assert not compiler.apply_called


def test_sync_handles_apply_error() -> None:
    rbac = _make_rbac()
    plan = SyncPlan(version_hash="h1", backend="fake", changes=(_CHANGE,))
    compiler = _FakeCompiler(
        plan_result=plan,
        apply_error=RuntimeError("connection lost"),
    )
    ctrl = SyncController(loader=_FakeLoader(rbac), compilers={"fake": compiler})

    result = ctrl.sync(backends=["fake"])

    assert result["fake"].success is False
    assert "connection lost" in result["fake"].errors[0]


def test_verify_returns_results() -> None:
    rbac = _make_rbac()
    vr = VerifyResult(backend="fake", in_sync=False, missing=(_ARTIFACT,))
    compiler = _FakeCompiler(verify_result=vr)
    ctrl = SyncController(loader=_FakeLoader(rbac), compilers={"fake": compiler})

    result = ctrl.verify(backends=["fake"])

    assert result["fake"] is vr
    assert result["fake"].in_sync is False
    assert len(result["fake"].missing) == 1


def test_verify_records_failed_backend_as_out_of_sync() -> None:
    """A backend whose verification raises is a failed result, not omitted."""
    rbac = _make_rbac()
    compiler = _FakeCompiler(verify_error=RuntimeError("inspection timed out"))
    ctrl = SyncController(loader=_FakeLoader(rbac), compilers={"fake": compiler})

    result = ctrl.verify(backends=["fake"])

    assert "fake" in result
    assert result["fake"].in_sync is False
    assert "inspection timed out" in (result["fake"].error or "")


def test_a_service_that_takes_no_rules_is_a_note_unless_it_was_named(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A lake's Trino refused every grant, so the documented rule never synced."""
    ctrl = SyncController(loader=_FakeLoader(_make_rbac()))
    monkeypatch.setattr(ctrl, "_present", lambda: ["trino"])

    synced, verified = ctrl.sync()["trino"], ctrl.verify()["trino"]
    assert synced.success and verified.in_sync and not ctrl.plan()["trino"].errors
    assert "takes no grants" in synced.notes[0]
    assert "access_policies" in verified.notes[0]

    assert not ctrl.sync(backends=["trino"])["trino"].success
    assert not ctrl.verify(backends=["trino"])["trino"].in_sync
    assert "takes no grants" in ctrl.plan(backends=["trino"])["trino"].errors[0]


def test_only_services_that_the_project_runs_are_synced(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A pond or puddle with Trino's package installed failed for want of a Trino."""
    ctrl = SyncController(loader=_FakeLoader(_make_rbac()))
    (tmp_path / "not-set-up").mkdir()
    monkeypatch.chdir(tmp_path / "not-set-up")
    assert ctrl._present() == ctrl.list_available_backends()

    monkeypatch.chdir(tmp_path)
    (tmp_path / "phlo.yaml").write_text("name: shop\ninfrastructure:\n  container_backend: none\n")
    assert ctrl._present() == []

    (tmp_path / ".phlo").mkdir()
    (tmp_path / ".phlo" / "docker-compose.yml").write_text("services:\n  postgres: {}\n")
    assert ctrl._present() == ["postgres"]


def test_a_service_whose_package_did_not_load_is_not_in_sync(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Passing it over would report rules as kept that nobody looked at."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("phlo.capabilities.registry.CapabilityRegistry.list", lambda *_: [])
    (tmp_path / ".phlo").mkdir()
    (tmp_path / ".phlo" / "docker-compose.yml").write_text("services:\n  postgres: {}\n")
    ctrl = SyncController(loader=_FakeLoader(_make_rbac()))
    assert not ctrl.verify()["postgres"].in_sync
    assert not ctrl.sync()["postgres"].success


def test_rules_name_the_folder_of_every_table_store(monkeypatch: pytest.MonkeyPatch) -> None:
    """Delta tables have a folder of their own, which no rule for MinIO named."""

    class Store:
        def __init__(self, root: str) -> None:
            self.root = root

        def table_root(self) -> str:
            return self.root

    roots = ["s3://lake/warehouse", "s3a://lake/warehouse/delta/", "/srv/lake", "gs://other/lake"]
    specs = [SimpleNamespace(provider=store) for store in [*map(Store, roots), object()]]
    monkeypatch.setattr("phlo.capabilities.registry.CapabilityRegistry.list", lambda *_: specs)
    assert project_context("minio").table_roots == (
        "s3://lake/warehouse",
        "s3://lake/warehouse/delta",
    )


def test_list_available_backends(monkeypatch: pytest.MonkeyPatch) -> None:
    from phlo.rbac import sync as sync_mod

    monkeypatch.setattr(sync_mod, "COMPILER_REGISTRY", {"alpha": object, "beta": object})

    ctrl = SyncController()
    backends = ctrl.list_available_backends()

    assert sorted(backends) == ["alpha", "beta"]
