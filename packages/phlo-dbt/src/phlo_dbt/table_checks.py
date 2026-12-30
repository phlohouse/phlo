"""dbt tests as SQL that runs again when a person changes a model's table by hand."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from phlo.table_checks import TableCheck, not_empty, one_of, unique


def dbt_table_checks(unique_id: str, table: str, nodes: Mapping[str, Any]) -> list[TableCheck]:
    """The tests of the model ``unique_id``, which builds ``table``.

    dbt's own generic tests are written from their arguments. Any other test is
    here only when the manifest holds its compiled SQL.
    """
    checks = []
    for test_id, test in nodes.items():
        if not str(test_id).startswith("test.") or not isinstance(test, Mapping):
            continue
        if not _is_about(unique_id, test):
            continue
        check = _generic(table, test) or _compiled(test, nodes)
        if check is not None:
            checks.append(check)
    return checks


def _is_about(unique_id: str, test: Mapping[str, Any]) -> bool:
    attached = test.get("attached_node")
    if isinstance(attached, str):
        return attached == unique_id
    return unique_id in _parents(test)


def _parents(test: Mapping[str, Any]) -> list[str]:
    depends_on = test.get("depends_on")
    parents = depends_on.get("nodes") if isinstance(depends_on, Mapping) else None
    return [str(parent) for parent in parents or ()]


def _generic(table: str, test: Mapping[str, Any]) -> TableCheck | None:
    config = test.get("config")
    if isinstance(config, Mapping) and config.get("where"):
        return None  # It is about some rows only.
    described = test.get("test_metadata")
    described = described if isinstance(described, Mapping) else {}
    arguments = described.get("kwargs")
    arguments = arguments if isinstance(arguments, Mapping) else {}
    kind, column, name = described.get("name"), arguments.get("column_name"), _name(test)
    columns = arguments.get("combination_of_columns")
    if kind == "unique_combination_of_columns" and isinstance(columns, list) and columns:
        return unique(table, [str(item) for item in columns], name=name)
    if not isinstance(column, str):
        return None
    if kind == "not_null":
        return not_empty(table, column, name=name)
    if kind == "unique":
        return unique(table, [column], name=name)
    if kind == "accepted_values":
        return one_of(table, column, arguments.get("values") or (), name=name)
    return None


def _compiled(test: Mapping[str, Any], nodes: Mapping[str, Any]) -> TableCheck | None:
    sql = test.get("compiled_code")
    if not isinstance(sql, str) or not sql.strip():
        return None
    # dbt names the catalog it compiled for. Without it the check follows the
    # person to the environment that they are in.
    for node in (nodes.get(parent) for parent in _parents(test)):
        if isinstance(node, Mapping) and isinstance(node.get("relation_name"), str):
            here = f'"{node.get("schema")}"."{node.get("alias") or node.get("name")}"'
            sql = sql.replace(node["relation_name"], here)
    name = _name(test)
    return TableCheck(name, _description(test) or f"The test {name}", sql)


def _description(test: Mapping[str, Any]) -> str:
    """What the project says of a test."""
    said = test.get("description")
    return " ".join(said.split()) if isinstance(said, str) else ""


def _name(test: Mapping[str, Any]) -> str:
    return str(test.get("name") or "test")
