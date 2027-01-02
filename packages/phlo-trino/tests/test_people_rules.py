"""Trino gives each person who signs in the same answer as Observatory."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
import yaml
from phlo.security.access_policy import KEY
from phlo.security.accounts import EVERY_TABLE, Account, Tables
from phlo.security.reader import Reader

from phlo_trino.access_control import (
    ACCESS_CONTROL_JSON,
    PeopleRules,
    TrinoAccessPolicyEnforcer,
    generate_service_files,
    parse_trino_policies,
    people_rules,
    signed_in_rules,
)

MASKED = {
    "table": "gold.orders",
    "except_roles": ["admin"],
    "column_masks": {"email": "'***'"},
}


def _account(
    name: str,
    role: str,
    reads: tuple[Tables, ...] = (EVERY_TABLE,),
    writes: tuple[Tables, ...] = (),
) -> Account:
    held = frozenset({role})
    return Account(name, Reader(frozenset({name}), held, held), reads, writes)


def _document(accounts: list[Account], *entries: dict[str, Any]) -> dict[str, Any]:
    access = parse_trino_policies({KEY: list(entries)}) if entries else None
    return signed_in_rules([], known=people_rules(accounts, access))


def _rule(
    document: dict[str, Any],
    user: str,
    schema: str,
    table: str,
    *,
    catalog: str = "iceberg",
    section: str = "tables",
) -> dict[str, Any]:
    """The rule that Trino goes by: the first one that matches, for someone in no group.

    Trino refuses what no rule matches.
    """
    asked = {"user": user, "catalog": catalog, "schema": schema, "table": table}
    found = (
        rule
        for rule in document[section]
        if "group" not in rule
        and all(re.fullmatch(rule.get(key, ".*"), value) for key, value in asked.items())
    )
    return next(found, {"privileges": []})


def _may(document: dict[str, Any], *asked: str, **more: str) -> list[str]:
    return _rule(document, *asked, **more)["privileges"]


def test_a_rule_about_roles_hides_from_people_who_connect_themselves() -> None:
    document = _document(
        [_account("ana@example.com", "finance"), _account("root@example.com", "admin")], MASKED
    )
    ana = _rule(document, "ana@example.com", "gold", "orders")
    assert [column["name"] for column in ana["columns"]] == ["email"]
    assert ana["privileges"] == ["SELECT"]
    assert _rule(document, "ANA@Example.com", "gold", "orders") == ana
    assert "columns" not in _rule(document, "root@example.com", "gold", "orders")
    # The files of a table hold what is hidden, in the low and high value of each column.
    assert _may(document, "ana@example.com", "gold", "orders$files") == []
    assert _may(document, "ana@example.com", "gold", "other$files") == ["SELECT"]


def test_people_reach_only_what_their_role_may_read_or_change() -> None:
    ana = _account("ana", "finance", (Tables("gold", "*"),), (Tables("scratch", "my_*"),))
    document = _document([ana])
    assert _may(document, "ana", "gold", "orders") == ["SELECT"]
    assert _may(document, "ana", "golden", "orders") == []
    assert _may(document, "ana", "silver", "orders") == []
    assert "INSERT" in _may(document, "ana", "scratch", "my_notes")
    assert _may(document, "ana", "scratch", "other") == []
    assert _may(document, "ana", "runtime", "queries", catalog="system") == []
    assert _may(document, "ana", "jdbc", "tables", catalog="system") == ["SELECT"]
    assert _rule(document, "ana", "", "", section="catalogs")["allow"] == "all"
    assert _rule(document, "ana", "gold", "", section="schemas")["owner"] is False


def test_a_masked_table_can_not_be_changed_by_whoever_it_hides_from() -> None:
    document = _document([_account("ana", "finance", writes=(EVERY_TABLE,))], MASKED)
    assert _may(document, "ana", "gold", "orders") == ["SELECT"]
    assert "INSERT" in _may(document, "ana", "gold", "other")


def test_a_rule_opens_no_table_that_the_role_may_not_read() -> None:
    document = _document([_account("ana", "finance", (Tables("silver", "*"),))], MASKED)
    assert _may(document, "ana", "gold", "orders") == []


def test_an_allow_list_and_the_role_both_have_to_allow_a_table() -> None:
    allow = {"users": ["ana"], "tables": ["gold.*", "silver.people"]}
    ana = _account("ana", "finance", (Tables("gold", "*"), Tables("raw", "*")), (EVERY_TABLE,))
    document = _document([ana], allow, MASKED)
    assert _may(document, "ana", "gold", "other") == ["SELECT"]
    assert _rule(document, "ana", "gold", "orders")["columns"]
    assert _may(document, "ana", "silver", "people") == ["SELECT"]
    assert _may(document, "ana", "raw", "people") == []
    assert _rule(document, "ana", "", "", section="catalogs")["allow"] == "read-only"


def test_nobody_reads_the_queries_of_others_however_much_their_role_allows() -> None:
    document = _document([_account("root", "admin", writes=(EVERY_TABLE,))])
    assert "INSERT" in _may(document, "root", "gold", "orders")
    assert _may(document, "root", "runtime", "queries", catalog="system") == []
    assert _may(document, "root", "jdbc", "tables", catalog="system") == ["SELECT"]


def test_an_allow_list_counts_under_each_name_that_someone_has() -> None:
    ana = Account(
        "ana@example.com",
        Reader(frozenset({"ana@example.com", "sub-12"}), frozenset(), frozenset()),
        (EVERY_TABLE,),
        (),
    )
    document = _document([ana], {"users": ["sub-12"], "tables": ["gold.orders"]})
    assert _may(document, "ana@example.com", "gold", "orders") == ["SELECT"]
    assert _may(document, "ana@example.com", "gold", "other") == []


def test_people_come_before_the_services_and_nobody_else_gets_in() -> None:
    document = _document([_account("ana", "finance", (Tables("gold", "*"),))])
    assert _may(document, "sam", "gold", "orders") == []
    assert people_rules([], None) == PeopleRules()


def _settings(**query_auth: Any) -> dict[str, Any]:
    return {
        "query_auth": {"enabled": True, **query_auth},
        "services": {"oauth2-proxy": {"enabled": True}},
        "authentication": {"provider": "jwt"},
        "environments": {"dev": {}},
        KEY: [MASKED],
    }


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "access").mkdir()
    roles = {
        "roles": {"admin": {}, "finance": {}},
        "subjects": {"users": {"ana@example.com": ["finance"], "phlo-dagster": ["admin"]}},
    }
    rule = {
        "policy_id": "gold",
        "effect": "allow",
        "action": "table.query",
        "principal": {"roles": ["finance", "admin"]},
        "resource": {"type": "table", "id_pattern": "gold.*"},
    }
    (tmp_path / "access/roles.yaml").write_text(yaml.safe_dump(roles))
    (tmp_path / "access/policies.yaml").write_text(yaml.safe_dump({"policies": [rule]}))
    (tmp_path / "phlo.yaml").write_text("name: demo\n")
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _generated(settings: dict[str, Any]) -> dict[str, Any]:
    return json.loads(str(generate_service_files(settings)[ACCESS_CONTROL_JSON]))


def test_the_files_give_trino_the_people_of_the_project(project: Path) -> None:
    document = _generated(_settings(users=[{"user": "bi", "access": "write"}]))
    assert _rule(document, "ana@example.com", "gold", "orders")["columns"]
    assert _may(document, "ana@example.com", "silver", "orders") == []
    # Without a role, a program reads everything that no rule hides.
    assert _rule(document, "bi", "gold", "orders")["columns"]
    assert "INSERT" in _may(document, "bi", "silver", "orders")
    # Nobody gets the name of a service by being listed.
    assert not any("phlo" in rule.get("user", "") for rule in document["catalogs"])


def test_without_their_own_account_people_get_nothing_from_trino(project: Path) -> None:
    document = _generated(_settings(identity_provider={"enabled": False}))
    assert _may(document, "ana@example.com", "gold", "orders") == []


def test_a_changed_role_reaches_a_running_trino(project: Path) -> None:
    settings = _settings()
    change = TrinoAccessPolicyEnforcer().change_while_running(settings, settings)
    document = json.loads(str(change.files[ACCESS_CONTROL_JSON]))
    assert _may(document, "ana@example.com", "gold", "other") == ["SELECT"]
    assert change.restart == ()
