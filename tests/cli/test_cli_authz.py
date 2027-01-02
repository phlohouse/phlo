"""Tests for RBAC authz CLI commands.

Drives validate, plan, and sync against faked loaders and controllers to cover
success, failure, deny-rule rejection, and dry-run behavior.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

from phlo.cli.commands import authz as authz_mod
from phlo.cli.commands.authz import authz_group
from phlo.rbac.models import BackendArtifact, PolicyChange, SyncPlan, SyncResult, VerifyResult
from phlo.security import access_policy

pytestmark = pytest.mark.core_regression

_ARTIFACT = BackendArtifact(
    backend="trino",
    artifact_type="grant",
    name="grant_reader_select",
    statement="GRANT SELECT ON warehouse.* TO reader",
)

_CHANGE = PolicyChange(
    change_type="create",
    backend="trino",
    artifact=_ARTIFACT,
)


@pytest.fixture(autouse=True)
def _noop_discover(monkeypatch):
    monkeypatch.setattr(authz_mod, "discover_capabilities", lambda: None)


@pytest.fixture()
def runner():
    return CliRunner()


# -- helpers ------------------------------------------------------------------


class _FakeLoader:
    def __init__(self, *, valid=True, errors=None, **_kw):
        self._valid = valid
        self._errors = errors or []

    def validate(self):
        return self._valid, self._errors


class _FakeController:
    def __init__(self, **_kw):
        self.plan_return = {}
        self.sync_return = {}
        self.verify_return = {}
        self._sync_kwargs = {}

    def plan(self, *, backends=None):
        if isinstance(self.plan_return, Exception):
            raise self.plan_return
        return self.plan_return

    def sync(self, *, backends=None, dry_run=False):
        self._sync_kwargs = {
            "backends": backends,
            "dry_run": dry_run,
        }
        if isinstance(self.sync_return, Exception):
            raise self.sync_return
        return self.sync_return

    def verify(self, *, backends=None):
        if isinstance(self.verify_return, Exception):
            raise self.verify_return
        return self.verify_return


def _patch(monkeypatch, *, loader=None, controller=None):
    _loader = loader or _FakeLoader()
    _ctrl = controller or _FakeController()
    monkeypatch.setattr(authz_mod, "RBACConfigLoader", lambda _root: _loader)
    monkeypatch.setattr(authz_mod, "SyncController", lambda **_kw: _ctrl)
    return _loader, _ctrl


# -- validate -----------------------------------------------------------------


def test_validate_passes(runner, monkeypatch, tmp_path):
    _patch(monkeypatch, loader=_FakeLoader(valid=True))
    result = runner.invoke(authz_group, ["validate", "--path", str(tmp_path)])
    assert result.exit_code == 0
    assert "✓ The access rules are valid" in result.output


def test_validate_fails(runner, monkeypatch, tmp_path):
    _patch(monkeypatch, loader=_FakeLoader(valid=False, errors=["error1"]))
    result = runner.invoke(authz_group, ["validate", "--path", str(tmp_path)])
    assert result.exit_code == 1
    assert "✗ The access rules are not valid" in result.output
    assert "error1" in result.output


def test_validate_rejects_deny_rules(runner, tmp_path):
    auth_dir = tmp_path / "access"
    auth_dir.mkdir()
    (auth_dir / "roles.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "roles": {"admin": {"inherits": []}},
            }
        )
    )
    (auth_dir / "policies.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "policies": [
                    {
                        "policy_id": "deny_admin_read",
                        "effect": "deny",
                        "principal": {"roles": ["admin"]},
                        "action": "table.read",
                        "resource": {"type": "table", "id_pattern": "analytics.*"},
                    }
                ],
            }
        )
    )

    result = runner.invoke(authz_group, ["validate", "--path", str(tmp_path)])

    assert result.exit_code == 1
    assert "✗ The access rules are not valid" in result.output
    assert "does not support 'deny' policies yet" in result.output


# -- plan ---------------------------------------------------------------------


def test_plan_with_changes(runner, monkeypatch, tmp_path):
    ctrl = _FakeController()
    ctrl.plan_return = {
        "trino": SyncPlan(
            version_hash="abc123",
            backend="trino",
            changes=(_CHANGE,),
        ),
    }
    _patch(monkeypatch, controller=ctrl)
    result = runner.invoke(authz_group, ["plan", "--path", str(tmp_path)])
    assert result.exit_code == 0
    assert "abc123" in result.output
    assert "trino  1 change" in result.output
    assert "grant_reader_select" in result.output


def test_plan_fails_and_shows_the_backend_that_failed(runner, monkeypatch, tmp_path):
    ctrl = _FakeController()
    ctrl.plan_return = {
        "trino": SyncPlan(version_hash="abc123", backend="trino", changes=(_CHANGE,)),
        "minio": SyncPlan(
            version_hash="abc123", backend="minio", changes=(), errors=("cannot connect",)
        ),
    }
    _patch(monkeypatch, controller=ctrl)

    shown = runner.invoke(authz_group, ["plan", "--path", str(tmp_path)])
    as_json = runner.invoke(authz_group, ["plan", "--path", str(tmp_path), "--json"])

    assert (shown.exit_code, as_json.exit_code) == (1, 1)
    assert "cannot connect" in shown.output
    assert "grant_reader_select" in shown.output


@pytest.mark.parametrize("command", ["plan", "sync", "verify"])
def test_an_unknown_backend_is_refused(runner, tmp_path, command):
    result = runner.invoke(authz_group, [command, "--path", str(tmp_path), "--backend", "nosuch"])
    assert result.exit_code == 2
    assert "'nosuch' is not one of" in result.output


def test_plan_exception(runner, monkeypatch, tmp_path):
    ctrl = _FakeController()
    ctrl.plan_return = RuntimeError("boom")
    _patch(monkeypatch, controller=ctrl)
    result = runner.invoke(authz_group, ["plan", "--path", str(tmp_path)])
    assert result.exit_code == 1
    assert "Planning failed" in result.output


# -- sync ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("sync_result", "expected_exit", "expected_output"),
    [
        (
            SyncResult(
                success=True,
                backend="trino",
                version_hash="abc123",
                applied_count=2,
                failed_count=0,
                errors=(),
            ),
            0,
            ("✓ trino: 2 rules applied",),
        ),
        (
            SyncResult(
                success=False,
                backend="trino",
                version_hash="abc123",
                applied_count=0,
                failed_count=1,
                errors=("grant failed",),
            ),
            1,
            ("✗ trino: 0 rules applied", "grant failed"),
        ),
    ],
    ids=["success", "failure"],
)
def test_sync_reports_result(
    runner, monkeypatch, tmp_path, sync_result, expected_exit, expected_output
):
    ctrl = _FakeController()
    ctrl.sync_return = {"trino": sync_result}
    _patch(monkeypatch, controller=ctrl)

    result = runner.invoke(authz_group, ["sync", "--path", str(tmp_path)])

    assert result.exit_code == expected_exit
    for fragment in expected_output:
        assert fragment in result.output


@pytest.mark.parametrize("readable", [True, False])
def test_sync_names_the_copies_that_rules_have_overtaken(
    runner, monkeypatch, tmp_path, readable
) -> None:
    from phlo.security.copies import FOLDER, Copied, note_copy

    (tmp_path / "phlo.yaml").write_text(
        "access_policies:\n- {table: gold.orders, users: [ana], column_masks: {email: 'NULL'}}\n"
    )
    note_copy(tmp_path, "The export orders", [Copied("gold.orders", {"email": None})])
    if not readable:
        next((tmp_path / FOLDER).glob("*.json")).write_text("[]")
    ctrl = _FakeController()
    ctrl.sync_return = {}
    _patch(monkeypatch, controller=ctrl)
    said = "The export orders was made on" if readable else "its copy is unknown"

    for options in ([], ["--dry-run"]):
        result = runner.invoke(authz_group, ["sync", "--path", str(tmp_path), *options])
        assert result.exit_code == 0
        assert said in " ".join(result.output.split())
    result = runner.invoke(authz_group, ["sync", "--path", str(tmp_path), "--json"])
    assert said in json.loads(result.output)["data"]["copies_to_make_again"][0]


def test_sync_dry_run(runner, monkeypatch, tmp_path):
    ctrl = _FakeController()
    ctrl.sync_return = {
        "trino": SyncResult(
            success=True,
            backend="trino",
            version_hash="abc123",
            applied_count=0,
            failed_count=0,
            errors=(),
        ),
    }
    _patch(monkeypatch, controller=ctrl)
    result = runner.invoke(authz_group, ["sync", "--path", str(tmp_path), "--dry-run"])
    assert result.exit_code == 0
    assert ctrl._sync_kwargs["dry_run"] is True


# -- verify -------------------------------------------------------------------


def test_verify_in_sync(runner, monkeypatch, tmp_path):
    ctrl = _FakeController()
    ctrl.verify_return = {
        "trino": VerifyResult(backend="trino", in_sync=True),
    }
    _patch(monkeypatch, controller=ctrl)
    result = runner.invoke(authz_group, ["verify", "--path", str(tmp_path)])
    assert result.exit_code == 0
    assert "✓ trino has the same rules" in result.output


def test_verify_drift(runner, monkeypatch, tmp_path):
    ctrl = _FakeController()
    ctrl.verify_return = {
        "trino": VerifyResult(
            backend="trino",
            in_sync=False,
            missing=(_ARTIFACT,),
        ),
    }
    _patch(monkeypatch, controller=ctrl)
    result = runner.invoke(authz_group, ["verify", "--path", str(tmp_path)])
    assert result.exit_code == 1
    assert "  Missing   grant_reader_select" in result.output
    assert "grant_reader_select" in result.output


def test_verify_json_names_every_drifted_backend_with_a_backend_error(
    runner, monkeypatch, tmp_path
):
    import json

    from phlo.cli.main import cli

    ctrl = _FakeController()
    ctrl.verify_return = {
        "postgres": VerifyResult(backend="postgres", in_sync=True),
        "minio": VerifyResult(backend="minio", in_sync=False, error="inspection timed out"),
        "trino": VerifyResult(backend="trino", in_sync=False, missing=(_ARTIFACT,)),
    }
    _patch(monkeypatch, controller=ctrl)

    result = runner.invoke(cli, ["authz", "verify", "--path", str(tmp_path), "--json"])

    assert result.exit_code == 1
    errors = json.loads(result.stdout)["errors"]
    assert "Drift found in: minio, trino" in errors
    assert "minio: inspection timed out" in errors


def test_verify_backend_error_is_drift(runner, monkeypatch, tmp_path):
    """A backend that fails verification cannot read as converged."""
    ctrl = _FakeController()
    ctrl.verify_return = {
        "postgres": VerifyResult(backend="postgres", in_sync=True),
        "minio": VerifyResult(
            backend="minio",
            in_sync=False,
            error="inspection timed out",
        ),
    }
    _patch(monkeypatch, controller=ctrl)
    result = runner.invoke(authz_group, ["verify", "--path", str(tmp_path)])
    assert result.exit_code == 1
    assert "  Error   inspection timed out" in result.output


@pytest.mark.parametrize("command", ["plan", "sync", "verify"])
def test_a_project_without_services_that_keep_rules_says_so(runner, monkeypatch, tmp_path, command):
    ctrl = _FakeController()
    ctrl.plan_return = ctrl.sync_return = ctrl.verify_return = {}
    _patch(monkeypatch, controller=ctrl)
    result = runner.invoke(authz_group, [command, "--path", str(tmp_path)])
    assert result.exit_code == 0
    assert "No service of this project keeps rules of its own" in result.output


@pytest.mark.parametrize("command", ["plan", "sync", "verify"])
def test_path_uses_the_services_of_that_project(runner, monkeypatch, tmp_path, command):
    """Its rules otherwise went to the services of the folder that you were in."""
    seen = []
    ctrl = _FakeController()
    monkeypatch.setattr(ctrl, command, lambda **_given: seen.append(Path.cwd()) or {})
    _patch(monkeypatch, controller=ctrl)
    before = Path.cwd()
    runner.invoke(authz_group, [command, "--path", str(tmp_path)])
    assert seen == [tmp_path.resolve()]
    assert Path.cwd() == before


# -- sql ----------------------------------------------------------------------


def test_sql_refuses_statements_beside_stdin(runner):
    result = runner.invoke(
        authz_group, ["sql", "SHOW USERS", "--stdin"], input="CREATE ROLE finance"
    )
    assert result.exit_code == 2
    assert "not both" in result.output


def test_validate_asks_the_query_engine_too(runner, monkeypatch, tmp_path):
    _patch(monkeypatch, loader=_FakeLoader(valid=True))

    def refuse(settings):
        assert "access_policies" in settings
        raise ValueError("access_policies: the engine cannot enforce allow-lists")

    monkeypatch.setattr("phlo.cli.commands.authz.check_access_policies", refuse)
    (tmp_path / "phlo.yaml").write_text("name: shop\naccess_policies: []\n")
    result = runner.invoke(authz_group, ["validate", "--path", str(tmp_path)])
    assert result.exit_code == 1
    assert "cannot enforce allow-lists" in result.output


def test_sql_without_access_files_says_what_writes_them(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)

    result = CliRunner().invoke(authz_group, ["sql", "GRANT ROLE analyst TO USER ben"])

    assert result.exit_code == 1
    assert "phlo services init" in result.output


@pytest.fixture()
def told(monkeypatch, tmp_path) -> list[bool]:
    """A project whose query engine reads rules from files; whether they were only checked."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "access").mkdir()
    (tmp_path / "access/roles.yaml").write_text(
        "roles: {admin: {}, finance: {}}\nsubjects: {users: {root: [admin], ana: [finance]}}\n"
    )
    (tmp_path / "access/policies.yaml").write_text("policies: []\n")
    (tmp_path / "phlo.yaml").write_text("name: shop\n")
    calls: list[bool] = []

    def tell(_root, _before, _after, *, check_only=False):
        calls.append(check_only)
        return access_policy.PolicyChange(files={"engine/rules.json": "{}"})

    monkeypatch.setattr(authz_mod, "tell_services", tell)
    return calls


def test_a_new_role_reaches_the_query_engine(runner, told) -> None:
    given = runner.invoke(authz_group, ["sql", "GRANT ROLE finance TO USER bo"])
    checked = runner.invoke(authz_group, ["sql", "REVOKE ROLE finance FROM USER ana", "--check"])
    assert (given.exit_code, checked.exit_code) == (0, 0), given.output + checked.output
    assert told == [False, True]


def test_sync_gives_the_query_engine_what_someone_wrote_in_the_files(
    runner, told, monkeypatch, tmp_path
) -> None:
    _patch(monkeypatch)
    assert runner.invoke(authz_group, ["sync", "--dry-run"]).exit_code == 0
    assert told == []
    result = runner.invoke(authz_group, ["sync"])
    assert result.exit_code == 0, result.output
    assert told == [False]
    assert "The query engine has the rules" in result.output
    assert "No service" not in result.output
