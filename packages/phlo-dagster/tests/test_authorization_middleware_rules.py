"""Behavioral rules for Dagster GraphQL authorization middleware operation and resource extraction."""

from __future__ import annotations

from types import SimpleNamespace

from phlo_dagster import authorization_middleware


def test_get_operation_name_returns_name_value_or_none() -> None:
    mw = authorization_middleware.DagsterGraphQLAuthorizationMiddleware()
    info_named = SimpleNamespace(operation=SimpleNamespace(name=SimpleNamespace(value="LaunchRun")))
    info_anon = SimpleNamespace(operation=SimpleNamespace(name=None))
    info_empty = SimpleNamespace(operation=None)

    assert mw._get_operation_name(info_named) == "LaunchRun"
    assert mw._get_operation_name(info_anon) is None
    assert mw._get_operation_name(info_empty) is None


def test_is_known_field_allows_introspection_and_rejects_unknown_fields() -> None:
    mw = authorization_middleware.DagsterGraphQLAuthorizationMiddleware()
    schema_info = SimpleNamespace(
        field_name="__schema",
        operation=SimpleNamespace(operation="query"),
    )
    type_info = SimpleNamespace(
        field_name="__type",
        operation=SimpleNamespace(operation="query"),
    )
    unknown_info = SimpleNamespace(
        field_name="definitelyUnknownGraphQLField",
        operation=SimpleNamespace(operation="query"),
    )
    assert mw._is_known_field(schema_info) is True
    assert mw._is_known_field(type_info) is True
    assert mw._is_known_field(unknown_info) is False


def test_graphql_resource_ids_extracts_bulk_targets_by_field_type() -> None:
    mw = authorization_middleware.DagsterGraphQLAuthorizationMiddleware()
    dummy_spec = SimpleNamespace(keys_for_field=lambda _name: ())

    term_ids = mw._graphql_resource_ids(dummy_spec, "terminateRuns", {"runIds": ["run-1", "run-2"]})
    assert term_ids == ["runId=run-1", "runId=run-2"]

    wipe_ids = mw._graphql_resource_ids(
        dummy_spec, "wipeAssets", {"assetKey": [{"path": ["marts", "orders"]}]}
    )
    assert wipe_ids == ['assetKey={"path":["marts","orders"]}']

    node_ids = mw._graphql_resource_ids(
        dummy_spec, "assetNodes", {"assetKeys": [{"path": ["raw", "events"]}]}
    )
    assert node_ids == ['assetKey={"path":["raw","events"]}']
