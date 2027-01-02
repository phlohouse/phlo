"""A label hides a column and everything that models make from it."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from click.testing import CliRunner

from phlo import model_columns
from phlo.application import access_policies, live_policies
from phlo.application.live_policies import follow_labels_before_build
from phlo.cli.commands.authz import authz_group
from phlo.column_origins import ModelQuery
from phlo.config.project_file import read_project_document
from phlo.exceptions import PhloConfigError
from phlo.rbac.files import AccessPlan, AccessRefused, plan_access, write_access
from phlo.rbac.show import show_hidden, show_labels
from phlo.rbac.statements import (
    Show,
    StatementInvalid,
    Tables,
    UseRole,
    is_own_sql,
    read_statements,
)
from phlo.security.access_policy import PolicyChange, is_emptied
from phlo.security.labelled import parse_access_policies
from phlo.security.labels import parse_labels
from phlo.security.labels_seen import LABELS_SEEN
from phlo.security.policies_now import project_labels, project_policies
from phlo.security.reader import Reader

_ROLES = """\
version: 1
roles: {finance: {}, support: {}}
subjects:
  users: {anna: [admin], bob: [analyst]}
"""
_LABELS = "access/labels.yaml"
_HOME = "access/tables/raw.customers.yaml"
_HIDDEN = "ALTER LABEL personal HIDE EXCEPT ROLE admin"
_EMAIL = "ALTER TABLE raw.customers ALTER COLUMN email SET LABEL personal"


def _model(table: str, sql: str, *reads: str, **more) -> ModelQuery:
    return ModelQuery(table, (sql,), "duckdb", reads, **more)


_CONTACTS = _model(
    "silver.contacts", "select id, email as contact from raw.customers", "raw.customers"
)
_LETTERS = _model(
    "gold.letters",
    "select 'Dear ' || contact as greeting, id from silver.contacts",
    "silver.contacts",
)


class _Models:
    """A transformation tool whose models a test chooses."""

    def __init__(self) -> None:
        self.queries: tuple[ModelQuery, ...] = (_CONTACTS, _LETTERS)
        self.broken: str | None = None

    def get_model_queries(self, _project: Path) -> tuple[ModelQuery, ...]:
        if self.broken:
            raise ValueError(self.broken)
        return self.queries


@pytest.fixture
def models(monkeypatch: pytest.MonkeyPatch) -> _Models:
    found = _Models()
    monkeypatch.setattr(
        model_columns,
        "entry_points",
        lambda group: [SimpleNamespace(name="example", load=lambda: lambda: found)],
    )
    return found


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, models: _Models) -> Path:
    (tmp_path / "access").mkdir()
    (tmp_path / "access/roles.yaml").write_text(_ROLES)
    (tmp_path / "access/policies.yaml").write_text("version: 1\npolicies: []\n")
    (tmp_path / "phlo.yaml").write_text("name: shop\n")
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _run(root: Path, sql: str) -> AccessPlan:
    changes = [one for one in read_statements(sql) if not isinstance(one, UseRole | Show)]
    plan = plan_access(root, changes)
    write_access(root, plan)
    return plan


def _hidden(root: Path, role: str = "analyst", *, old: bool = False) -> dict[str, set[str]]:
    """The columns that someone with ``role`` sees nothing of, with ``old`` ones too."""
    policies = project_policies(root)
    mine = (
        policies.for_reader(Reader(frozenset({"bob"}), frozenset({role}), frozenset({role})))
        if policies
        else None
    )
    found: dict[str, set[str]] = {}
    for entry in mine.tables if mine else ():
        for column, mask in entry.column_masks.items():
            if is_emptied(mask) and (old or entry.because[column].expected):
                found.setdefault(entry.table, set()).add(column)
    return found


def test_one_rule_hides_a_column_and_all_that_is_made_from_it(project: Path) -> None:
    plan = _run(project, f"{_EMAIL}; {_HIDDEN}")

    assert _hidden(project) == {
        "raw.customers": {"email"},
        "silver.contacts": {"contact"},
        "gold.letters": {"greeting"},
    }
    assert _hidden(project, "admin") == {}
    assert read_project_document(project)["labels"] == [
        {"table": "raw.customers", "columns": {"email": "personal"}}
    ]
    assert {one.path for one in plan.files} == {_HOME, _LABELS}
    assert plan.did == [
        "email in raw.customers has the label personal now.",
        "Everyone except role admin sees nothing of columns with the label personal now.",
    ]
    assert any("silver.contacts" in note and "made from it" in note for note in plan.notes)


def test_a_label_by_itself_hides_nothing_and_says_so(project: Path) -> None:
    plan = _run(project, _EMAIL)
    assert _hidden(project) == {}
    assert any("No rule hides the label personal yet" in note for note in plan.notes)
    assert (
        "No column has it yet" in _run(project, "ALTER LABEL secret HIDE FOR ROLE support").notes[0]
    )


def test_a_label_can_stop_on_the_way(project: Path, models: _Models) -> None:
    models.queries = (
        _model("silver.contacts", "select md5(email) as code from raw.customers", "raw.customers"),
        _model("gold.codes", "select code from silver.contacts", "silver.contacts"),
    )
    _run(project, f"{_EMAIL}; {_HIDDEN}")
    assert set(_hidden(project)) == {"raw.customers", "silver.contacts", "gold.codes"}

    plan = _run(project, "ALTER TABLE silver.contacts ALTER COLUMN code DROP LABEL personal")
    assert set(_hidden(project)) == {"raw.customers"}
    assert "It is made from email in raw.customers, which keeps the label." in plan.notes

    _run(project, "ALTER TABLE silver.contacts ALTER COLUMN code SET LABEL personal")
    assert set(_hidden(project)) == {"raw.customers", "silver.contacts", "gold.codes"}

    _run(project, "ALTER TABLE raw.customers ALTER COLUMN email DROP LABEL personal")
    assert set(_hidden(project)) == {"silver.contacts", "gold.codes"}


def test_a_star_passes_a_label_on(project: Path, models: _Models) -> None:
    models.queries = (
        _model("silver.all", "select * from raw.customers", "raw.customers"),
        _model("gold.some", "select * exclude (email) from silver.all", "silver.all"),
    )
    _run(project, f"{_EMAIL}; {_HIDDEN}")
    assert _hidden(project) == {"raw.customers": {"email"}, "silver.all": {"email"}}
    # The table can have it from before the model left it out.
    assert _hidden(project, old=True)["gold.some"] == {"email"}
    assert [row["table"] for row in _labels(project)] == ["raw.customers", "silver.all"]


def _labels(root: Path, tables: Tables | None = None) -> list[dict]:
    return show_labels(project_labels(root), project_policies(root), tables).rows


def test_show_labels_says_where_each_comes_from(project: Path) -> None:
    _run(project, f"{_EMAIL}; {_HIDDEN}")
    assert _labels(project, Tables("silver.*")) == [
        {
            "table": "silver.contacts",
            "column": "contact",
            "label": "personal",
            "made_from": "raw.customers.email",
            "hidden_from": "everyone except role admin",
        }
    ]
    [row] = [
        row
        for row in show_hidden(project_policies(project), None).rows
        if row["table"] == "gold.letters"
    ]
    assert row["shows"] == "nothing, as it has the label personal"

    said = CliRunner().invoke(authz_group, ["sql", "SHOW LABELS", "--json"])
    assert said.exit_code == 0, said.output
    data = json.loads(said.output)["data"]
    assert (len(data["rows"]), data["not_followed"]) == (3, [])


def test_a_model_that_cannot_be_followed_is_named(project: Path, models: _Models) -> None:
    models.queries = (
        ModelQuery("gold.scores", (), "duckdb", ("raw.customers",), why="it is written in Python"),
    )
    plan = _run(project, f"{_EMAIL}; {_HIDDEN}")
    [said] = [note for note in plan.notes if "cannot follow" in note][:1]
    assert "gold.scores: it is written in Python" in said
    # A column of the same name is hidden all the same.
    assert _hidden(project)["gold.scores"] == {"email"}
    assert (
        "cannot follow columns into gold.scores"
        in CliRunner().invoke(authz_group, ["sql", "SHOW LABELS"]).output
    )


def test_a_rule_can_be_for_some_roles_and_go_again(project: Path) -> None:
    _run(project, f"{_EMAIL}; ALTER LABEL personal HIDE FOR ROLE analyst")
    assert _hidden(project, "analyst")
    assert _hidden(project, "support") == {}
    _run(project, "ALTER LABEL personal HIDE FOR ROLE support")
    assert _hidden(project, "support")
    _run(project, "ALTER LABEL personal SHOW FOR ROLE analyst")
    assert _hidden(project, "analyst") == {}
    _run(project, "ALTER LABEL personal SHOW")
    assert _hidden(project, "support") == {}
    with pytest.raises(AccessRefused, match="No rule hides"):
        _run(project, "ALTER LABEL personal SHOW")


@pytest.mark.parametrize(
    ("sql", "why"),
    [
        ("ALTER TABLE raw.customers ALTER COLUMN phone DROP LABEL personal", "does not have"),
        ("ALTER LABEL personal HIDE EXCEPT ROLE nobody_here", "no role nobody_here"),
    ],
)
def test_what_cannot_be_changes_nothing(project: Path, sql: str, why: str) -> None:
    with pytest.raises(AccessRefused, match=why):
        _run(project, sql)
    assert not (project / _LABELS).exists()


@pytest.mark.parametrize(
    "sql",
    [
        "ALTER TABLE a.b ALTER COLUMN c SET LABEL",
        "ALTER TABLE a.b ALTER COLUMN c SET LABEL 'two words'",
        "ALTER LABEL personal HIDE",
    ],
)
def test_half_a_statement_is_refused(sql: str) -> None:
    with pytest.raises(StatementInvalid):
        read_statements(sql)


def test_the_sql_about_labels_is_phlos_own() -> None:
    assert all(map(is_own_sql, [_EMAIL, _HIDDEN, "SHOW LABELS", "SHOW LABELS ON raw.customers"]))


@pytest.mark.parametrize(
    ("entry", "why"),
    [
        ({"table": "customers", "columns": {"a": "b"}}, "schema.table"),
        ({"table": "a.b"}, "columns and/or without"),
        ({"table": "a.b", "columns": {"a": []}}, "a has no label"),
        ({"table": "a.b", "columns": {"a": "Two words"}}, "labels.0.columns"),
        ({"table": "a.b", "column": {"a": "b"}}, "labels.0.column"),
    ],
)
def test_a_wrong_entry_is_named(entry: dict, why: str) -> None:
    with pytest.raises(ValueError, match=why):
        parse_labels({"labels": [entry]})


def test_nothing_is_read_while_the_models_are_not_known(project: Path, models: _Models) -> None:
    _run(project, f"{_EMAIL}; {_HIDDEN}")
    models.broken = "a bracket is missing"
    with pytest.raises(ValueError, match=r"made from labelled ones: a bracket is missing"):
        project_policies(project)


def test_models_of_a_tool_that_is_not_here_are_not_known(
    project: Path, models: _Models, monkeypatch: pytest.MonkeyPatch
) -> None:
    _run(project, f"{_EMAIL}; {_HIDDEN}")
    monkeypatch.setenv("PHLO_TRANSFORMATION_PROVIDER", "dbt")
    with pytest.raises(ValueError, match="built with dbt, which is not installed here"):
        project_policies(project)


def test_a_project_without_labels_never_asks_for_its_models(project: Path, models: _Models) -> None:
    models.broken = "must not be asked"
    config = {"access_policies": [{"table": "a.b", "users": ["x"], "row_filter": "c = 1"}]}
    assert parse_access_policies(config) is not None
    follow_labels_before_build(project)
    assert not (project / LABELS_SEEN).exists()


# -- before a build ------------------------------------------------------------------------


class _Server:
    """An engine that reads its rules from a file."""

    settles = 30.0

    def change_while_running(self, _before, after) -> PolicyChange:
        policies = parse_access_policies(after)
        assert policies is not None
        names = sorted(
            f"{one.table}.{name}" for one in policies.tables for name in one.column_masks
        )
        return PolicyChange({"server/rules.txt": "\n".join(names)}, settles=self.settles)


@pytest.fixture
def waited(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    found: list[float] = []
    monkeypatch.setattr(live_policies, "sleep", found.append)
    return found


@pytest.fixture
def server(project: Path, waited: list[float], monkeypatch: pytest.MonkeyPatch) -> Path:
    (project / ".phlo/server").mkdir(parents=True)
    registry = SimpleNamespace(list=lambda _family: [SimpleNamespace(provider=_Server())])
    monkeypatch.setattr(access_policies, "discover_capabilities", lambda: None)
    monkeypatch.setattr(access_policies, "get_capability_registry", lambda: registry)
    return project / ".phlo/server/rules.txt"


def test_a_server_knows_of_a_new_column_before_it_is_built(
    project: Path, models: _Models, server: Path, waited: list[float]
) -> None:
    _run(project, f"{_EMAIL}; {_HIDDEN}")

    def read_models() -> None:
        models.queries = (_CONTACTS,)

    follow_labels_before_build(project, read_models=read_models)
    assert server.read_text() == (
        "raw.customers.email\nsilver.contacts.contact\nsilver.contacts.email"
    )
    assert len(waited) == 1
    assert 0 < waited[0] <= _Server.settles

    # Another build a moment later waits too, and one long after does not.
    follow_labels_before_build(project)
    assert len(waited) == 2
    os.utime(server, (time.time() - 60, time.time() - 60))
    follow_labels_before_build(project)
    assert len(waited) == 2


def test_a_column_stays_hidden_until_its_table_is_built_again(
    project: Path, models: _Models
) -> None:
    _run(project, f"{_EMAIL}; {_HIDDEN}")
    # Reading the rules is enough, as for a label that someone wrote into the file.
    assert project_policies(project) is not None

    # A new version of the model is there, and the table is still of the one before.
    models.queries = (
        _model("silver.contacts", "select email as mail from raw.customers", "raw.customers"),
    )
    hidden = _hidden(project, old=True)
    assert hidden["silver.contacts"] == {"mail", "contact", "email"}
    # The model of this one is gone, and its table is not.
    assert hidden["gold.letters"] == {"greeting"}
    assert {row["table"] for row in _labels(project)} == {"raw.customers", "silver.contacts"}

    (project / LABELS_SEEN).write_text("[]")
    with pytest.raises(ValueError, match="labels-seen.json"):
        project_policies(project)


def test_models_further_on_stay_hidden_too(project: Path, models: _Models) -> None:
    _run(project, f"{_EMAIL}; {_HIDDEN}")
    assert project_policies(project) is not None
    # gold.letters still reads the column that silver.contacts made before.
    models.queries = (
        _model("silver.contacts", "select email as mail from raw.customers", "raw.customers"),
        _LETTERS,
    )
    assert "greeting" in _hidden(project, old=True)["gold.letters"]


def test_a_model_that_can_no_longer_be_followed_keeps_what_was_hidden(
    project: Path, models: _Models
) -> None:
    _run(project, f"{_EMAIL}; {_HIDDEN}")
    assert project_policies(project) is not None
    models.queries = (
        ModelQuery("silver.contacts", (), "duckdb", ("raw.customers",), why="it is in Python"),
        _LETTERS,
    )
    hidden = _hidden(project, old=True)
    assert hidden["silver.contacts"] == {"contact", "email"}
    assert "greeting" in hidden["gold.letters"]

    # Someone who looked can say that it is fine.
    _run(project, "ALTER TABLE silver.contacts ALTER COLUMN contact DROP LABEL personal")
    hidden = _hidden(project, old=True)
    assert hidden["silver.contacts"] == {"email"}
    assert "greeting" not in hidden["gold.letters"]


def test_what_a_source_had_is_forgotten_with_its_label(project: Path, server: Path) -> None:
    _run(project, f"{_EMAIL}; {_HIDDEN}")
    follow_labels_before_build(project)
    _run(project, "ALTER TABLE raw.customers ALTER COLUMN phone SET LABEL personal")
    _run(project, "ALTER TABLE raw.customers ALTER COLUMN email DROP LABEL personal")
    assert _hidden(project) == {"raw.customers": {"phone"}}


def test_nothing_is_built_when_the_engine_cannot_be_told(
    project: Path, models: _Models, server: Path
) -> None:
    _run(project, f"{_EMAIL}; {_HIDDEN}")
    models.broken = "a bracket is missing"
    with pytest.raises(PhloConfigError, match="nothing was built.*a bracket is missing"):
        follow_labels_before_build(project)
