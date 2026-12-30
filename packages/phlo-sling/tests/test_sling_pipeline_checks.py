"""Sling's own pipeline checks, run through phlo's shared pipeline validation."""

from __future__ import annotations

from typing import TYPE_CHECKING

from phlo.pipeline_validation import check_pipeline_file

if TYPE_CHECKING:
    from pathlib import Path


def _write(root: Path, body: str) -> Path:
    path = root / "domains" / "crm" / "ingest" / "customers_sling.py"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("from phlo_sling import phlo_sling_replication\n\n" + body + "\n")
    return path


def test_function_must_accept_the_run_context(tmp_path) -> None:
    path = _write(
        tmp_path,
        "@phlo_sling_replication(stream_name='public.customers', table_name='customers', "
        "source_conn='CRM', group='crm', mode='full-refresh')\n"
        "def customers_sling():\n    return None",
    )

    check = check_pipeline_file(path)

    assert check.providers == ("sling",)
    assert [finding.text() for finding in check.errors] == [
        "sling_customers: customers_sling must accept one argument: Sling calls it with "
        "the run context so it can return overrides (or None)."
    ]


def test_decorator_errors_are_reported(tmp_path) -> None:
    path = _write(
        tmp_path,
        "@phlo_sling_replication(stream_name='public.customers', table_name='customers', "
        "source_conn='CRM', group='crm', mode='incremental')\n"
        "def customers_sling(context):\n    return None",
    )

    errors = check_pipeline_file(path).errors

    assert len(errors) == 1
    assert "Incremental mode requires an update_key" in errors[0].message


def test_valid_replication_has_no_findings(tmp_path) -> None:
    path = _write(
        tmp_path,
        "@phlo_sling_replication(stream_name='public.customers', table_name='customers', "
        "source_conn='CRM', group='crm', mode='incremental', primary_key='id', "
        "update_key='updated_at', cron='0 2 * * *')\n"
        "def customers_sling(context):\n    return None",
    )

    check = check_pipeline_file(path)

    assert check.valid and not check.findings
    assert check.asset_keys == ("sling_customers",)
