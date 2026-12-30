"""Query guardrails render only when phlo.yaml asks, and reject bad values clearly."""

from __future__ import annotations

import json
from importlib.resources import files
from typing import TYPE_CHECKING

import pytest
import yaml
from phlo.plugins.compose.service_files import prepare_service_files
from phlo.plugins.discovery.services import ServiceDiscovery

from phlo_trino.guardrails import (
    generate_service_files,
    parse_guardrails,
    render_resource_groups,
)

if TYPE_CHECKING:
    from pathlib import Path

BUNDLED = files("phlo_trino").joinpath("config.properties").read_text(encoding="utf-8")


def _block(**guardrails: object) -> dict:
    return {"trino": {"guardrails": guardrails}}


def test_absent_block_renders_nothing_but_stale_removals() -> None:
    assert parse_guardrails({}) is None
    assert parse_guardrails({"trino": {}}) is None
    generated = generate_service_files({})
    assert set(generated.values()) == {None}
    assert "trino/config.properties" not in generated


def test_limits_are_appended_to_the_bundled_properties() -> None:
    generated = generate_service_files(
        _block(query_max_run_time="30m", query_max_memory="4GB", query_max_memory_per_node="512MB")
    )
    rendered = generated["trino/config.properties"]
    assert rendered is not None
    assert "query.max-run-time=30m\n" in rendered
    assert "query.max-memory=4GB\n" in rendered
    assert "query.max-memory-per-node=512MB\n" in rendered
    assert "query.max-memory-per-node=256MB" not in rendered
    assert rendered.startswith(BUNDLED.split("query.max-memory-per-node")[0])
    # No resource groups configured: no group files, and stale ones are removed.
    assert generated["trino/resource-groups.properties"] is None
    assert generated["trino/resource-groups.json"] is None


def test_resource_groups_route_pipelines_and_everyone_else() -> None:
    generated = generate_service_files(
        _block(
            resource_groups={
                "pipelines": {"soft_memory_limit": "70%", "hard_concurrency_limit": 4},
                "interactive": {
                    "soft_memory_limit": "30%",
                    "hard_concurrency_limit": 2,
                    "max_queued": 20,
                },
            }
        )
    )
    assert (
        "resource-groups.configuration-manager=file"
        in generated["trino/resource-groups.properties"]
    )
    document = json.loads(generated["trino/resource-groups.json"])
    root = document["rootGroups"][0]
    assert [group["name"] for group in root["subGroups"]] == ["pipelines", "interactive"]
    assert root["subGroups"][0] == {
        "name": "pipelines",
        "softMemoryLimit": "70%",
        "hardConcurrencyLimit": 4,
        "maxQueued": 100,
    }
    assert root["subGroups"][1]["maxQueued"] == 20
    assert document["selectors"] == [
        {"user": "phlo\\-dagster|dagster", "group": "global.pipelines"},
        {"group": "global.interactive"},
    ]


def test_a_single_group_sends_the_other_traffic_to_a_default_group() -> None:
    parsed = parse_guardrails(
        _block(
            resource_groups={"interactive": {"hard_concurrency_limit": 2}}, pipeline_users=["etl"]
        )
    )
    assert parsed is not None
    document = json.loads(render_resource_groups(parsed)["trino/resource-groups.json"])
    assert [group["name"] for group in document["rootGroups"][0]["subGroups"]] == [
        "interactive",
        "default",
    ]
    assert document["selectors"] == [
        {"user": "etl", "group": "global.default"},
        {"group": "global.interactive"},
    ]


@pytest.mark.parametrize(
    ("guardrails", "message"),
    [
        ({"query_max_run_time": "30 minutes"}, "trino.guardrails.query_max_run_time"),
        ({"query_max_run_time": "0s"}, "positive number"),
        ({"query_max_run_time": 30}, "trino.guardrails.query_max_run_time"),
        ({"query_max_memory": "4gb"}, "case matters"),
        ({"query_max_memory": "-1GB"}, "trino.guardrails.query_max_memory"),
        (
            {"query_max_memory": "1GB", "query_max_memory_per_node": "2GB"},
            "query_max_memory_per_node cannot be larger",
        ),
        ({"query_max_runtime": "1m"}, "trino.guardrails.query_max_runtime"),
        ({"resource_groups": {}}, "configure 'pipelines'"),
        (
            {"resource_groups": {"batch": {"hard_concurrency_limit": 1}}},
            "unknown resource group 'batch'",
        ),
        (
            {"resource_groups": {"interactive": {"hard_concurrency_limit": 0}}},
            "trino.guardrails.resource_groups.interactive.hard_concurrency_limit",
        ),
        (
            {
                "resource_groups": {
                    "interactive": {"hard_concurrency_limit": 1, "soft_memory_limit": "150%"}
                }
            },
            "at most 100%",
        ),
        (
            {"resource_groups": {"interactive": {"hard_concurrency_limit": 1, "max_queued": -1}}},
            "max_queued",
        ),
        ({"pipeline_users": ["a b"]}, "not a plain Trino user name"),
        ({}, "at least one limit"),
    ],
)
def test_invalid_values_name_the_key(guardrails: dict, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        generate_service_files(_block(**guardrails))


def test_non_mapping_blocks_are_rejected() -> None:
    with pytest.raises(ValueError, match="trino: must be a mapping"):
        parse_guardrails({"trino": "on"})
    with pytest.raises(ValueError, match="trino.guardrails"):
        parse_guardrails({"trino": {"guardrails": "30m"}})


def _trino_plan(project: Path, config: dict | None):
    if config is not None:
        (project / "phlo.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")
    discovery = ServiceDiscovery()
    service = discovery.discover()["trino"]
    return prepare_service_files([service], project / ".phlo")


def test_default_project_plan_is_the_bundled_files(tmp_path: Path) -> None:
    plan = _trino_plan(tmp_path, None)
    assert set(plan.files) == {
        "trino/entrypoint.sh",
        "trino/phlo-sql.sh",
        "trino/QueryIdentities.java",
        "trino/jvm.config",
        "trino/config.properties",
        "trino/node.properties",
        "trino/catalog/iceberg.properties",
        "trino/catalog/iceberg_dev.properties",
        "trino/catalog/delta.properties",
    }
    assert all(content is None for _, content in plan.files.values())
    assert not plan.overridden


def test_guardrails_plan_writes_and_later_removes_group_files(tmp_path: Path) -> None:
    plan = _trino_plan(
        tmp_path,
        {
            **_block(
                query_max_run_time="5s",
                resource_groups={"interactive": {"hard_concurrency_limit": 2}},
            ),
        },
    )
    plan.write()
    state = tmp_path / ".phlo" / "trino"
    assert "query.max-run-time=5s" in (state / "config.properties").read_text()
    assert (state / "resource-groups.json").is_file()
    assert (state / "config.properties").stat().st_mode & 0o777 == 0o644

    # Dropping the block restores the bundled file and removes the group files.
    _trino_plan(tmp_path, {"name": "p"}).write()
    assert (state / "config.properties").read_text() == BUNDLED
    assert not (state / "resource-groups.properties").exists()
    assert not (state / "resource-groups.json").exists()


def test_invalid_block_fails_the_plan(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="query_max_run_time"):
        _trino_plan(tmp_path, _block(query_max_run_time="soon"))


PREVIEW_BUNDLED = (
    files("phlo_trino").joinpath("preview/config.properties.template").read_text(encoding="utf-8")
)


def test_preview_defaults_are_untouched() -> None:
    from phlo_trino.guardrails import generate_preview_files

    assert generate_preview_files({}) == {}
    assert generate_preview_files(_block(query_max_run_time="30m")) == {}


def test_preview_overrides_replace_the_run_time_and_add_memory() -> None:
    from phlo_trino.guardrails import generate_preview_files

    (rendered,) = generate_preview_files(
        _block(preview={"query_max_run_time": "60s", "query_max_memory": "512MB"})
    ).values()
    assert "query.max-run-time=60s\n" in rendered
    assert "query.max-run-time=20s" not in rendered
    assert rendered.endswith("query.max-memory=512MB\n")
    assert rendered.replace("60s", "20s").startswith(PREVIEW_BUNDLED.rstrip("\n"))


def test_preview_values_are_validated() -> None:
    from phlo_trino.guardrails import generate_preview_files

    with pytest.raises(ValueError, match="trino.guardrails.preview.query_max_run_time"):
        generate_preview_files(_block(preview={"query_max_run_time": "fast"}))
    with pytest.raises(ValueError, match="trino.guardrails.preview.query_max_runtime"):
        generate_preview_files(_block(preview={"query_max_runtime": "1m"}))


def test_preview_plan_writes_the_override_only_when_set(tmp_path: Path) -> None:
    (tmp_path / "phlo.yaml").write_text(
        yaml.safe_dump(_block(preview={"query_max_run_time": "45s"})), encoding="utf-8"
    )
    service = ServiceDiscovery().discover()["trino-preview"]
    plan = prepare_service_files([service], tmp_path / ".phlo")
    content = plan.files["trino-preview/config.properties.template"][1]
    assert content is not None and b"query.max-run-time=45s" in content

    (tmp_path / "phlo.yaml").write_text("name: p\n", encoding="utf-8")
    plan = prepare_service_files([service], tmp_path / ".phlo")
    assert all(content is None for _, content in plan.files.values())
