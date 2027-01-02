"""What each person may see, worked out for engines that they sign in to themselves."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from phlo.security.accounts import EVERY_TABLE, Account, Tables, account_of, people
from phlo.security.labelled import parse_access_policies

SETTINGS = {"environments": {"dev": {}, "prod": {}}, "default_environment": "dev"}


def _rule(roles: list[str], action: str, pattern: str, **more: Any) -> dict[str, Any]:
    return {
        "policy_id": f"{'-'.join(roles)}-{action}-{pattern}",
        "effect": "allow",
        "action": action,
        "principal": {"roles": roles, **more},
        "resource": {"type": "table", "id_pattern": pattern},
    }


def _project(root: Path, users: dict[str, list[str]], *rules: dict[str, Any]) -> Path:
    (root / "access").mkdir()
    roles = {
        "roles": {"admin": {}, "finance": {}, "visitor": {}, "sales": {"inherits": ["finance"]}},
        "subjects": {"users": users, "services": {"loader": ["finance"]}},
    }
    (root / "access/roles.yaml").write_text(yaml.safe_dump(roles))
    (root / "access/policies.yaml").write_text(yaml.safe_dump({"policies": list(rules)}))
    return root


def _one(root: Path, *rules: dict[str, Any], roles: tuple[str, ...] = ("finance",)) -> Account:
    _project(root, {"ana@example.com": list(roles)}, *rules)
    return people(SETTINGS, root)[0]


def test_a_person_reads_and_changes_what_their_roles_allow(tmp_path: Path) -> None:
    ana = _one(
        tmp_path,
        _rule(["finance"], "table.query", "gold.*"),
        _rule(["finance"], "table.write", "env=dev|table_name=scratch.*"),
        _rule(["admin"], "table.query", "*"),
    )
    assert ana.reads == (Tables("gold", "*"),)
    assert ana.writes == (Tables("scratch", "*"),)
    assert ana.may_read("Gold", "orders") and ana.may_read("scratch", "x")
    assert not ana.may_read("silver", "orders")


def test_a_role_brings_what_the_roles_below_it_may_do(tmp_path: Path) -> None:
    ana = _one(tmp_path, _rule(["finance"], "table.query", "gold.*"), roles=("sales",))
    assert ana.reads == (Tables("gold", "*"),)


@pytest.mark.parametrize("pattern", ["*", "env=dev|*", "env=*|table_name=*", "*.*"])
def test_a_rule_about_everything_is_every_table(tmp_path: Path, pattern: str) -> None:
    ana = _one(tmp_path, _rule(["finance"], "table.*", pattern), _rule(["finance"], "*", "gold.*"))
    assert ana.reads == ana.writes == (EVERY_TABLE,)


@pytest.mark.parametrize(
    "rule",
    [
        _rule(["finance"], "table.query", "env=prod|*"),
        _rule(["finance"], "table.query", "env=dev"),
        _rule(["finance"], "table.query", "gold"),
        _rule(["finance"], "table.query", "gold.[ab]*"),
        _rule(["finance"], "table.read", "*"),
        _rule(["finance"], "table.query", "*", attributes={"team": "x"}),
        {
            **_rule(["finance"], "table.query", "*"),
            "resource": {"type": "service", "id_pattern": "*"},
        },
    ],
)
def test_a_rule_that_an_engine_could_take_too_widely_gives_nothing(
    tmp_path: Path, rule: dict[str, Any]
) -> None:
    assert _one(tmp_path, rule).reads == ()


def test_people_have_the_name_that_they_sign_in_with(tmp_path: Path) -> None:
    _project(tmp_path, {"Cg12": ["admin"], "nobody@example.com": []})
    (only,) = people(SETTINGS, tmp_path, also_called={"Cg12": "admin@phlo.localhost"})
    assert only.name == "admin@phlo.localhost"
    assert only.reader.names == {"Cg12", "admin@phlo.localhost"}


def test_without_roles_there_is_nobody(tmp_path: Path) -> None:
    assert people(SETTINGS, tmp_path) == []


def test_an_account_for_a_program_reads_everything_that_no_rule_hides(tmp_path: Path) -> None:
    _project(tmp_path, {}, _rule(["finance"], "table.*", "gold.*"))
    bi = account_of(SETTINGS, "bi", writes=False, root=tmp_path)
    assert (bi.reads, bi.writes) == ((EVERY_TABLE,), ())
    assert account_of(SETTINGS, "bi", writes=True, root=tmp_path).writes == (EVERY_TABLE,)
    # With a role, it may do what the role may, and no more than the project gave it.
    loader = account_of(SETTINGS, "loader", writes=False, root=tmp_path)
    assert (loader.reads, loader.writes) == ((Tables("gold", "*"),), ())
    assert account_of(SETTINGS, "loader", writes=True, root=tmp_path).writes == loader.reads


def test_rules_about_roles_hide_from_whoever_has_none(tmp_path: Path) -> None:
    def entry(column: str, **who: list[str]) -> dict[str, Any]:
        return {"table": "gold.orders", "column_masks": {column: "''"}, **who}

    policies = parse_access_policies(
        {
            "access_policies": [
                entry("a", roles=["sales"]),
                entry("b", except_roles=["finance"]),
                entry("c", users=["bi"]),
            ]
        }
    )
    _project(tmp_path, {"ana": ["finance"], "sam": ["sales"], "root": ["admin"]})

    def hidden(account: Account) -> set[str]:
        return {column for entry in account.hidden(policies) for column in entry.column_masks}

    found = {one.name: hidden(one) for one in people(SETTINGS, tmp_path)}
    assert found["ana"] == set()
    assert "a" in found["sam"]
    assert found["root"] == {"b"}
    assert hidden(account_of(SETTINGS, "bi", writes=False, root=tmp_path)) == {"a", "b", "c"}


def test_a_table_says_what_each_person_sees_of_it(tmp_path: Path, monkeypatch) -> None:
    from phlo.application.access_policies import people_and_table

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    _project(
        tmp_path,
        {"ana": ["finance"], "guest": ["visitor"], "root": ["admin"]},
        _rule(["finance", "admin"], "table.query", "env=dev|table_name=gold.*"),
    )
    hides = {
        "table": "gold.orders",
        "except_roles": ["admin"],
        "column_masks": {"email": "''"},
    }
    settings = {**SETTINGS, "access_policies": [hides]}

    def seen(table: str, environment: str | None = None) -> dict[str, str]:
        people_here = people_and_table(settings, "gold", table, environment)
        return {one.name: one.sees for one in people_here}

    assert seen("orders") == {"ana": "part", "guest": "nothing", "root": "everything"}
    assert seen("other") == {"ana": "everything", "guest": "nothing", "root": "everything"}
    settings["access_policies"] = [hides, {"users": ["ana"], "tables": ["gold.other"]}]
    assert (seen("orders")["ana"], seen("other")["ana"]) == ("nothing", "everything")
    assert set(seen("orders", "prod").values()) == {"nothing"}
    assert people_and_table({"access_policies": [{"table": "x"}]}, "gold", "orders") == []
