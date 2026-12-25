"""Unit tests for the dbt spec translator and DbtTransformer runtime behavior."""

import json
import logging
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace

import pytest
from phlo.hooks.events import TelemetryEvent, TransformEvent
from phlo.logging import get_logger

from phlo_dbt.assets import _dbt_transform_metadata
from phlo_dbt.transformer import DbtTransformer, _manifest_current, ensure_compiled
from phlo_dbt.translator import DbtSpecTranslator, get_compiled_sql_from_resource_props


def test_custom_dbt_translator_asset_key_model() -> None:
    """Verifies model resources map directly to their model-name asset key."""
    translator = DbtSpecTranslator()
    asset_key = translator.get_asset_key(
        {"name": "stg_nightscout_entries", "resource_type": "model"}
    )
    assert asset_key == "stg_nightscout_entries"


def test_custom_dbt_translator_does_not_guess_who_writes_a_source() -> None:
    """Which asset writes a source comes from what assets declare, not from its name."""
    asset_key = DbtSpecTranslator().get_asset_key(
        {"resource_type": "source", "source_name": "raw_lims", "name": "qc_safe_results"}
    )
    assert asset_key == "raw_lims.qc_safe_results"


def test_custom_dbt_translator_asset_key_source_meta_override() -> None:
    """Verifies projects can explicitly map dbt sources to non-default asset keys."""
    translator = DbtSpecTranslator()
    asset_key = translator.get_asset_key(
        {
            "resource_type": "source",
            "source_name": "warehouse",
            "name": "orders",
            "meta": {"phlo_asset_key": "external_orders"},
        }
    )
    assert asset_key == "external_orders"


def test_ensure_compiled_uses_parse_for_discovery(monkeypatch, tmp_path: Path) -> None:
    """dbt asset discovery should not require a live query engine connection."""
    project_dir = tmp_path / "dbt"
    profiles_dir = project_dir / "profiles"
    target_dir = project_dir / "target"
    profiles_dir.mkdir(parents=True)
    target_dir.mkdir()
    (project_dir / "dbt_project.yml").write_text("name: demo\n")

    captured: list[list[str]] = []
    monkeypatch.setattr("phlo_dbt.transformer.resolve_dbt_executable", lambda: "dbt")

    def fake_run(cmd: list[str], **_kwargs):
        captured.append(cmd)
        (target_dir / "manifest.json").write_text('{"nodes": {}, "sources": {}}')
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr("phlo_dbt.transformer.subprocess.run", fake_run)
    monkeypatch.setattr(
        "phlo_dbt.transformer.ensure_dbt_profile", lambda _profiles_dir, **_kwargs: None
    )

    assert ensure_compiled(project_dir, profiles_dir) is True
    assert captured[0][:2] == ["dbt", "parse"]
    assert "--project-dir" in captured[0]
    assert str(project_dir) in captured[0]
    assert "--profiles-dir" in captured[0]


def test_a_removed_model_is_not_in_the_manifest_any_more(monkeypatch, tmp_path: Path) -> None:
    """A file that is gone leaves nothing newer than the manifest but its folder."""
    model = tmp_path / "models/queries/orders.sql"
    model.parent.mkdir(parents=True)
    model.write_text("select 1")
    (tmp_path / "dbt_project.yml").write_text("name: demo\n")
    long_ago = time.time() - 60
    for path in (model, model.parent, model.parent.parent, tmp_path / "dbt_project.yml"):
        os.utime(path, (long_ago, long_ago))
    manifest = tmp_path / "target/manifest.json"
    manifest.parent.mkdir()
    manifest.write_text("{}")
    os.utime(manifest, (long_ago + 30, long_ago + 30))
    assert _manifest_current(tmp_path, manifest, None)

    model.unlink()

    assert not _manifest_current(tmp_path, manifest, None)


def test_a_new_model_in_a_custom_model_folder_makes_the_manifest_old(tmp_path: Path) -> None:
    (tmp_path / "dbt_project.yml").write_text("name: demo\nmodel-paths: [models, extra]\n")
    (tmp_path / "extra").mkdir()
    long_ago = time.time() - 60
    for path in (tmp_path / "extra", tmp_path / "dbt_project.yml"):
        os.utime(path, (long_ago, long_ago))
    manifest = tmp_path / "target/manifest.json"
    manifest.parent.mkdir()
    manifest.write_text("{}")
    os.utime(manifest, (long_ago + 30, long_ago + 30))
    assert _manifest_current(tmp_path, manifest, None)

    (tmp_path / "extra" / "late.sql").write_text("select 1")

    assert not _manifest_current(tmp_path, manifest, None)


@pytest.mark.parametrize("crashed", [False, True])
def test_ensure_compiled_passes_on_what_dbt_said(monkeypatch, tmp_path: Path, crashed) -> None:
    (tmp_path / "dbt_project.yml").write_text("name: demo\n")
    monkeypatch.setattr("phlo_dbt.transformer.ensure_dbt_profile", lambda *_a, **_k: None)
    output = (
        "\x1b[0m10:00:00  Running with dbt=1.12.8\n"
        "\x1b[0m10:00:01  Encountered an error:\n"
        "Compilation Error\n  Model 'orders' depends on a node named 'gone'\n"
    )
    # A crash says why on stderr, after the usual lines on stdout.
    said, more = output.split("\x1b[0m10:00:01") if crashed else (output, "")
    monkeypatch.setattr(
        "phlo_dbt.transformer.subprocess.run",
        lambda cmd, **_kwargs: subprocess.CompletedProcess(cmd, 2, stdout=said, stderr=more),
    )
    problems: list[str] = []

    assert not ensure_compiled(tmp_path, tmp_path, problems=problems)
    assert problems == ["Compilation Error\n  Model 'orders' depends on a node named 'gone'"]


def test_concurrent_discovery_parses_the_project_once(monkeypatch, tmp_path: Path) -> None:
    """Services sharing one project wait for a running parse and reuse its manifest."""
    project_dir = tmp_path / "dbt"
    target_dir = project_dir / "target"
    (project_dir / "models").mkdir(parents=True)
    (project_dir / "dbt_project.yml").write_text("name: demo\n")
    monkeypatch.setattr("phlo_dbt.transformer.resolve_dbt_executable", lambda: "dbt")
    monkeypatch.setattr(
        "phlo_dbt.transformer.ensure_dbt_profile", lambda _profiles_dir, **_kwargs: None
    )
    parses: list[list[str]] = []
    start = Barrier(4)

    def slow_parse(cmd: list[str], **_kwargs):
        parses.append(cmd)
        # A real parse rewrites target/ for a while; overlap every caller with it.
        manifest = target_dir / "manifest.json"
        manifest.write_text("{")
        time.sleep(0.3)
        manifest.write_text('{"nodes": {}, "sources": {}}')
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr("phlo_dbt.transformer.subprocess.run", slow_parse)

    def discover() -> bool:
        start.wait()
        return ensure_compiled(project_dir, project_dir)

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: discover(), range(4)))

    assert results == [True, True, True, True]
    assert len(parses) == 1


@pytest.mark.parametrize(
    ("props", "expected"),
    [
        ({"name": "anything", "fqn": ["project", "bronze", "stg_entries"]}, "bronze"),
        ({"name": "anything", "fqn": ["project", "staging", "stg_entries"]}, "silver"),
        ({"name": "anything", "path": "models/silver/stg_entries.sql"}, "silver"),
        ({"name": "anything", "path": "models/marts/mrt_patient_summary.sql"}, "marts"),
    ],
)
def test_custom_dbt_translator_group_name_prefers_folder(props: dict, expected: str) -> None:
    """Verifies folder-derived grouping takes precedence when path/fqn is available."""
    translator = DbtSpecTranslator()
    assert translator.get_group_name(props) == expected


@pytest.mark.parametrize(
    ("model_name", "expected"),
    [
        ("stg_nightscout_entries", "silver"),
        ("dim_patients", "gold"),
        ("fct_glucose_readings", "gold"),
        ("mrt_patient_summary", "marts"),
        ("unknown_model", "transform"),
    ],
)
def test_custom_dbt_translator_group_name_fallbacks(model_name: str, expected: str) -> None:
    """Verifies naming-convention fallback mapping for group assignment."""
    translator = DbtSpecTranslator()
    assert translator.get_group_name({"name": model_name}) == expected


def test_custom_dbt_translator_description_does_not_embed_compiled_sql_by_default() -> None:
    """Verifies compiled SQL is excluded from description text by default."""
    translator = DbtSpecTranslator()
    description = translator.get_description(
        {"name": "model_x", "description": "Doc", "compiled_code": "select 1 as x"}
    )
    assert "select 1 as x" not in description


@pytest.mark.parametrize("enabled", [False, True])
def test_description_validates_sql_limit_only_when_enabled(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, enabled: bool
) -> None:
    """Keep invalid-limit warnings local to requested SQL descriptions."""
    monkeypatch.setenv("PHLO_DBT_INCLUDE_COMPILED_SQL_IN_DESCRIPTION", str(enabled))
    monkeypatch.setenv("PHLO_DBT_COMPILED_SQL_MAX_BYTES", "not-an-integer")
    description = DbtSpecTranslator().get_description(
        {"name": "model_x", "compiled_code": "select 1 as x"}
    )
    assert ("select 1 as x" in description) is enabled
    warnings = [
        record for record in caplog.records if "dbt_translator_env_int_invalid" in record.message
    ]
    assert len(warnings) == int(enabled)


def test_translator_declares_physical_relation_from_schema_and_alias() -> None:
    translator = DbtSpecTranslator()
    props = {
        "name": "logical_model",
        "alias": "published_devices",
        "schema": "fleet",
        "database": "iceberg",
        "config": {"materialized": "table"},
    }
    assert translator.get_metadata(props)["phlo/relation"] == "fleet.published_devices"
    assert "phlo/relation" not in translator.get_metadata(
        {**props, "config": {"materialized": "ephemeral"}}
    )
    assert "phlo/relation" not in translator.get_metadata({"name": "unresolved"})


def test_translator_preserves_declared_operational_metadata_without_overriding_relation() -> None:
    translator = DbtSpecTranslator()
    metadata = translator.get_metadata(
        {
            "name": "fleet_summary",
            "schema": "analytics",
            "config": {"materialized": "table"},
            "meta": {
                "phlo/layer": "gold",
                "owner": "facilities",
                "consumers": [{"name": "operations", "usage": "site coverage"}],
                "sla": {"freshness_hours": 24, "quality_threshold": 0.99},
                "phlo/reports": ["site_daily_report"],
                "phlo/relation": "raw.wrong_table",
            },
        }
    )
    assert metadata["phlo/layer"] == "gold"
    assert metadata["owner"] == "facilities"
    assert metadata["consumers"] == [{"name": "operations", "usage": "site coverage"}]
    assert metadata["sla"] == {"freshness_hours": 24, "quality_threshold": 0.99}
    assert metadata["phlo/reports"] == ["site_daily_report"]
    assert metadata["phlo/relation"] == "analytics.fleet_summary"


def test_dbt_transform_metadata_describes_the_provider() -> None:
    metadata = _dbt_transform_metadata(
        "model.customer360.customer_dimension",
        {
            "name": "customer_dimension",
            "relation_name": "iceberg.customer360.customer_dimension",
            "config": {"materialized": "table", "tags": ["gold"]},
            "tags": ["gold", "customer"],
            "checksum": {"name": "sha256", "checksum": "abcdef1234567890"},
            "original_file_path": "models/customer_dimension.sql",
            "depends_on": {"nodes": ["source.customer360.raw_customers"]},
        },
        checks=[SimpleNamespace(name="not_null_canonical_email")],
        sources={"source.customer360.raw_customers": {"relation_name": "raw.c360_customers"}},
        project_path=Path("/tmp/customer360-dbt"),
    )

    assert metadata["transform_engine"] == "dbt"
    assert metadata["transform_model"] == "customer360.customer_dimension"
    assert metadata["transform_target"] == "iceberg.customer360.customer_dimension"
    assert metadata["transform_materialization"] == "table"
    assert metadata["transform_version"] == "abcdef1"
    assert metadata["transform_path"] == "models/customer_dimension.sql"
    assert metadata["transform_tags"] == ["gold", "customer"]
    assert metadata["transform_test_names"] == ["not_null_canonical_email"]
    assert metadata["transform_sources"] == ["raw.c360_customers"]
    assert metadata["transform_workspace"] == "/tmp/customer360-dbt"


def test_custom_dbt_translator_metadata_compiled_sql_is_capped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies metadata compiled SQL payload is truncated at configured limit."""
    monkeypatch.setenv("PHLO_DBT_COMPILED_SQL_MAX_BYTES", "64")
    translator = DbtSpecTranslator()

    compiled_code = "select '" + ("x" * 10_000) + "' as big"
    metadata = translator.get_metadata({"name": "model_x", "compiled_code": compiled_code})

    assert "phlo/compiled_sql" in metadata
    assert metadata["phlo/compiled_sql_truncated"] is True
    assert "TRUNCATED compiled SQL" in metadata["phlo/compiled_sql"]


@pytest.mark.parametrize(
    ("text", "limit", "prefix", "original_bytes", "truncated"),
    [
        ("α🙂\r\n尾", 5, "α", 10, True),
        ("α🙂\r\n尾", 10, "α🙂\n尾", 10, False),
        ("α🙂\r\n尾", 0, "", 10, True),
        ("α🙂\r\n尾", -1, "α🙂\n", 10, True),
        ("a" * 16383 + "🙂\r\n" + "z" * 15, 16385, "a" * 16383, 16403, True),
    ],
)
def test_compiled_sql_file_preserves_utf8_prefix_and_normalized_size(
    tmp_path: Path,
    text: str,
    limit: int,
    prefix: str,
    original_bytes: int,
    truncated: bool,
) -> None:
    (tmp_path / "compiled.sql").write_bytes(text.encode("utf-8"))
    sql, was_truncated, size, source = get_compiled_sql_from_resource_props(
        {"compiled_path": "compiled.sql", "raw_sql": "SELECT 'fallback'"},
        max_bytes=limit,
        project_dir=tmp_path,
    )
    marker = (
        f"\n\n-- [phlo] TRUNCATED compiled SQL: {original_bytes} bytes (limit {limit} bytes)"
        if truncated
        else ""
    )
    assert (sql, was_truncated, size, source) == (
        prefix + marker,
        truncated,
        original_bytes,
        "compiled_file",
    )


def test_run_transform_skip_build_returns_success(tmp_path: Path) -> None:
    """Verifies skip-build mode returns success without invoking dbt commands."""
    transformer = DbtTransformer(
        context=None,
        logger=get_logger("test_dbt_transformer_skip_build"),
        project_dir=tmp_path,
        profiles_dir=tmp_path,
    )
    run_calls: list[list[str]] = []

    def fake_run_command(args: list[str], env: dict[str, str] | None = None):
        """Capture dbt command calls and return a synthetic success result."""
        run_calls.append(args)
        return subprocess.CompletedProcess(
            args=["dbt"] + args,
            returncode=0,
            stdout="PASS=1 WARN=0 ERROR=0 SKIP=0 TOTAL=1",
            stderr="",
        )

    transformer._run_command = fake_run_command  # type: ignore[method-assign]

    result = transformer.run_transform(parameters={"skip_build": True, "generate_docs": False})

    assert result.status == "success"
    assert result.models_built == 0
    assert result.models_failed == 0
    assert result.tests_passed == 0
    assert result.tests_failed == 0
    assert result.metadata["dbt_output"] == ""
    assert run_calls == []


@pytest.mark.parametrize("full_refresh", [True, "true"])
def test_run_transform_selection_and_docs_artifacts(monkeypatch, tmp_path, full_refresh):
    """Selection flags and docs share isolated artifacts; docs exit failure is ignored."""
    transformer = DbtTransformer(
        context=SimpleNamespace(
            run_id="run/1", asset_key=SimpleNamespace(to_user_string=lambda: "mart/orders")
        ),
        logger=get_logger("test_dbt_arguments"),
        project_dir=tmp_path,
        profiles_dir=tmp_path,
    )
    calls = []

    def run_command(args):
        calls.append(args)
        return subprocess.CompletedProcess(args, int(args[0] == "docs"), "", "docs failed")

    monkeypatch.setattr(transformer, "_run_command", run_command)
    result = transformer.run_transform(
        partition_key="2026-03-08",
        parameters={
            "select": ["orders", "customers"],
            "exclude": ["legacy"],
            "indirect_selection": "empty",
            "full_refresh": full_refresh,
            "generate_docs": True,
        },
    )
    artifact_path = tmp_path / "target" / "runs" / "run_1" / "mart_orders"
    expected = [
        "build",
        "--profiles-dir",
        str(tmp_path),
        "--target",
        "dev",
        "--vars",
        '{"partition_date_str": "2026-03-08", "phlo_lakehouse_catalog": "iceberg"}',
        "--select",
        "orders",
        "customers",
        "--exclude",
        "legacy",
        "--indirect-selection",
        "empty",
    ]
    if full_refresh is True:
        expected.append("--full-refresh")
    artifact_args = ["--target-path", str(artifact_path), "--log-path", str(artifact_path / "logs")]
    assert calls == [
        expected + artifact_args,
        ["docs", "generate", "--profiles-dir", str(tmp_path), "--target", "dev"] + artifact_args,
    ]
    assert result.status == "success"


def test_run_transform_writes_canonical_profile(tmp_path: Path) -> None:
    """A run on another ref gets a profile of its own, and dbt is told to read it."""
    transformer = DbtTransformer(
        context=SimpleNamespace(
            run_id="run-1",
            partition_key=None,
            tags={"environment": "ci", "phlo/ref": "feature_orders"},
            resources={},
        ),
        logger=get_logger("test_dbt_transformer_profile_write"),
        project_dir=tmp_path,
        profiles_dir=tmp_path / "profiles",
        target="ci",
    )

    used: list[str] = []

    def fake_run_command(args: list[str], env: dict[str, str] | None = None):
        used.append(args[args.index("--profiles-dir") + 1])
        return subprocess.CompletedProcess(
            args=["dbt"] + args,
            returncode=0,
            stdout="PASS=1 WARN=0 ERROR=0 SKIP=0 TOTAL=1",
            stderr="",
        )

    transformer._run_command = fake_run_command  # type: ignore[method-assign]

    result = transformer.run_transform(parameters={"generate_docs": False})

    assert result.status == "success"
    profile_payload = (Path(used[0]) / "profiles.yml").read_text(encoding="utf-8")
    assert "target: ci" in profile_payload
    assert "catalog: iceberg_feature_orders" in profile_payload
    # The profile a live build reads is not touched.
    assert not (tmp_path / "profiles" / "profiles.yml").exists()


def test_run_transform_counts_models_and_tests_from_run_results(tmp_path: Path) -> None:
    """Verifies model/test counts are derived from dbt run_results artifacts."""
    transformer = DbtTransformer(
        context=None,
        logger=get_logger("test_dbt_transformer_run_results_counts"),
        project_dir=tmp_path,
        profiles_dir=tmp_path,
    )
    (tmp_path / "target").mkdir(parents=True, exist_ok=True)
    (tmp_path / "target" / "run_results.json").write_text(
        """
{
  "results": [
    {"resource_type": "model", "status": "success"},
    {"resource_type": "model", "status": "error"},
    {"resource_type": "test", "status": "pass"},
    {"resource_type": "test", "status": "fail"},
    {"unique_id": "test.pkg.fallback_type", "status": "pass"},
    {"resource_type": "test", "status": "skipped"}
  ]
}
""".strip()
    )

    def fake_run_command(args: list[str], env: dict[str, str] | None = None):
        """Return a synthetic successful dbt run command result."""
        return subprocess.CompletedProcess(
            args=["dbt"] + args,
            returncode=0,
            stdout="PASS=3 WARN=0 ERROR=2 SKIP=1 TOTAL=6",
            stderr="",
        )

    transformer._run_command = fake_run_command  # type: ignore[method-assign]

    result = transformer.run_transform(parameters={"generate_docs": False})

    assert result.status == "success"
    assert result.models_built == 1
    assert result.models_failed == 1
    assert result.tests_passed == 2
    assert result.tests_failed == 1


def test_run_transform_isolates_dagster_asset_artifacts(tmp_path: Path) -> None:
    """Concurrent assets must not overwrite each other's dbt result files."""
    transformer = DbtTransformer(
        context=SimpleNamespace(run_id="run/1", asset_key="raw/orders"),
        logger=get_logger("test_dbt_transformer_isolated_artifacts"),
        project_dir=tmp_path,
        profiles_dir=tmp_path,
    )
    run_calls: list[list[str]] = []

    def fake_run_command(args: list[str], env: dict[str, str] | None = None):
        run_calls.append(args)
        target_path = Path(args[args.index("--target-path") + 1])
        target_path.mkdir(parents=True)
        (target_path / "run_results.json").write_text(
            json.dumps(
                {
                    "results": [
                        {"resource_type": "model", "status": "success"},
                        {"resource_type": "test", "status": "pass"},
                    ]
                }
            ),
            encoding="utf-8",
        )
        return subprocess.CompletedProcess(
            args=["dbt"] + args,
            returncode=0,
            stdout="PASS=2 WARN=0 ERROR=0 SKIP=0 TOTAL=2",
            stderr="",
        )

    transformer._run_command = fake_run_command  # type: ignore[method-assign]

    result = transformer.run_transform(parameters={"generate_docs": False})

    expected = tmp_path / "target" / "runs" / "run_1" / "raw_orders"
    assert result.models_built == 1
    assert result.tests_passed == 1
    assert run_calls[0][-4:] == [
        "--target-path",
        str(expected),
        "--log-path",
        str(expected / "logs"),
    ]


def test_run_transform_preserves_build_results_before_docs_overwrites_them(tmp_path: Path) -> None:
    """The build artifact remains available after dbt docs generate overwrites its file."""
    transformer = DbtTransformer(
        context=None,
        logger=get_logger("test_dbt_transformer_build_results_before_docs"),
        project_dir=tmp_path,
        profiles_dir=tmp_path,
    )
    target_dir = tmp_path / "target"
    target_dir.mkdir()
    build_results = {
        "args": {"which": "build"},
        "results": [
            {"unique_id": "model.phlo.product_dimension", "status": "success"},
            {"unique_id": "test.phlo.not_null_product_dimension_sku", "status": "pass"},
        ],
    }
    docs_results = {
        "args": {"which": "generate"},
        "results": [{"unique_id": "test.phlo.inventory_balances", "status": "pass"}],
    }
    run_calls: list[list[str]] = []

    def fake_run_command(args: list[str], env: dict[str, str] | None = None):
        run_calls.append(args)
        if args[:1] == ["build"]:
            (target_dir / "run_results.json").write_text(
                json.dumps(build_results), encoding="utf-8"
            )
        else:
            assert args[:2] == ["docs", "generate"]
            (target_dir / "run_results.json").write_text(json.dumps(docs_results), encoding="utf-8")
        return subprocess.CompletedProcess(
            args=["dbt"] + args,
            returncode=0,
            stdout="PASS=2 WARN=0 ERROR=0 SKIP=0 TOTAL=2",
            stderr="",
        )

    transformer._run_command = fake_run_command  # type: ignore[method-assign]

    result = transformer.run_transform(
        parameters={"indirect_selection": "cautious", "generate_docs": True}
    )

    assert result.tests_passed == 1
    assert transformer.build_run_results == build_results
    assert json.loads((target_dir / "run_results.json").read_text(encoding="utf-8")) == docs_results
    assert run_calls[0][-2:] == ["--indirect-selection", "cautious"]


def test_run_transform_keeps_failed_build_results(tmp_path: Path) -> None:
    """A failing dbt build still exposes its test evidence to the asset runner."""
    transformer = DbtTransformer(
        context=None,
        logger=get_logger("test_dbt_transformer_failed_build_results"),
        project_dir=tmp_path,
        profiles_dir=tmp_path,
    )
    target_dir = tmp_path / "target"
    target_dir.mkdir()
    failed_results = {
        "results": [
            {
                "unique_id": "test.phlo.not_null_product_dimension_sku",
                "status": "fail",
                "failures": 1,
            }
        ]
    }

    def fake_run_command(args: list[str], env: dict[str, str] | None = None):
        assert args[:1] == ["build"]
        (target_dir / "run_results.json").write_text(json.dumps(failed_results), encoding="utf-8")
        return subprocess.CompletedProcess(
            args=["dbt"] + args,
            returncode=1,
            stdout="PASS=0 WARN=0 ERROR=1 SKIP=0 TOTAL=1",
            stderr="test failed",
        )

    transformer._run_command = fake_run_command  # type: ignore[method-assign]

    result = transformer.run_transform(parameters={"generate_docs": False})

    assert result.status == "failure"
    assert transformer.build_run_results == failed_results


def test_run_transform_emits_runtime_correlation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    class RecordingBus:
        def __init__(self) -> None:
            self.events: list[object] = []

        def emit(self, event: object) -> None:
            self.events.append(event)

    bus = RecordingBus()
    monkeypatch.setattr("phlo.hooks.emitters.get_hook_bus", lambda: bus)

    transformer = DbtTransformer(
        context=SimpleNamespace(
            run_id="run-44",
            partition_key="2026-03-08",
            job_name="daily_transform",
            asset_key="mart_orders",
            tags={"environment": "ci"},
            resources={},
        ),
        logger=get_logger("test_dbt_transformer_correlation"),
        project_dir=tmp_path,
        profiles_dir=tmp_path,
        target="ci",
    )

    def fake_run_command(args: list[str], env: dict[str, str] | None = None):
        return subprocess.CompletedProcess(
            args=["dbt"] + args,
            returncode=0,
            stdout="PASS=1 WARN=0 ERROR=0 SKIP=0 TOTAL=1",
            stderr="",
        )

    transformer._run_command = fake_run_command  # type: ignore[method-assign]

    result = transformer.run_transform(
        partition_key="2026-03-08",
        parameters={"generate_docs": False},
    )

    assert result.status == "success"
    transform_events = [event for event in bus.events if isinstance(event, TransformEvent)]
    telemetry_events = [event for event in bus.events if isinstance(event, TelemetryEvent)]
    assert transform_events
    assert telemetry_events
    assert transform_events[0].correlation.run_id == "run-44"
    assert transform_events[0].correlation.partition_key == "2026-03-08"
    assert transform_events[0].correlation.job_name == "daily_transform"
    assert telemetry_events[0].correlation.run_id == "run-44"
    assert telemetry_events[0].correlation.partition_key == "2026-03-08"


def test_run_transform_records_evidence_for_the_logical_run_and_project(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Without a project the evidence recorder dropped every dbt event (WAP gap)."""
    from phlo.capabilities.runtime import RuntimeRouting
    from phlo.hooks.events import LineageEvent, RunEvidenceObservationEvent

    from phlo_dbt.evidence import EVIDENCE_PROVIDER

    bus = SimpleNamespace(events=[])
    bus.emit = bus.events.append
    monkeypatch.setattr("phlo.hooks.emitters.get_hook_bus", lambda: bus)
    monkeypatch.setattr("phlo.run_evidence.emit.get_hook_bus", lambda: bus)
    manifest = {
        "nodes": {
            "model.p.orders": {
                "resource_type": "model",
                "name": "orders",
                "depends_on": {"nodes": ["model.p.raw"]},
            },
            "model.p.raw": {"resource_type": "model", "name": "raw", "depends_on": {"nodes": []}},
        },
        "sources": {},
    }

    def fake_run_command(args: list[str], env: dict[str, str] | None = None):
        target = Path(args[args.index("--target-path") + 1])
        target.mkdir(parents=True, exist_ok=True)
        (target / "manifest.json").write_text(json.dumps(manifest))
        (target / "run_results.json").write_text(json.dumps({"results": []}))
        return subprocess.CompletedProcess(["dbt", *args], 0, "PASS=1 TOTAL=1", "")

    transformer = DbtTransformer(
        context=SimpleNamespace(
            run_id="physical-run",
            asset_key="orders",
            routing=RuntimeRouting(run_id="logical-run", project_id="shop", attempt=2),
        ),
        logger=get_logger("test_dbt_transformer_evidence"),
        project_dir=tmp_path,
        profiles_dir=tmp_path,
    )
    monkeypatch.setattr(transformer, "_run_command", fake_run_command)

    assert transformer.run_transform(parameters={"generate_docs": False}).status == "success"

    transform = [event for event in bus.events if isinstance(event, TransformEvent)]
    assert {(e.correlation.project_id, e.correlation.run_id) for e in transform} == {
        ("shop", "logical-run")
    }
    assert {e.evidence_provider for e in transform} == {EVIDENCE_PROVIDER}
    assert all(e.correlation.attempt == 2 for e in transform)
    (artifacts,) = [e for e in bus.events if isinstance(e, RunEvidenceObservationEvent)]
    assert artifacts.evidence_provider == EVIDENCE_PROVIDER
    assert {a["artifact_kind"] for a in artifacts.artifacts} == {
        "dbt_manifest",
        "dbt_run_results",
    }
    lineage = [event for event in bus.events if isinstance(event, LineageEvent)]
    assert all(e.evidence_provider == EVIDENCE_PROVIDER for e in lineage)
    assert all(e.correlation.project_id == "shop" for e in lineage)


def test_run_transform_falls_back_when_run_results_missing(tmp_path: Path) -> None:
    """Verifies summary parsing fallback when run_results.json is absent."""
    transformer = DbtTransformer(
        context=None,
        logger=get_logger("test_dbt_transformer_missing_run_results"),
        project_dir=tmp_path,
        profiles_dir=tmp_path,
    )

    def fake_run_command(args: list[str], env: dict[str, str] | None = None):
        """Return a synthetic successful dbt run command result."""
        return subprocess.CompletedProcess(
            args=["dbt"] + args,
            returncode=0,
            stdout="PASS=2 WARN=0 ERROR=1 SKIP=0 TOTAL=3",
            stderr="",
        )

    transformer._run_command = fake_run_command  # type: ignore[method-assign]

    result = transformer.run_transform(parameters={"generate_docs": False})

    assert result.status == "success"
    assert result.models_built == -1
    assert result.models_failed == -1
    assert result.tests_passed == -1
    assert result.tests_failed == -1
    assert result.metadata["counts_source"] == "summary_only_combined"


def test_ensure_compiled_strips_colliding_project_dir_env(tmp_path, monkeypatch) -> None:
    """DBT_PROJECT_DIR must not leak into the child dbt process.

    The variable doubles as phlo-dbt's project-dir setting; when a project
    customizes it, dbt resolves its default --project-dir from the leaked
    value relative to the working directory and parse fails with
    "Path ... does not exist".
    """
    import json

    project = tmp_path / "dbt"
    (project / "target").mkdir(parents=True)
    (project / "profiles").mkdir()

    captured: dict = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        captured["env"] = kwargs.get("env") or {}
        manifest = project / "target" / "manifest.json"
        manifest.write_text(json.dumps({"nodes": {}, "sources": {}}))
        from types import SimpleNamespace

        return SimpleNamespace(returncode=0)

    monkeypatch.setattr("phlo_dbt.transformer.subprocess.run", fake_run)
    monkeypatch.setenv("DBT_PROJECT_DIR", "workflows/operational_marts/dbt")

    assert ensure_compiled(project, project / "profiles") is True
    assert "--project-dir" in captured["cmd"]
    assert str(project) in captured["cmd"]
    assert "DBT_PROJECT_DIR" not in captured["env"]


def test_run_command_strips_colliding_project_dir_env(tmp_path, monkeypatch) -> None:
    """Runtime dbt invocations also drop the phlo-owned DBT_PROJECT_DIR."""

    from phlo_dbt.transformer import DbtTransformer

    project = tmp_path / "dbt"
    project.mkdir()

    captured: dict = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        captured["env"] = kwargs.get("env") or {}
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    from phlo.logging import get_logger

    transformer = DbtTransformer(
        context=None,
        logger=get_logger("test_dbt_transformer_run_command"),
        project_dir=project,
        profiles_dir=project / "profiles",
    )
    monkeypatch_env = {
        "DBT_PROJECT_DIR": "workflows/operational_marts/dbt",
        "PATH": "/custom/test-bin",
    }

    import phlo_dbt.transformer as mod

    monkeypatch.setattr(mod.subprocess, "run", fake_run)
    result = transformer._run_command(["build"], env=monkeypatch_env)

    assert result.returncode == 0
    assert "DBT_PROJECT_DIR" not in captured["env"]
    assert captured["env"]["PATH"] == "/custom/test-bin"  # explicit env values are preserved


def test_concurrent_builds_share_only_complete_parsing_state(tmp_path, monkeypatch):
    cache = tmp_path / "target" / ".phlo" / "partial_parse.msgpack"
    cache.parent.mkdir(parents=True)
    cache.write_bytes(b"saved" * 65536)
    ready = Barrier(2)

    def run_command(command, **kwargs):
        assert command[1] == "build", "Default execution must not generate a catalog"
        target = Path(command[command.index("--target-path") + 1])
        assert (target / "partial_parse.msgpack").read_bytes() == b"saved" * 65536
        assert not (target / "manifest.json").exists()
        assert not (target / "run_results.json").exists()
        ready.wait(timeout=30)
        run = target.parent.name
        (target / "partial_parse.msgpack").write_bytes(run.encode() * 65536)
        (target / "run_results.json").write_text(
            json.dumps({"results": [{"unique_id": f"model.project.{run}", "status": "success"}]})
        )
        return subprocess.CompletedProcess(command, int(run == "failed"), "", "")

    monkeypatch.setattr("phlo_dbt.transformer.subprocess.run", run_command)

    def build(run):
        transformer = DbtTransformer(
            context=SimpleNamespace(run_id=run, asset_key="model"),
            logger=get_logger("cache"),
            project_dir=tmp_path,
            profiles_dir=tmp_path,
        )
        result = transformer.run_transform()
        return result.status, transformer.build_run_results

    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(build, ["success", "failed"]))
    assert [result[0] for result in results] == ["success", "failure"]
    assert results[0][1] == {
        "results": [{"unique_id": "model.project.success", "status": "success"}]
    }
    assert results[1][1] == {
        "results": [{"unique_id": "model.project.failed", "status": "success"}]
    }
    assert cache.read_bytes() in (b"success" * 65536, b"failed" * 65536)
    assert sorted(path.name for path in cache.parent.iterdir()) == ["partial_parse.msgpack"]


def test_model_meta_opts_into_retention_against_its_relation() -> None:
    translator = DbtSpecTranslator()
    props = {
        "name": "events",
        "schema": "marts",
        "config": {"materialized": "table"},
        "meta": {"phlo/retention": {"column": "event_ts", "keep": "400d"}},
    }
    assert translator.get_metadata(props)["phlo/retention"] == {
        "column": "event_ts",
        "keep": "400d",
        "tables": ["marts.events"],
    }
    assert "phlo/retention" not in translator.get_metadata({**props, "meta": {}})


def test_model_retention_needs_a_materialized_table_and_a_valid_policy() -> None:
    from phlo.exceptions import PhloConfigError

    translator = DbtSpecTranslator()
    for materialized in ("ephemeral", "view", "materialized_view"):
        with pytest.raises(PhloConfigError, match="not materialized as a table"):
            translator.get_metadata(
                {
                    "name": "events",
                    "schema": "marts",
                    "config": {"materialized": materialized},
                    "meta": {"phlo/retention": {"column": "ts", "keep": "1d"}},
                }
            )
    for materialized in ("incremental", "snapshot"):
        assert translator.get_metadata(
            {
                "name": "events",
                "schema": "marts",
                "config": {"materialized": materialized},
                "meta": {"phlo/retention": {"column": "ts", "keep": "1d"}},
            }
        )["phlo/retention"]["tables"] == ["marts.events"]
    with pytest.raises(PhloConfigError):
        translator.get_metadata(
            {
                "name": "events",
                "schema": "marts",
                "config": {"materialized": "table"},
                "meta": {"phlo/retention": {"column": "ts"}},
            }
        )


def test_dbt_executable_prefers_the_interpreter_environment(monkeypatch, tmp_path: Path) -> None:
    """A scheduler started without its venv on PATH still finds the venv's dbt."""
    from phlo_dbt import transformer

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "dbt").write_text("#!/bin/sh\n")
    monkeypatch.setattr(transformer.sys, "executable", str(bin_dir / "python"))
    monkeypatch.setattr(transformer.os, "name", "posix")

    assert transformer.resolve_dbt_executable() == str(bin_dir / "dbt")


def test_dbt_executable_falls_back_to_path(monkeypatch, tmp_path: Path) -> None:
    """Without a dbt beside the interpreter, PATH decides."""
    from phlo_dbt import transformer

    monkeypatch.setattr(transformer.sys, "executable", str(tmp_path / "python"))
    monkeypatch.setattr(transformer.shutil, "which", lambda _name: "/usr/bin/dbt")

    assert transformer.resolve_dbt_executable() == "/usr/bin/dbt"


@pytest.mark.parametrize(
    ("said", "built", "runs"),
    [
        ("Transaction conflict - attempting to create schema", False, 2),
        ("Transaction conflict in a model", True, 1),
        ("Compilation Error", False, 1),
    ],
)
def test_a_build_that_lost_a_race_before_it_built_anything_runs_again(
    monkeypatch, tmp_path: Path, said: str, built: bool, runs: int
) -> None:
    transformer = DbtTransformer(
        context=SimpleNamespace(run_id="run-1", tags={}),
        logger=logging.getLogger(__name__),
        project_dir=tmp_path,
        profiles_dir=tmp_path,
    )
    ran: list[list[str]] = []

    def run(args: list[str], env=None) -> subprocess.CompletedProcess:
        ran.append(args)
        artifacts = Path(args[args.index("--target-path") + 1])
        artifacts.mkdir(parents=True, exist_ok=True)
        if len(ran) == 1 and not built:
            output = f"10:00:00  Encountered an error:\nRuntime Error\n  {said}\n"
            return subprocess.CompletedProcess(args, 2, stdout=output, stderr="")
        (artifacts / "run_results.json").write_text('{"results": []}')
        return subprocess.CompletedProcess(args, int(built), stdout=said, stderr="")

    monkeypatch.setattr(transformer, "_run_command", run)

    result = transformer.run_transform()

    assert len(ran) == runs
    if runs == 2:
        assert result.status == "success"
    elif not built:
        # What went wrong comes first: a run shows only the start of it.
        assert result.error == f"dbt build failed: Runtime Error\n  {said}"
