"""SQL that hides columns and rows changes the project's access policies."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from click.testing import CliRunner

from phlo.application import access_policies
from phlo.cli.commands.authz import authz_group
from phlo.config.project_file import read_project_document
from phlo.rbac.files import AccessPlan, AccessRefused, plan_access, write_access
from phlo.rbac.show import show_hidden
from phlo.rbac.statements import (
    Show,
    StatementInvalid,
    Tables,
    UseRole,
    is_own_sql,
    read_statements,
)
from phlo.security.access_policy import AccessPolicies, PolicyChange
from phlo.security.labelled import parse_access_policies

_ROLES = """\
version: 1
roles:
  finance: {}
  sales: {}
  stock: {}
subjects:
  users:
    anna@example.com: [admin]
    bi: [analyst]
    bob: [analyst]
"""

_POLICIES = """\
version: 1
policies:
- policy_id: admins
  effect: allow
  principal:
    roles: [admin]
  action: '*'
  resource: {type: '*', id_pattern: '*'}
"""

_HOME = "access/tables/gold.customers.yaml"


@pytest.fixture
def project(tmp_path: Path) -> Path:
    (tmp_path / "access").mkdir()
    (tmp_path / "access/roles.yaml").write_text(_ROLES)
    (tmp_path / "access/policies.yaml").write_text(_POLICIES)
    (tmp_path / "phlo.yaml").write_text("name: shop\n")
    return tmp_path


def _run(root: Path, sql: str) -> AccessPlan:
    changes = [one for one in read_statements(sql) if not isinstance(one, UseRole | Show)]
    plan = plan_access(root, changes)
    write_access(root, plan)
    return plan


def _entries(root: Path) -> list[dict]:
    return read_project_document(root).get("access_policies", [])


def _with(root: Path, text: str) -> None:
    (root / _HOME).parent.mkdir(exist_ok=True)
    (root / _HOME).write_text(text)


def test_a_mask_for_a_role_gets_a_file_for_its_table(project: Path) -> None:
    plan = _run(
        project,
        "ALTER TABLE gold.customers ALTER COLUMN email SET MASK '***' FOR ROLE sales, finance",
    )

    assert plan.did == ["Role sales and role finance see '***' for email in gold.customers now."]
    assert [change.path for change in plan.files] == [_HOME]
    assert _entries(project) == [
        {
            "table": "gold.customers",
            "roles": ["finance", "sales"],
            "column_masks": {"email": "'***'"},
        }
    ]
    assert (project / "phlo.yaml").read_text() == "name: shop\n"


def test_a_change_for_one_role_leaves_the_others_as_they_were(project: Path) -> None:
    _with(
        project,
        """\
access_policies:
# Agreed with the owners of the data.
- table: gold.customers
  roles: [sales, finance]
  column_masks:
    email: "'***'"
""",
    )

    _run(project, "ALTER TABLE gold.customers ALTER COLUMN phone SET MASK NULL FOR ROLE sales")

    assert _entries(project) == [
        {"table": "gold.customers", "roles": ["finance"], "column_masks": {"email": "'***'"}},
        {
            "table": "gold.customers",
            "roles": ["sales"],
            "column_masks": {"email": "'***'", "phone": "NULL"},
        },
    ]
    assert "# Agreed with the owners of the data." in (project / _HOME).read_text()

    _run(project, "ALTER TABLE gold.customers ALTER COLUMN phone SET MASK NULL FOR ROLE finance")
    assert [entry["roles"] for entry in _entries(project)] == [["finance", "sales"]]


def test_showing_a_column_again_to_one_role(project: Path) -> None:
    hide = "ALTER TABLE gold.customers ALTER COLUMN email SET MASK '***' FOR ROLE sales, finance"
    _run(project, hide)

    plan = _run(project, "ALTER TABLE gold.customers ALTER COLUMN email DROP MASK FOR ROLE sales")

    assert [entry["roles"] for entry in _entries(project)] == [["finance"]]
    assert plan.did == ["The rule that hid email of gold.customers from role sales is gone."]
    assert plan.notes == [
        "Another rule still hides email of gold.customers from role finance.",
    ]

    plan = _run(project, "ALTER TABLE gold.customers ALTER COLUMN email DROP MASK")
    assert _entries(project) == []
    assert plan.did == ["Everyone who may read gold.customers sees its email again."]


def test_a_rule_for_everyone_else_takes_the_place_of_another(project: Path) -> None:
    _run(project, "ALTER TABLE gold.customers ALTER COLUMN email SET MASK '***' EXCEPT ROLE sales")

    plan = _run(
        project,
        "ALTER TABLE gold.customers ALTER COLUMN email SET MASK '***' EXCEPT ROLE finance",
    )

    assert [entry["except_roles"] for entry in _entries(project)] == [["finance"]]
    assert plan.did == ["Everyone except role finance sees '***' for email in gold.customers now."]
    assert plan.notes == [
        "It takes the place of the rule for everyone except role sales, which is gone.",
        "That goes for administrators too.",
    ]


def test_a_rule_that_names_a_role_counts_before_one_for_everyone_else(project: Path) -> None:
    _run(
        project,
        "ALTER TABLE gold.customers ALTER COLUMN email SET MASK '***' EXCEPT ROLE finance;"
        "ALTER TABLE gold.customers ALTER COLUMN email SET MASK left(email, 3) FOR ROLE sales",
    )

    assert ["roles" in entry for entry in _entries(project)] == [True, False]


def test_a_row_filter_can_change_and_go(project: Path) -> None:
    plan = _run(project, "ALTER TABLE gold.customers SET ROW FILTER region = 'EU' FOR USER bi")
    assert plan.did == ["bi sees only the rows of gold.customers where region = 'EU' now."]

    _run(project, "ALTER TABLE gold.customers SET ROW FILTER region = 'UK' FOR USER bi, bob")
    assert _entries(project) == [
        {"table": "gold.customers", "users": ["bi", "bob"], "row_filter": "region = 'UK'"}
    ]

    _run(project, "ALTER TABLE gold.customers DROP ROW FILTER")
    assert _entries(project) == []


def test_a_rule_for_one_catalog_does_not_count_for_the_others(project: Path) -> None:
    _with(
        project,
        """\
access_policies:
- table: gold.customers
  catalog: lake
  roles: [sales]
  column_masks: {email: "'***'"}
""",
    )

    _run(project, "ALTER TABLE gold.customers ALTER COLUMN email SET MASK '***' FOR ROLE sales")

    assert [entry.get("catalog") for entry in _entries(project)] == ["lake", None]


@pytest.mark.parametrize(
    ("sql", "why"),
    [
        (
            "ALTER TABLE gold.customers ALTER COLUMN email SET MASK '*' FOR ROLE nobody",
            "There is no role nobody",
        ),
        ("ALTER TABLE gold.customers ALTER COLUMN email DROP MASK", "No rule hides email"),
        (
            "ALTER TABLE gold.customers ALTER COLUMN email SET MASK '*' FOR USER bi;"
            "ALTER TABLE gold.customers ALTER COLUMN email DROP MASK FOR ROLE sales",
            "from role sales. There is one for bi",
        ),
        (
            "ALTER TABLE gold.customers ALTER COLUMN email SET MASK '*' FOR USER bi;"
            "ALTER TABLE gold.customers ALTER COLUMN phone SET MASK '*' EXCEPT USER bob",
            "An engine cannot apply both",
        ),
        (
            "ALTER TABLE gold.customers ALTER COLUMN email SET MASK '*' FOR ROLE sales;"
            "DROP ROLE sales",
            "Rules that hide a part of gold.customers name the role sales",
        ),
        (
            "ALTER TABLE gold.\"../x\" ALTER COLUMN email SET MASK '*' FOR ROLE sales",
            "without wildcards",
        ),
    ],
)
def test_what_cannot_be_done_changes_nothing(project: Path, sql: str, why: str) -> None:
    with pytest.raises((AccessRefused, StatementInvalid), match=why):
        _run(project, sql)

    assert _entries(project) == []


def test_someone_whom_the_project_does_not_name_is_mentioned(project: Path) -> None:
    plan = _run(
        project, "ALTER TABLE gold.customers ALTER COLUMN email SET MASK '*' FOR USER annna"
    )

    assert plan.notes == [
        "access/roles.yaml does not name annna, so check how you wrote that.",
    ]


def test_show_masks(project: Path) -> None:
    _run(
        project,
        "ALTER TABLE gold.customers ALTER COLUMN email SET MASK '***' EXCEPT ROLE finance;"
        "ALTER TABLE gold.orders SET ROW FILTER total < 100 FOR ROLE sales, USER bi",
    )
    policies = parse_access_policies(read_project_document(project))

    shown = show_hidden(policies, None)

    assert [tuple(row.values()) for row in shown.rows] == [
        ("gold.customers", "email", "'***'", "everyone except role finance"),
        ("gold.orders", "rows", "where total < 100", "role sales and bi"),
    ]
    assert len(show_hidden(policies, Tables("gold.orders")).rows) == 1
    assert len(show_hidden(policies, Tables("gold.*")).rows) == 2
    assert show_hidden(policies, Tables("silver.*")).rows == []
    assert show_hidden(None, None).rows == []


@pytest.mark.parametrize(
    ("sql", "about_access"),
    [
        ("ALTER TABLE gold.customers MODIFY COLUMN email UNSET MASK", True),
        ("alter table gold.customers drop row filter", True),
        ("SHOW MASKS ON SCHEMA gold", True),
        ("CREATE MASKING POLICY hide AS (v string) RETURNS string -> '*'", True),
        ("ALTER TABLE gold.customers DROP COLUMN mask", False),
        ("ALTER TABLE gold.customers ALTER COLUMN mask SET DEFAULT 3", False),
        ("ALTER TABLE gold.customers RENAME TO people", False),
    ],
)
def test_the_engine_keeps_its_own_alter_table(sql: str, about_access: bool) -> None:
    assert is_own_sql(sql) is about_access


def test_a_mask_is_taken_as_it_is_written() -> None:
    [change] = read_statements(
        "ALTER TABLE gold.customers ALTER COLUMN email\n"
        "SET MASK substring(email FROM 1 FOR 2) || '; for role x' FOR ROLE sales;"
    )

    assert change.instead == "substring(email FROM 1 FOR 2) || '; for role x'"


@pytest.mark.parametrize(
    "sql",
    [
        "ALTER TABLE gold.customers ALTER COLUMN email SET MASK '*'",
        "ALTER TABLE gold.customers ALTER COLUMN email SET MASK FOR ROLE sales",
        "ALTER TABLE gold.customers ALTER COLUMN email SET MASK '*' /* x */ FOR ROLE sales",
        "ALTER TABLE gold.customers ALTER COLUMN email SET MASKING POLICY hide",
        "ALTER TABLE customers ALTER COLUMN email SET MASK '*' FOR ROLE sales",
        "CREATE ROW ACCESS POLICY p AS (r string) RETURNS boolean -> true",
    ],
)
def test_what_is_not_said_is_asked_for(sql: str) -> None:
    with pytest.raises(StatementInvalid):
        read_statements(sql)


def test_the_command_writes_what_a_running_engine_reads(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Enforcer:
        def validate(self, policies: AccessPolicies) -> None:
            if any("nonsense" in str(entry.column_masks) for entry in policies.tables):
                raise ValueError("access_policies.0: the engine knows no nonsense")

        def change_while_running(self, before: dict, after: dict) -> PolicyChange:
            assert "access_policies" not in before
            assert after["access_policies"]
            files = {"engine/rules.json": "[]", "absent/rules.json": "[]"}
            return PolicyChange(files, ("engine", "absent"))

    registry = SimpleNamespace(
        list=lambda kind: (
            [SimpleNamespace(name="duck", provider=Enforcer())]
            if kind == "access_policy_enforcer"
            else []
        )
    )
    monkeypatch.setattr(access_policies, "discover_capabilities", lambda: None)
    monkeypatch.setattr(access_policies, "get_capability_registry", lambda: registry)
    monkeypatch.setattr(access_policies, "selected_query_engine", lambda _config: None)
    monkeypatch.setenv("PHLO_AUTHORIZATION_BACKEND", "local")
    monkeypatch.chdir(project)
    (project / ".phlo/engine").mkdir(parents=True)
    hide = "ALTER TABLE gold.customers ALTER COLUMN email SET MASK {} FOR ROLE sales"
    run = CliRunner()

    refused = run.invoke(authz_group, ["sql", hide.format("nonsense")])
    assert "knows no nonsense" in refused.output
    checked = run.invoke(authz_group, ["sql", hide.format("'*'"), "--check"])
    assert (
        "This would change access/tables/gold.customers.yaml  nothing has changed yet"
        in checked.output
    )
    assert _entries(project) == []
    assert not (project / ".phlo/engine/rules.json").exists()

    made = run.invoke(authz_group, ["sql", hide.format("'*'")])
    assert made.exit_code == 0, made.output
    assert "Run phlo services restart --service engine once" in made.output
    assert (project / ".phlo/engine/rules.json").read_text() == "[]"
    assert not (project / ".phlo/absent").exists()
    shown = run.invoke(authz_group, ["sql", "SHOW MASKS"])
    assert shown.output.splitlines()[1].split() == [
        "gold.customers",
        "email",
        "'*'",
        "role",
        "sales",
    ]


def test_a_column_can_be_said_to_be_no_personal_data(project: Path) -> None:
    clear = "ALTER TABLE gold.customers ALTER COLUMN {} SET NOT PERSONAL DATA"
    plan = _run(
        project,
        f"{clear.format('nickname')}; "
        "ALTER TABLE gold.customers ALTER COLUMN email SET MASK '***' EXCEPT ROLE finance; "
        f"{clear.format('NOTE')}",
    )

    assert [change.path for change in plan.files] == [_HOME]
    assert plan.did[0] == (
        "nickname in gold.customers counts as no personal data now, so phlo does not suggest it."
    )
    document = read_project_document(project)
    assert document["not_personal_data"] == ["gold.customers.nickname", "gold.customers.note"]
    assert [entry["column_masks"] for entry in document["access_policies"]] == [{"email": "'***'"}]
    # Once is enough, and each table has a file of its own.
    assert _run(project, clear.format("note")).files == []
    _run(project, "ALTER TABLE gold.orders ALTER COLUMN name SET NOT PERSONAL DATA")
    assert len(read_project_document(project)["not_personal_data"]) == 3

    plan = _run(project, "ALTER TABLE gold.customers ALTER COLUMN note DROP NOT PERSONAL DATA")
    assert plan.did == [
        "phlo looks at note in gold.customers again when it looks for personal data."
    ]
    with pytest.raises(AccessRefused, match="Nobody said that note in gold.customers"):
        _run(project, "ALTER TABLE gold.customers ALTER COLUMN note DROP NOT PERSONAL DATA")


def test_hiding_a_column_names_the_copies_that_still_show_it(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from phlo.security.copies import Copied, note_copy

    held = Copied("gold.customers", {"id": None, "email": None})
    note_copy(project, "The export customers", [held], asset="customers")
    hide = "ALTER TABLE gold.customers ALTER COLUMN email SET MASK 'NULL' FOR ROLE analyst"
    plan = access_policies.plan_access_change(project, read_statements(hide))
    (said,) = [note for note in plan.notes if "The export customers" in note]
    assert "phlo run customers" in said
    _run(project, hide)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(project))
    view = access_policies.describe_table_access(plan.settings or {}, "gold", "customers")
    assert said in view.still_open
    again = hide.replace("analyst", "viewer").replace("email", "id")
    notes = access_policies.plan_access_change(project, read_statements(again)).notes
    assert not any(" email in" in note for note in notes)


def test_saying_so_hides_nothing_and_needs_no_engine_that_can(project: Path) -> None:
    changes = read_statements("ALTER TABLE gold.customers ALTER COLUMN x SET NOT PERSONAL DATA")
    plan = access_policies.plan_access_change(project, changes)
    assert parse_access_policies(plan.settings or {}) is None


def test_the_sql_about_personal_data_is_phlos_own() -> None:
    assert read_statements("SHOW PERSONAL DATA") == [Show("personal")]
    assert read_statements("SHOW PERSONAL DATA ON gold.customers") == [
        Show("personal", tables=Tables("gold.customers"))
    ]
    assert read_statements("SHOW PERSONAL DATA ON SCHEMA gold")[0].tables == Tables("gold.*")
    for own in (
        "SHOW PERSONAL DATA",
        "ALTER TABLE a.b ALTER COLUMN c SET NOT PERSONAL DATA",
        "ALTER TABLE a.b ALTER c DROP NOT PERSONAL DATA",
    ):
        assert is_own_sql(own), own
    for engines in (
        "ALTER TABLE a.b ALTER COLUMN c SET NOT NULL",
        "ALTER TABLE a.b ALTER COLUMN c DROP NOT NULL",
    ):
        assert not is_own_sql(engines), engines
    with pytest.raises(StatementInvalid, match="SET NOT PERSONAL DATA"):
        read_statements("ALTER TABLE a.b ALTER COLUMN c SET NOT PERSONAL")
