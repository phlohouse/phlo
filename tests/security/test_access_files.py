"""SQL about access changes the project's access files, and only the lines it is about."""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING

import pytest
import yaml
from click.testing import CliRunner

from phlo.capabilities.authorization import ProjectAuthorizationPolicyBackend
from phlo.capabilities.interfaces import AuthPrincipal
from phlo.cli.commands.authz import authz_group
from phlo.identity.bridge import IdentityBridge, IdentityBridgeConfig
from phlo.rbac.config import RBACConfigLoader
from phlo.rbac.files import AccessPlan, AccessRefused, plan_access, write_access
from phlo.rbac.show import answer
from phlo.rbac.statements import (
    CreateRole,
    RoleGrant,
    Show,
    StatementInvalid,
    TableGrant,
    Tables,
    UseRole,
    is_own_sql,
    read_statements,
)

if TYPE_CHECKING:
    from pathlib import Path

_ROLES = """\
version: 1
# Who is who.
roles:
  # The team that looks after stock
  stock:
    inherits: [viewer]
subjects:
  users:
    anna@example.com: [admin]  # started it all
    ben: [analyst, stock]
  services: {}
"""

_POLICIES = """\
version: 1
policies:
# Administrators do everything.
- policy_id: admins
  effect: allow
  principal:
    roles: [admin]
  action: '*'
  resource: {type: '*', id_pattern: '*'}
# Analysts ask questions.
- policy_id: starting-analyst-query
  effect: allow
  principal:
    roles: [analyst, developer]
  action: table.query
  resource: {type: '*', id_pattern: 'env=production|*'}
"""


@pytest.fixture
def project(tmp_path: Path) -> Path:
    (tmp_path / "access").mkdir()
    (tmp_path / "access/roles.yaml").write_text(_ROLES)
    (tmp_path / "access/policies.yaml").write_text(_POLICIES)
    return tmp_path


def _run(root: Path, sql: str) -> AccessPlan:
    changes = [one for one in read_statements(sql) if not isinstance(one, UseRole | Show)]
    plan = plan_access(root, changes)
    write_access(root, plan)
    return plan


def _rules(root: Path) -> dict[str, dict]:
    document = yaml.safe_load((root / "access/policies.yaml").read_text())
    return {rule["policy_id"]: rule for rule in document["policies"]}


def _users(root: Path) -> dict[str, list[str]]:
    return RBACConfigLoader(root).load().roles.subjects.users


@pytest.mark.parametrize(
    ("sql", "expected"),
    [
        ("use role ALL;", UseRole(None)),
        ('USE ROLE "Finance"', UseRole("Finance")),
        ("create role Finance comment = 'It''s money'", CreateRole("finance", "It's money")),
        (
            "GRANT ROLE a, b TO USER Anna@Example.com -- why not",
            RoleGrant(True, ("a", "b"), "user", ("anna@example.com",)),
        ),
        (
            "revoke select, insert, update, delete on gold.Orders from role finance",
            TableGrant(False, ("select", "write"), Tables("gold.orders"), ("finance",)),
        ),
        (
            'GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA "Gold" TO ROLE finance',
            TableGrant(True, ("select", "write"), Tables("gold.*"), ("finance",)),
        ),
        ("SHOW GRANTS", Show("grants_to")),
        ("SHOW GRANTS TO USER 'ben'", Show("grants_to", "user", "ben")),
    ],
)
def test_statements_are_read(sql: str, expected: object) -> None:
    assert is_own_sql(sql)
    assert read_statements(sql) == [expected]


@pytest.mark.parametrize(
    ("sql", "said"),
    [
        ("GRANT INSERT ON gold.orders TO ROLE a", "all of it"),
        ("GRANT SELECT ON gold.orders TO USER ben", "Only roles"),
        ("GRANT SELECT ON iceberg.gold.orders TO ROLE a", "leave a catalogue out"),
        ("GRANT SELECT ON gold.* TO ROLE a", "without wildcards"),
        ("CREATE USER ben PASSWORD = 'x'", "no passwords"),
        ("CREATE OR REPLACE ROLE a", "does not replace"),
        ("CREATE ROLE all", "cannot be called all"),
        ("CREATE ROLE a; SELECT 1", "Run it by itself"),
        ("DROP ROLE a CASCADE", "CASCADE"),
        ("USE ROLE", "Write USE ROLE"),
    ],
)
def test_a_statement_that_is_not_right_says_how_to_write_it(sql: str, said: str) -> None:
    with pytest.raises(StatementInvalid, match=said):
        read_statements(sql)


@pytest.mark.parametrize(
    "sql", ["SELECT 1", "CREATE TABLE role (a int)", "SHOW TABLES", "DROP TABLE user", ""]
)
def test_other_sql_is_left_to_the_engine(sql: str) -> None:
    assert not is_own_sql(sql)


def test_a_role_is_made_and_given_and_comments_stay(project: Path) -> None:
    plan = _run(
        project,
        "CREATE ROLE finance COMMENT 'Money'; GRANT SELECT ON SCHEMA gold TO ROLE finance;"
        "GRANT ROLE finance TO USER carla",
    )

    assert plan.did == [
        "Made the role finance. It may not read any table yet.",
        "finance may read the schema gold now.",
        "carla has the role finance now.",
    ]
    assert plan.newly_listed == ["carla"]
    assert _users(project)["carla"] == ["finance"]
    assert _rules(project)["grant-finance-select-gold.*"]["resource"] == {
        "type": "table",
        "id_pattern": "gold.*",
    }
    roles = (project / "access/roles.yaml").read_text()
    policies = (project / "access/policies.yaml").read_text()
    for comment in ("# Who is who.", "# The team that", "# started it all"):
        assert comment in roles
    assert policies.startswith(_POLICIES)


def test_dropping_a_role_takes_it_from_everyone_and_every_rule(project: Path) -> None:
    _run(project, "GRANT WRITE ON silver.stock TO ROLE stock; GRANT ROLE stock TO ROLE analyst")
    plan = _run(project, "DROP ROLE stock")

    assert plan.notes == ["ben had it, and has lost it with that."]
    assert _users(project)["ben"] == ["analyst"]
    assert set(_rules(project)) == {"admins", "starting-analyst-query"}
    with pytest.raises(AccessRefused, match="phlo comes with the role analyst"):
        _run(project, "DROP ROLE analyst")


def test_a_wider_rule_is_named_when_a_revoke_would_change_nothing(project: Path) -> None:
    with pytest.raises(AccessRefused, match="REVOKE SELECT ON ALL SCHEMAS FROM ROLE analyst"):
        _run(project, "REVOKE SELECT ON SCHEMA gold FROM ROLE analyst")

    plan = _run(
        project,
        "REVOKE SELECT ON ALL SCHEMAS FROM ROLE analyst; GRANT SELECT ON gold.a TO ROLE analyst",
    )

    assert plan.did[0] == "analyst may not read every table anymore."
    # The other role in the rule keeps it.
    assert _rules(project)["starting-analyst-query"]["principal"]["roles"] == ["developer"]
    assert "# Analysts ask questions." in (project / "access/policies.yaml").read_text()


@pytest.mark.parametrize(
    "sql",
    [
        "DROP USER anna@example.com",
        "REVOKE ROLE admin FROM USER anna@example.com",
    ],
)
def test_someone_stays_an_administrator(project: Path, sql: str) -> None:
    with pytest.raises(AccessRefused, match="Nobody would be an administrator"):
        _run(project, sql)
    assert (project / "access/roles.yaml").read_text() == _ROLES
    _run(project, f"GRANT ROLE admin TO USER ben; {sql}")
    assert _users(project)["ben"] == ["analyst", "stock", "admin"]


def test_nothing_is_written_over_an_edit_made_meanwhile(project: Path) -> None:
    plan = plan_access(project, [RoleGrant(True, ("viewer",), "user", ("ben",))])
    (project / "access/roles.yaml").write_text(_ROLES + "# mine\n")
    with pytest.raises(AccessRefused, match="edited in the meantime"):
        write_access(project, plan)
    assert (project / "access/roles.yaml").read_text().endswith("# mine\n")


@pytest.mark.parametrize(
    ("sql", "said"),
    [
        ("GRANT ROLE nothing TO USER ben", "CREATE ROLE nothing"),
        ("CREATE ROLE stock", "already"),
        ("DROP USER nobody", "nobody called"),
        ("GRANT ROLE viewer TO ROLE stock; GRANT ROLE stock TO ROLE viewer", "Cycle"),
        ("REVOKE ROLE viewer FROM USER ben", "does not have the role viewer"),
    ],
)
def test_what_cannot_be_is_refused(project: Path, sql: str, said: str) -> None:
    with pytest.raises(AccessRefused, match=said):
        _run(project, sql)


def test_show_answers_from_the_files(project: Path) -> None:
    rbac = RBACConfigLoader(project).load()

    def ask(sql: str) -> list[tuple]:
        [show] = read_statements(sql)
        assert isinstance(show, Show)
        return [tuple(row.values()) for row in answer(rbac, show, ["analyst"]).rows]

    assert ask("SHOW USERS") == [
        ("anna@example.com", "user", "admin"),
        ("ben", "user", "analyst, stock"),
    ]
    assert ("stock", None, "viewer", False) in ask("SHOW ROLES")
    assert ask("SHOW GRANTS") == [
        ("SELECT", "* in production", "analyst", "starting-analyst-query")
    ]
    assert ask("SHOW GRANTS TO ROLE admin")[:2] == [
        ("SELECT", "*", "admin", "admins"),
        ("WRITE", "*", "admin", "admins"),
    ]
    assert ask("SHOW GRANTS OF ROLE viewer") == [
        ("ben", "user", "stock"),
        ("stock", "role", "viewer"),
    ]
    assert [row[2] for row in ask("SHOW GRANTS ON gold.orders")] == [
        "admin",
        "analyst",
        "developer",
        "admin",
    ]
    with pytest.raises(StatementInvalid, match="does not name carla"):
        ask("SHOW GRANTS TO USER carla")


def test_running_programs_see_a_change_and_keep_the_rules_when_it_is_broken(project: Path) -> None:
    backend = ProjectAuthorizationPolicyBackend(RBACConfigLoader(project))
    _run(project, "GRANT ROLE viewer TO USER carla")
    backend.refresh()
    assert backend.rbac.assigned_roles("carla", "user") == {"viewer"}
    rules = backend.policy_rules()

    (project / "access/policies.yaml").write_text("policies: [")
    backend.refresh()

    assert backend.policy_rules() == rules


def _roles_of(project: Path, **who: object) -> tuple[str, ...]:
    bridge = IdentityBridge(IdentityBridgeConfig(canonical_rbac=RBACConfigLoader(project).load()))
    details = {"subject": "opaque-id", "principal_type": "user", "groups": ("developers",), **who}
    # Reason: each test gives the fields that matter to it.
    return bridge.canonicalize(AuthPrincipal(**details)).roles  # type: ignore[arg-type]


def test_the_files_decide_for_whoever_they_name(project: Path) -> None:
    anna = {"email": "Anna@Example.com"}
    assert _roles_of(project) == ("developer",)
    assert _roles_of(project, **anna) == ("admin",)
    assert _roles_of(project, **anna, claims={"email_verified": False}) == ("developer",)
    assert _roles_of(project, **anna, principal_type="service") == ("developer", "service")
    _run(project, "CREATE USER 'opaque-id'")
    assert _roles_of(project, **anna) == ()


def test_the_command_changes_shows_and_checks(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(project)
    (project / "phlo.yaml").write_text("name: shop\nchanges:\n  commit: true\n")
    for words in (["init", "-q"], ["config", "user.name", "x"], ["config", "user.email", "x@y"]):
        subprocess.run(["git", *words], check=True)
    run = CliRunner()

    checked = run.invoke(authz_group, ["sql", "DROP USER ben", "--check"])
    assert checked.exit_code == 0, checked.output
    assert "ben" in _users(project)

    changed = run.invoke(
        authz_group,
        ["sql", "--stdin", "--by=anna", "--why=He left", "--json"],
        input="DROP USER ben",
    )
    assert changed.exit_code == 0, changed.output
    assert "ben" not in _users(project)
    said = subprocess.run(
        ["git", "log", "--format=%B", "--name-only"], capture_output=True, text=True, check=True
    ).stdout
    for part in ("access: Removed ben.", "DROP USER ben", "He left", "anna", "access/roles.yaml"):
        assert part in said

    shown = run.invoke(authz_group, ["sql", "SHOW USERS"])
    assert shown.output.splitlines()[1].split() == ["anna@example.com", "user", "admin"]
    refused = run.invoke(authz_group, ["sql", "GRANT INSERT ON a.b TO ROLE viewer"])
    assert refused.exit_code != 0
