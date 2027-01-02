"""Column masks and row filters render only when phlo.yaml asks, and reject bad input clearly."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import yaml
from phlo.capabilities.sql_write import engine_user
from phlo.plugins.compose.service_files import prepare_service_files
from phlo.plugins.discovery.services import ServiceDiscovery
from phlo.security.labelled import parse_access_policies
from phlo.security.reader import Reader

from phlo_trino.access_control import (
    ACCESS_CONTROL_JSON,
    ACCESS_CONTROL_PROPERTIES,
    TrinoAccessPolicyEnforcer,
    generate_preview_files,
    generate_service_files,
    merge_table_rules,
    parse_trino_policies,
    preview_table_rules,
    render_table_rules,
)


def _block(*tables: dict) -> dict:
    return {"access_policies": list(tables)}


EMAIL = {
    "table": "sales.customers",
    "users": ["analyst", "bi.reader"],
    "column_masks": {"email": "'***'", "ssn": "to_hex(sha256(to_utf8(ssn)))"},
    "row_filter": "region = 'EU'",
}


def test_absent_block_renders_nothing_but_stale_removals() -> None:
    assert parse_trino_policies({}) is None
    assert set(generate_service_files({}).values()) == {None}
    assert preview_table_rules({}) == []
    assert generate_preview_files({"trino": {"guardrails": {"query_max_run_time": "1m"}}}) == {
        "trino-preview/table-rules.json": None
    }


def test_rules_restrict_the_listed_users_and_leave_everyone_else_alone() -> None:
    generated = generate_service_files(_block(EMAIL))
    assert "access-control.name=file" in generated["trino/access-control.properties"]
    document = json.loads(generated["trino/access-control.json"])
    metadata, table, spared, _, for_people, fallback = document["tables"]
    assert metadata["table"] == r"customers\$.*" and metadata["privileges"] == []
    assert table["user"] == r"analyst|bi\.reader"
    assert table["schema"] == "sales" and table["table"] == "customers"
    assert table["catalog"] == ".*"
    assert table["privileges"] == ["SELECT"]
    assert table["columns"] == [
        {"name": "email", "mask": "'***'"},
        {"name": "ssn", "mask": "to_hex(sha256(to_utf8(ssn)))"},
    ]
    assert table["filter"] == "region = 'EU'"
    # A person who changes data with SQL sees what the Query page shows them.
    assert re.fullmatch(for_people["user"], engine_user("ana@example.com"))
    assert (for_people["columns"], for_people["filter"]) == (table["columns"], table["filter"])
    # Unless phlo says that the entry is not about them. They cannot show it in a view.
    policies = parse_trino_policies(_block(EMAIL))
    assert policies is not None
    keys = policies.keys_sparing(Reader(frozenset({"ana"}), frozenset(), frozenset()))
    assert re.fullmatch(spared["user"], engine_user("ana@example.com", keys))
    assert not re.fullmatch(spared["user"], engine_user("ana." + keys[0]))
    assert "columns" not in spared and "GRANT_SELECT" not in spared["privileges"]
    # Anyone else keeps every privilege, as without the block.
    assert "user" not in fallback and "OWNERSHIP" in fallback["privileges"]
    # Catalogs stay as open as without the block: WAP creates and drops its
    # branch catalogs, which Trino refuses without a catalog owner rule.
    assert document["catalogs"] == [{"allow": "owner"}]


def test_both_servers_reread_their_rules_so_access_changes_need_no_restart() -> None:
    """A regenerated rules file revokes access within the refresh period (#1570)."""
    from importlib.resources import files

    generated = generate_service_files(_block(EMAIL))
    assert "security.refresh-period=10s" in generated["trino/access-control.properties"]
    preview = files("phlo_trino").joinpath("preview/access-control.properties").read_text()
    assert "security.refresh-period=10s" in preview
    entrypoint = files("phlo_trino").joinpath("preview/entrypoint.sh").read_text()
    # The preview merges the table rules at start, so it must merge them again
    # when `phlo services init` rewrites them.
    assert "rules_stamp" in entrypoint and "build_rules" in entrypoint
    # Without DAC_OVERRIDE, root can only write the new rules in a folder of its own.
    handed_over = entrypoint.index('chown -R trino:trino "$config"')
    assert entrypoint.index('chown root:root "$config/preview"') > handed_over


def test_except_users_restricts_everyone_else() -> None:
    entry = {**EMAIL, "users": None}
    entry.pop("users")
    entry["except_users"] = ["dagster", "phlo-dagster"]
    (_, table, *_) = json.loads(generate_service_files(_block(entry))["trino/access-control.json"])[
        "tables"
    ]
    assert table["user"] == r"(?!(?:dagster|phlo\-dagster)$).+"


def test_catalog_scope_is_optional() -> None:
    rules = render_table_rules(parse_trino_policies(_block({**EMAIL, "catalog": "iceberg"})))
    # In the branches' catalogs too for people, who can change a branch.
    assert [rule["catalog"] for rule in rules] == ["iceberg"] * 2 + ["iceberg(_.*)?"] * 3


def test_preview_hides_from_everyone_it_does_not_know_and_merges_ahead() -> None:
    (rendered,) = generate_preview_files(_block(EMAIL)).values()
    document = {"tables": json.loads(rendered)[:-1]}
    assert json.loads(rendered)[-1]["privileges"]  # closing allow rule
    assert [rule["user"] for rule in document["tables"][1:]] == [".*"] * 2
    # A view that somebody made of the table can be read too, with the same masks.
    assert document["tables"][-1]["privileges"] == ["SELECT", "GRANT_SELECT"]
    assert document["tables"][-1]["columns"]
    # Its catalogs have names of their own, so a policy of one catalog holds in them all.
    scoped = preview_table_rules(_block({**EMAIL, "catalog": "iceberg"}))
    assert {rule["catalog"] for rule in scoped} == {".*"}

    existing = {"catalogs": [{"allow": "all"}], "queries": [{"allow": ["execute"]}]}
    merged = merge_table_rules(existing, document["tables"])
    assert merged["catalogs"] == existing["catalogs"] and merged["queries"] == existing["queries"]
    assert merged["tables"][: len(document["tables"])] == document["tables"]
    assert merged["tables"][-1]["privileges"]  # closing allow rule

    own = {"tables": [{"user": "x", "privileges": ["SELECT"]}]}
    assert merge_table_rules(own, document["tables"])["tables"][-1] == own["tables"][0]
    assert merge_table_rules(existing, []) == existing


@pytest.mark.parametrize(
    ("tables", "message"),
    [
        (
            [{"table": "customers", "users": ["a"], "row_filter": "x = 1"}],
            "access_policies.0.table",
        ),
        ([{"table": "s.t", "row_filter": "x = 1"}], "set either users"),
        (
            [{"table": "s.t", "users": ["a"], "except_users": ["b"], "row_filter": "x = 1"}],
            "set either users",
        ),
        ([{"table": "s.t", "users": ["a"]}], "column_masks and/or row_filter"),
        ([{"table": "s.t", "users": ["a b"], "row_filter": "x = 1"}], "access_policies.0.users"),
        ([{"table": "s.t", "users": ["a"], "column_masks": {"e\nmail": "'*'"}}], "column_masks"),
        (
            [{"table": "s.t", "users": ["a"], "column_masks": {"email": "'*"}}],
            "access_policies.0.column_masks.email",
        ),
        ([{"table": "s.t", "users": ["a"], "column_masks": {"email": ""}}], "must not be empty"),
        (
            [{"table": "s.t", "users": ["a"], "row_filter": "region ="}],
            "access_policies.0.row_filter",
        ),
        (
            [{"table": "s.t", "users": ["a"], "row_filter": "a = 1; b = 2"}],
            "access_policies.0.row_filter",
        ),
        (
            [{"table": "s.t", "users": ["a"], "row_filter": "x = 1", "rows": 1}],
            "access_policies.0.rows",
        ),
        (
            [
                {"table": "s.t", "users": ["a"], "row_filter": "x = 1"},
                {"table": "s.t", "users": ["a", "b"], "column_masks": {"c": "'*'"}},
            ],
            "access_policies.1: user 'a' is already restricted",
        ),
        (
            [
                {"table": "s.t", "users": ["a"], "row_filter": "x = 1"},
                {"table": "s.t", "except_users": ["b"], "row_filter": "x = 2"},
            ],
            "access_policies.1: s.t is already covered by entry 0",
        ),
        ([], "access_policies: must be a list"),
    ],
)
def test_invalid_blocks_name_the_key(tables: list, message: str) -> None:
    with pytest.raises(ValueError, match=message) as error:
        parse_trino_policies(_block(*tables))
    assert str(error.value).startswith("access_policies")


def test_a_mask_trino_cannot_parse_is_refused() -> None:
    """sqlglot reads left() as Trino SQL; Trino then fails every query on the table."""
    mask = {"table": "s.t", "users": ["a"], "column_masks": {"name": "left(name, 1) || '.'"}}
    with pytest.raises(ValueError, match=r"column_masks\.name: .*use substr\(\)"):
        parse_trino_policies(_block(mask))
    mask["column_masks"] = {"name": "substr(name, 1, 1) || '.'"}
    parse_trino_policies(_block(mask))


def test_non_list_shapes_name_the_key() -> None:
    with pytest.raises(ValueError, match="access_policies: must be a list"):
        parse_access_policies({"access_policies": {"tables": []}})


def test_different_tables_and_disjoint_users_may_share_entries() -> None:
    parse_trino_policies(
        _block(
            {"table": "s.t", "users": ["a"], "row_filter": "x = 1"},
            {"table": "s.t", "users": ["b"], "row_filter": "x = 2"},
            {"table": "s.u", "users": ["a"], "row_filter": "x = 1"},
        )
    )


def _plan(project: Path, service: str, config: dict | None):
    if config is not None:
        (project / "phlo.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")
    return prepare_service_files([ServiceDiscovery().discover()[service]], project / ".phlo")


def test_default_plan_adds_and_changes_nothing(tmp_path: Path) -> None:
    for service in ("trino", "trino-preview"):
        plan = _plan(tmp_path, service, None)
        assert all(content is None for _, content in plan.files.values())
        assert not plan.overridden


def test_plan_writes_then_removes_the_access_control_files(tmp_path: Path) -> None:
    plan = _plan(tmp_path, "trino", _block(EMAIL))
    plan.write()
    state = tmp_path / ".phlo" / "trino"
    assert "access-control.name=file" in (state / "access-control.properties").read_text()
    assert json.loads((state / "access-control.json").read_text())["tables"]

    preview = _plan(tmp_path, "trino-preview", None)
    preview.write()
    assert json.loads((tmp_path / ".phlo" / "trino-preview" / "table-rules.json").read_text())

    _plan(tmp_path, "trino", {"name": "p"}).write()
    _plan(tmp_path, "trino-preview", None).write()
    assert not (state / "access-control.properties").exists()
    assert not (state / "access-control.json").exists()
    assert not (tmp_path / ".phlo" / "trino-preview" / "table-rules.json").exists()


def test_invalid_block_fails_the_plan(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="access_policies.0.row_filter"):
        _plan(tmp_path, "trino", _block({"table": "s.t", "users": ["a"], "row_filter": "x ="}))


def test_trino_declares_the_enforcer_capability() -> None:
    from phlo_trino.plugin import TrinoResourceProvider

    (spec,) = TrinoResourceProvider().get_access_policy_enforcers()
    assert spec.name == "trino"
    # The main server knows its own users; phlo tells the preview server who reads.
    assert [(surface.name, surface.applies_to) for surface in spec.surfaces] == [
        ("trino", "listed_users"),
        ("trino-preview", "readers"),
    ]
    with pytest.raises(ValueError, match="access_policies.0.row_filter"):
        spec.provider.validate(
            parse_access_policies(_block({"table": "s.t", "users": ["a"], "row_filter": "x ="}))
        )


ALLOW = {"users": ["consumer_a"], "tables": ["sales.orders", "marts.*"]}


def _table_rules(*entries: dict) -> list[dict]:
    return json.loads(generate_service_files(_block(*entries))["trino/access-control.json"])[
        "tables"
    ]


def test_allow_list_grants_its_tables_then_denies_everything_else() -> None:
    orders, marts, deny, *rest = _table_rules(ALLOW)
    assert orders == {
        "user": "consumer_a",
        "catalog": ".*",
        "schema": "sales",
        "table": r"orders(\$.*)?",
        "privileges": ["SELECT"],
    }
    assert marts["schema"] == "marts" and marts["table"] == ".*"
    assert marts["privileges"] == ["SELECT"]
    # The closing deny comes before every other rule, so a table created later
    # is not readable by consumer_a.
    assert deny == {"user": "consumer_a", "privileges": []}
    # Users no allow-list names keep the old behaviour.
    assert "user" not in rest[-1] and "OWNERSHIP" in rest[-1]["privileges"]


def test_allow_list_keeps_masks_for_restricted_tables() -> None:
    masked = {**EMAIL, "users": ["consumer_a"]}
    rules = _table_rules({**ALLOW, "tables": ["sales.customers"]}, masked)
    hidden, customers, allowed, deny = rules[:4]
    assert hidden["user"] == "consumer_a" and hidden["privileges"] == []
    assert customers["user"] == "consumer_a" and customers["table"] == "customers"
    assert customers["columns"][0] == {"name": "email", "mask": "'***'"}
    assert customers["filter"] == "region = 'EU'"
    assert allowed["table"] == r"customers(\$.*)?"
    assert deny == {"user": "consumer_a", "privileges": []}
    # The table policy itself still follows for its users.
    assert rules[5]["user"] == "consumer_a" and rules[5]["columns"]


def test_allow_list_skips_policies_that_do_not_restrict_the_user() -> None:
    rules = _table_rules({**ALLOW, "tables": ["sales.customers"]}, EMAIL)
    allowed, deny = rules[:2]
    assert allowed["table"] == r"customers(\$.*)?" and "columns" not in allowed
    assert deny == {"user": "consumer_a", "privileges": []}


def test_allow_list_catalog_scope() -> None:
    allowed, _ = _table_rules({**ALLOW, "tables": ["sales.orders"], "catalog": "iceberg"})[:2]
    assert allowed["catalog"] == "iceberg"


def test_preview_server_ignores_allow_lists() -> None:
    policies = parse_trino_policies(_block(ALLOW, EMAIL))
    assert all(
        rule.get("user") != "consumer_a" for rule in preview_table_rules(_block(ALLOW, EMAIL))
    )
    assert policies is not None and policies.allow_listed_users == ["consumer_a"]


@pytest.mark.parametrize(
    ("entries", "message"),
    [
        ([{"users": ["a"], "tables": ["orders"]}], "access_policies.0.tables: 'orders' must be"),
        (
            [EMAIL, {"users": ["a b"], "tables": ["sales.orders"]}],
            "access_policies.1.users",
        ),
        ([{"users": [], "tables": ["sales.orders"]}], "access_policies.0.users"),
        ([{"users": ["a"], "tables": ["sales.orders"], "extra": 1}], "access_policies.0.extra"),
    ],
)
def test_invalid_allow_lists_name_their_position(entries: list, message: str) -> None:
    with pytest.raises(ValueError, match=message.replace(".", r"\.")):
        parse_access_policies(_block(*entries))


def test_overlap_errors_name_the_phlo_yaml_position() -> None:
    with pytest.raises(ValueError, match=r"access_policies\.2: user 'analyst'"):
        parse_access_policies(_block(EMAIL, ALLOW, {**EMAIL, "users": ["analyst"]}))


def test_preview_rebuilds_its_rules_when_the_table_rules_change(tmp_path: Path) -> None:
    """The preview entrypoint's merge runs again on change and keeps good rules on error."""
    import shutil
    import subprocess
    from importlib.resources import files

    bash = shutil.which("bash")
    assert bash is not None, "bash is needed to run the preview entrypoint's functions"
    script = files("phlo_trino").joinpath("preview/entrypoint.sh").read_text()
    functions = script[script.index("build_rules() {") : script.index("build_rules || exit 1")]
    source, templates, config = (tmp_path / name for name in ("source", "templates", "config"))
    for directory in (source, templates, config / "preview"):
        directory.mkdir(parents=True)
    (source / "access-control.json").write_text('{\n  "catalogs": []\n}\n')
    harness = (
        f'source_dir="{source}"; templates="{templates}"; config="{config}"\n'
        f"{functions}\n"
        'build_rules; before="$(rules_stamp)"\n'
        f'printf \'[{{"table": "events"}}]\' > "{templates}/table-rules.json"\n'
        '[ "$(rules_stamp)" != "$before" ] && build_rules\n'
    )
    subprocess.run([bash, "-euo", "pipefail", "-c", harness], check=True)

    merged = json.loads((config / "preview" / "access-control.json").read_text())
    assert merged == {"catalogs": [], "tables": [{"table": "events"}]}


def test_empty_allow_list_holds_the_user_at_no_access() -> None:
    # Revoking a user's last table keeps them closed instead of reopening
    # every table through the read group (#1595).
    rules = json.loads(
        generate_service_files(
            {
                **_block(
                    {"users": ["analyst_a"], "tables": []},
                    {"users": ["analyst_b"], "tables": ["sales.orders"]},
                ),
                "query_auth": {"enabled": True},
            }
        )["trino/access-control.json"]
    )["tables"]
    a_rules = [rule for rule in rules if rule.get("user") == "analyst_a"]
    assert a_rules == [{"user": "analyst_a", "privileges": []}]
    assert rules.index(a_rules[0]) < rules.index({"group": "phlo_read", "privileges": ["SELECT"]})


def _first_match(
    rules: list[dict],
    user: str,
    table: str = "customers",
    *,
    group: str | None = None,
    catalog: str = "iceberg",
) -> dict:
    """The rule that Trino goes by: the first one that matches."""
    return next(
        rule
        for rule in rules
        if re.fullmatch(rule.get("user", ".*"), user)
        and rule.get("group", group) == group
        and re.fullmatch(rule.get("catalog", ".*"), catalog)
        and re.fullmatch(rule.get("schema", ".*"), "sales")
        and re.fullmatch(rule.get("table", ".*"), table)
    )


@pytest.mark.parametrize("roles", [(), ("a",), ("b",), ("a", "b"), ("c",), ("a", "b", "c")])
@pytest.mark.parametrize("name", ["ana", "bo", "zoe"])
def test_each_reader_gets_every_entry_about_them_and_no_other(
    roles: tuple[str, ...], name: str
) -> None:
    def entry(who: dict, column: str) -> dict:
        return {"table": "sales.customers", **who, "column_masks": {column: "''"}}

    config = _block(
        entry({"roles": ["a"]}, "one"),
        entry({"except_roles": ["b"]}, "two"),
        entry({"users": ["ana"]}, "three"),
        entry({"users": ["bo"]}, "four"),
    )
    policies = parse_trino_policies(config)
    assert policies is not None
    reader = Reader(frozenset({name}), frozenset(roles), frozenset(roles))
    keys = policies.keys_sparing(reader)
    expected = {
        *(["one"] if "a" in roles else []),
        *(["two"] if "b" not in roles else []),
        *(["three"] if name == "ana" else []),
        *(["four"] if name == "bo" else []),
    }
    preview = "phlo_api_preview_prod" + "".join(f".{key}" for key in keys)
    main = json.loads(generate_service_files(config)["trino/access-control.json"])["tables"]
    for rules, user in (
        (preview_table_rules(config), preview),
        (main, engine_user("someone@example.com", keys)),
    ):
        rule = _first_match(rules, user)
        assert {column["name"] for column in rule.get("columns", [])} == expected
        assert ("INSERT" in rule["privileges"]) is not bool(expected)
        hidden = _first_match(rules, user, "customers$files")
        assert (hidden["privileges"] == []) is bool(expected)


def _masks(rule: dict) -> set[str]:
    return {column["name"] for column in rule.get("columns", [])}


def test_an_entry_for_one_catalog_holds_in_no_other() -> None:
    def entry(who: dict, column: str, catalog: str | None) -> dict:
        return {
            "table": "sales.customers",
            **who,
            "column_masks": {column: "''"},
            **({"catalog": catalog} if catalog else {}),
        }

    config = _block(
        entry({"roles": ["a"]}, "one", "prod"),
        entry({"roles": ["a"]}, "two", "prod_eu"),
        entry({"users": ["ana"]}, "three", None),
        entry({"roles": ["b"]}, "four", None),
    )
    rules = render_table_rules(parse_trino_policies(config))
    person = engine_user("someone@example.com", [])
    for catalog, inside in (("prod", {"one"}), ("prod_eu", {"two"}), ("other", set())):
        signed_in = _first_match(rules, "bi", group="phlo_read", catalog=catalog)
        assert _masks(signed_in) == {*inside, "four"}
        ana = _first_match(rules, "ana", group="phlo_read", catalog=catalog)
        assert _masks(ana) == {*inside, "three", "four"}
        assert inside <= _masks(_first_match(rules, person, catalog=catalog))
    assert _masks(_first_match(rules, person, catalog="other")) == {"three", "four"}
    # The catalog of a branch hides what the catalog itself does.
    assert _masks(_first_match(rules, person, catalog="prod_fix")) == {"one", "three", "four"}
    assert "one" in _masks(_first_match(rules, person, catalog="prod_eu"))


def test_who_is_spared_by_one_entry_about_roles_still_gets_the_others() -> None:
    def entry(who: dict, column: str) -> dict:
        return {"table": "sales.customers", **who, "column_masks": {column: "''"}}

    config = _block(
        entry({"except_roles": ["finance"], "except_users": ["bi"]}, "email"),
        entry({"roles": ["analyst"]}, "phone"),
        entry({"users": ["bi"]}, "name"),
    )
    rules = render_table_rules(parse_trino_policies(config))
    assert _masks(_first_match(rules, "bi", group="phlo_read")) == {"phone", "name"}
    assert _masks(_first_match(rules, "other", group="phlo_read")) == {"email", "phone"}


def test_a_key_that_trino_does_not_know_spares_nobody() -> None:
    config = _block(EMAIL)
    for user in ("phlo_api_preview_prod.0123456789ab", "phlo_api_preview_prod", "dagster"):
        assert _first_match(preview_table_rules(config), user)["columns"]


def test_an_entry_about_roles_holds_for_all_who_sign_in_to_only_read() -> None:
    rules = render_table_rules(
        parse_trino_policies(
            _block({**EMAIL, "users": None, "except_roles": ["finance"], "except_users": ["bi"]})
        )
    )
    ours = [rule for rule in rules if rule.get("group") == "phlo_read"]
    assert ours and all(rule["user"] == "(?!(?:bi)$).+" for rule in ours)


def test_a_running_trino_is_told_of_a_change() -> None:
    enforcer = TrinoAccessPolicyEnforcer()
    hides = _block({"table": "gold.customers", "users": ["bi"], "column_masks": {"email": "'***'"}})

    first = enforcer.change_while_running({}, hides)
    again = enforcer.change_while_running(hides, hides)
    last = enforcer.change_while_running(hides, {})

    assert first.restart == ("trino",)
    assert first.files[ACCESS_CONTROL_PROPERTIES] is not None
    assert again.restart == ()
    # It still reads the rules, which must not be missing then.
    assert last.restart == ()
    assert last.files[ACCESS_CONTROL_PROPERTIES] is None
    assert json.loads(str(last.files[ACCESS_CONTROL_JSON]))["tables"][0].get("columns") is None


def test_a_trino_without_sign_in_hides_nothing_by_role_and_phlo_says_so() -> None:
    enforcer = TrinoAccessPolicyEnforcer()
    hides = _block(
        {"table": "gold.customers", "roles": ["sales"], "column_masks": {"email": "'***'"}}
    )

    change = enforcer.change_while_running({}, hides)
    assert change.restart == ()
    assert "does not know who they are" in change.notes[1]
    assert "within 15 seconds" in change.notes[0]
    assert change.files["trino-preview/table-rules.json"] is not None
    assert not enforcer.change_while_running(hides, hides).notes

    signed_in = {"query_auth": {"enabled": True}}
    assert len(enforcer.change_while_running(signed_in, {**signed_in, **hides}).notes) == 1


def test_names_with_capitals_match_the_names_that_trino_knows() -> None:
    entry = {
        "table": "Sales.Customers",
        "catalog": "Lake",
        "users": ["Ana"],
        "column_masks": {"Email": "'***'"},
    }
    masked = next(rule for rule in _table_rules(entry) if "columns" in rule)
    assert re.fullmatch(masked["catalog"], "lake")
    assert (masked["schema"], masked["table"]) == ("sales", "customers")
    assert masked["columns"] == [{"name": "email", "mask": "'***'"}]
    # Trino compares user names as they are.
    assert re.fullmatch(masked["user"], "Ana") and not re.fullmatch(masked["user"], "ana")


def test_two_masks_for_one_column_are_refused() -> None:
    masks = {"Email": "'***'", "email": "NULL"}
    with pytest.raises(ValueError, match="two masks"):
        _table_rules({"table": "sales.customers", "users": ["ana"], "column_masks": masks})


def test_a_label_becomes_a_rule_for_each_table(monkeypatch: pytest.MonkeyPatch) -> None:
    from phlo.security import labelled
    from phlo.security.labels import Followed

    found = {"gold.letters": {"greeting": {"personal": None}}}
    monkeypatch.setattr(labelled, "followed_labels", lambda *_args: Followed(found))
    config = _block({"label": "personal", "except_roles": ["admin"]})

    rules = preview_table_rules(config)
    assert rules[-1]["table"] == "letters"
    assert rules[-1]["columns"] == [
        {"name": "greeting", "mask": 'CASE WHEN FALSE THEN "greeting" END'}
    ]
    enforcer = TrinoAccessPolicyEnforcer()
    change = enforcer.change_while_running(config, config)
    # Whoever writes the files waits until both servers have read them.
    assert change.settles > 10

    # The main server goes by these rules from its start, also while no table has the label.
    found.clear()
    assert generate_service_files(config)[ACCESS_CONTROL_PROPERTIES] is not None
