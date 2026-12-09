"""Column masks and row filters render only when phlo.yaml asks, and reject bad input clearly."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from phlo.plugins.compose.service_files import prepare_service_files
from phlo.plugins.discovery.services import ServiceDiscovery
from phlo.security.access_policy import parse_access_policies
from phlo_trino.access_control import (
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
    metadata, table, fallback = document["tables"]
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
    # Anyone else keeps every privilege, as without the block.
    assert "user" not in fallback and "OWNERSHIP" in fallback["privileges"]


def test_except_users_restricts_everyone_else() -> None:
    entry = {**EMAIL, "users": None}
    entry.pop("users")
    entry["except_users"] = ["dagster", "phlo-dagster"]
    (_, table, _) = json.loads(generate_service_files(_block(entry))["trino/access-control.json"])[
        "tables"
    ]
    assert table["user"] == r"(?!(?:dagster|phlo\-dagster)$).+"


def test_catalog_scope_is_optional() -> None:
    rules = render_table_rules(parse_trino_policies(_block({**EMAIL, "catalog": "iceberg"})))
    assert {rule["catalog"] for rule in rules} == {"iceberg"}


def test_preview_applies_to_every_identity_and_merges_ahead_of_existing_rules() -> None:
    (rendered,) = generate_preview_files(_block(EMAIL)).values()
    document = {"tables": json.loads(rendered)[:-1]}
    assert json.loads(rendered)[-1]["privileges"]  # closing allow rule
    assert {rule["user"] for rule in document["tables"]} == {".*"}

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
        ([{"table": "s.t", "row_filter": "x = 1"}], "exactly one of users"),
        (
            [{"table": "s.t", "users": ["a"], "except_users": ["b"], "row_filter": "x = 1"}],
            "exactly",
        ),
        ([{"table": "s.t", "users": ["a"]}], "column_masks and/or row_filter"),
        ([{"table": "s.t", "users": ["a b"], "row_filter": "x = 1"}], "access_policies.0.users"),
        ([{"table": "s.t", "users": ["a"], "column_masks": {"e mail": "'*'"}}], "column_masks"),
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
    # The main server knows who queries; the preview server runs as a service identity.
    assert [(surface.name, surface.applies_to) for surface in spec.surfaces] == [
        ("trino", "listed_users"),
        ("trino-preview", "everyone"),
    ]
    with pytest.raises(ValueError, match="access_policies.0.row_filter"):
        spec.provider.validate(
            parse_access_policies(_block({"table": "s.t", "users": ["a"], "row_filter": "x ="}))
        )
