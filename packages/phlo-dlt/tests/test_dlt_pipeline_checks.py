"""DLT's own pipeline checks, run through phlo's shared pipeline validation."""

from __future__ import annotations

from typing import TYPE_CHECKING

from phlo.pipeline_validation import check_pipeline_file

from phlo_dlt.plugin import DltPipelineAuthoringProvider

if TYPE_CHECKING:
    from pathlib import Path


def _write(root: Path, body: str) -> Path:
    path = root / "domains" / "shop" / "ingest" / "orders.py"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "import pandera.pandas as pa\nimport phlo\n\n\n"
        "class Orders(pa.DataFrameModel):\n    id: str\n\n\n" + body + "\n",
        encoding="utf-8",
    )
    return path


def test_authored_rest_api_pipeline_passes_shared_validation(tmp_path) -> None:
    result = DltPipelineAuthoringProvider().create_pipeline(
        project_root=tmp_path,
        request={
            "values": {
                "domain": "weather",
                "table_name": "observations",
                "unique_key": "id",
                "api_base_url": "https://api.example.com",
            }
        },
    )
    pipeline = result["metadata"]["validate"]["pipelines"][0]

    check = check_pipeline_file(tmp_path / pipeline)

    assert check.valid, check.findings
    assert check.providers == ("dlt",)
    assert check.asset_keys == ("dlt_observations",)


def test_function_without_partition_date_is_an_error(tmp_path) -> None:
    path = _write(
        tmp_path,
        "@phlo.ingest.dlt(table_name='orders', unique_key='id', group='shop', "
        "validation_schema=Orders)\n"
        "def orders():\n    return []",
    )

    check = check_pipeline_file(path)

    assert not check.valid
    assert "must accept a partition_date argument" in check.errors[0].message
    assert check.errors[0].asset_key == "dlt_orders"
    assert [finding.message for finding in check.warnings] == [
        "No freshness_hours: the table has no freshness check."
    ]


def test_interval_sources_must_accept_data_interval(tmp_path) -> None:
    decorator = (
        "@phlo.ingest.dlt(table_name='orders', unique_key='id', group='shop', "
        "validation_schema=Orders, merge_strategy='merge', interval_column='updated_at', "
        "freshness_hours=(1, 24))\n"
    )
    good = _write(tmp_path, decorator + "def orders(data_interval):\n    return []")
    assert check_pipeline_file(good).valid

    bad = _write(tmp_path, decorator + "def orders(partition_date: str):\n    return []")
    messages = [finding.message for finding in check_pipeline_file(bad).errors]
    assert messages == [
        "orders must accept a data_interval argument: DLT calls it with the time "
        "window being loaded."
    ]


def test_snake_case_names_and_cron_are_checked(tmp_path) -> None:
    path = _write(
        tmp_path,
        "@phlo.ingest.dlt(table_name='Orders', unique_key='id', group='shop', "
        "validation_schema=Orders, cron='0 0 32 * *', freshness_hours=(1, 24))\n"
        "def orders(partition_date: str):\n    return []",
    )

    messages = [finding.message for finding in check_pipeline_file(path).errors]

    assert any("day of month field" in message for message in messages)
    assert "table_name 'Orders' must be snake_case" in messages


def test_a_load_without_partitions_needs_no_partition_date(tmp_path) -> None:
    decorator = (
        "@phlo.ingest.dlt(table_name='orders', unique_key='id', group='shop', "
        "validation_schema=Orders, partitioned=False, freshness_hours=(1, 24))\n"
    )
    without = _write(tmp_path, decorator + "def orders():\n    return []")
    assert check_pipeline_file(without).valid

    asks_more = _write(tmp_path, decorator + "def orders(day):\n    return []")
    assert not check_pipeline_file(asks_more).valid
