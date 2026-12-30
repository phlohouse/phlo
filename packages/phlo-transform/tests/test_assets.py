"""Asset specs, activation rules, adapter flags, and run-result translation."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

import pytest
from phlo.capabilities import CheckResult, EngineSession, MaterializeResult
from phlo.capabilities.asset_roles import (
    DESCRIPTION_TAG,
    GENERATED,
    is_transform,
    promised_columns,
    supports_full_refresh,
)
from phlo.exceptions import PhloCapabilitySetupError, PhloConfigError
from phlo.helpers.testing import FakeRuntimeContext

from phlo_transform import assets as assets_module
from phlo_transform.assets import (
    _check_words,
    _column_lineage_metadata,
    adapter_args,
    adapter_invocation,
    build_workspace_asset_specs,
    has_dbt_project,
    provider_is_active,
)
from phlo_transform.binary import Invocation
from phlo_transform.settings import TransformSettings
from phlo_transform.workspace import WorkspaceTest

if TYPE_CHECKING:
    from pathlib import Path

MODELS = ("stg_orders", "orders")


def _invocation(returncode: int = 0) -> Invocation:
    return Invocation(command=("phlo-transform",), returncode=returncode, stdout="{}", stderr="")


def test_leaf_keys_are_dbt_compatible_and_deps_use_same_map(
    tmp_path: Path, transform_settings: TransformSettings, fake_workspace
) -> None:
    specs = build_workspace_asset_specs(tmp_path, transform_settings)

    assert [spec.key for spec in specs] == ["stg_orders", "orders"]
    assert specs[1].deps == ["stg_orders"]
    assert specs[1].group == "analytics"
    assert specs[1].metadata["transform_model"] == "analytics.orders"
    assert specs[1].metadata["phlo/relation"] == "analytics.orders"
    assert specs[1].metadata["transform_engine"] == "phlo-transform"
    assert specs[1].metadata["owner"] == "sales"
    assert "owner" not in specs[0].metadata
    # Declared role and ability, read by shared code instead of the engine name.
    assert is_transform(specs[1])
    assert supports_full_refresh(specs[1])
    # phlo made the description up, so the model still counts as one without any.
    assert specs[1].tags[DESCRIPTION_TAG] == GENERATED
    assert specs[1].metadata["transform_test_names"] == ["analytics.orders.generated.not_null_id"]
    assert specs[1].checks[0].name == "analytics_orders_generated_not_null_id"
    assert specs[1].checks[0].description == "id is never empty"


def test_a_check_on_several_columns_names_each_of_them() -> None:
    words = _check_words("gold.sales.generated.unique_city_sold_on", ("sold_on", "city"))

    assert words == "No two rows have the same sold_on and city"
    assert _check_words("gold.sales.generated.unique_sold_on", ("sold_on",)).endswith("sold_on")


def test_logical_keys_keep_the_namespace(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    transform_settings: TransformSettings,
    fake_workspace,
) -> None:
    monkeypatch.setenv("PHLO_TRANSFORM_ASSET_KEY", "logical")
    settings = TransformSettings(_project_root=tmp_path)

    specs = build_workspace_asset_specs(tmp_path, settings)

    assert [spec.key for spec in specs] == ["analytics.stg_orders", "analytics.orders"]
    assert specs[1].deps == ["analytics.stg_orders"]


def test_leaf_collision_fails_with_guidance(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    transform_settings: TransformSettings,
    fake_workspace,
) -> None:
    from phlo_transform.workspace import WorkspaceModel

    duplicate = WorkspaceModel(
        id="model://other/orders",
        name="other.orders",
        namespace="other",
        materialization="table",
        target="other.orders",
        version="9999999",
        path="transforms/orders.sql",
        tags=(),
        depends_on=(),
        sources=(),
    )
    broken = fake_workspace.__class__(
        root=fake_workspace.root,
        binary=fake_workspace.binary,
        models=(*fake_workspace.models, duplicate),
        tests=(),
        sources=(),
    )

    monkeypatch.setattr(assets_module, "load_workspace", lambda *args, **kwargs: broken)

    with pytest.raises(PhloCapabilitySetupError, match="asset key collision"):
        build_workspace_asset_specs(tmp_path, transform_settings)


def test_source_asset_bindings_become_dependencies(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    transform_settings: TransformSettings,
    fake_workspace,
) -> None:
    bound = fake_workspace.__class__(
        root=fake_workspace.root,
        binary=fake_workspace.binary,
        models=fake_workspace.models,
        tests=fake_workspace.tests,
        sources=fake_workspace.sources,
        source_assets={"raw.orders": "sling_orders"},
    )
    monkeypatch.setattr(assets_module, "load_workspace", lambda *args, **kwargs: bound)

    specs = {spec.key: spec for spec in build_workspace_asset_specs(tmp_path, transform_settings)}

    assert specs["stg_orders"].deps == ["sling_orders"]
    assert specs["stg_orders"].metadata["transform_source_assets"] == ["sling_orders"]
    assert specs["orders"].deps == ["stg_orders"]


def test_column_lineage_metadata_maps_model_columns(
    monkeypatch: pytest.MonkeyPatch,
    transform_settings: TransformSettings,
    fake_workspace,
) -> None:
    payload = {
        "model": {
            "columns": [
                {
                    "name": "id",
                    "inputs": [
                        "analytics.stg_orders.id",
                        "analytics.orders.id",
                    ],
                }
            ]
        }
    }

    monkeypatch.setattr(
        assets_module,
        "run_json",
        lambda *args, **kwargs: (payload, _invocation()),
    )
    metadata = _column_lineage_metadata(
        fake_workspace,
        fake_workspace.models[1],
        transform_settings,
    )

    lineage = metadata["column_lineage"].lineage
    assert [dep.asset_key.path for dep in lineage.deps_by_column["id"]] == [
        ["orders"],
        ["stg_orders"],
    ]


def test_run_translates_materialization_and_only_own_tests(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    transform_settings: TransformSettings,
    fake_workspace,
) -> None:
    payload = {
        "run_id": "run-1",
        "plan_id": "plan-1",
        "status": "passed",
        "counts": {"passed": 2, "failed": 0, "skipped": 0},
        "models": [
            {
                "model": "analytics.orders",
                "status": "passed",
                "action": "build",
                "reasons": ["SQL changed"],
                "previous_version": "old-version",
                "desired_version": "new-version",
                "sql_hash": "hash-1",
                "duration_ms": 7,
                "query_id": "q-1",
            }
        ],
        "tests": [
            {"test": "analytics.orders.generated.not_null_id", "status": "passed", "row_count": 0},
            {"test": "analytics.stg_orders.generated.other", "status": "failed", "row_count": 3},
        ],
    }
    seen: list[list[str]] = []

    def fake_run_json(binary, args, *, settings, root, environment=None):
        seen.append(list(args))
        return payload, _invocation()

    monkeypatch.setattr(assets_module, "run_json", fake_run_json)
    specs = {spec.key: spec for spec in build_workspace_asset_specs(tmp_path, transform_settings)}

    results = list(specs["orders"].run.fn(FakeRuntimeContext()))

    checks = [result for result in results if isinstance(result, CheckResult)]
    materializations = [result for result in results if isinstance(result, MaterializeResult)]
    assert len(checks) == 1
    assert checks[0].check_name == "analytics_orders_generated_not_null_id"
    assert checks[0].passed is True
    assert materializations[0].status == "success"
    assert materializations[0].metadata["transform_run_id"] == "run-1"
    assert materializations[0].metadata["transform_action"] == "build"
    assert materializations[0].metadata["transform_reasons"] == ["SQL changed"]
    assert materializations[0].metadata["transform_previous_version"] == "old-version"
    assert materializations[0].metadata["transform_desired_version"] == "new-version"
    assert materializations[0].metadata["transform_sql_hash"] == "hash-1"
    assert materializations[0].metadata["transform_duration_ms"] == 7
    assert seen[0][:3] == ["run", "--select", "analytics.orders"]
    assert "duckdb" in seen[0]


def test_a_workspace_that_does_not_compile_names_the_broken_model(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    transform_settings: TransformSettings,
    fake_workspace,
) -> None:
    """The engine then answers with its blocked plan, whose tests never ran."""
    monkeypatch.setattr(assets_module, "load_workspace", lambda *args, **kwargs: fake_workspace)
    payload = {
        "blocked": True,
        "models": [{"id": "analytics.orders", "action": "unknown"}],
        "diagnostics": [
            {"severity": "warning", "message": "slow", "path": "analytics.orders"},
            {"severity": "error", "message": "unknown column `nme`", "path": "analytics.totals"},
        ],
    }
    monkeypatch.setattr(
        assets_module, "run_json", lambda *args, **kwargs: (payload, _invocation(returncode=1))
    )
    specs = {spec.key: spec for spec in build_workspace_asset_specs(tmp_path, transform_settings)}

    with pytest.raises(PhloConfigError, match="errors: analytics.totals: unknown column `nme`"):
        specs["orders"].run.fn(FakeRuntimeContext())


def test_failed_run_materialises_as_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    transform_settings: TransformSettings,
    fake_workspace,
) -> None:
    payload = {
        "status": "failed",
        "counts": {"passed": 0, "failed": 1},
        "models": [{"model": "analytics.orders", "status": "failed", "duration_ms": 2}],
        "tests": [
            {
                "test": "analytics.orders.generated.not_null_id",
                "status": "failed",
                "row_count": 4,
                "failure": {"category": "test", "message": "test returned 4 row(s)", "attempt": 1},
            }
        ],
    }
    monkeypatch.setattr(
        assets_module, "run_json", lambda *args, **kwargs: (payload, _invocation(returncode=1))
    )
    specs = {spec.key: spec for spec in build_workspace_asset_specs(tmp_path, transform_settings)}

    results = list(specs["orders"].run.fn(FakeRuntimeContext()))

    checks = [result for result in results if isinstance(result, CheckResult)]
    materializations = [result for result in results if isinstance(result, MaterializeResult)]
    assert checks[0].passed is False
    assert checks[0].metadata["error"] == "test returned 4 row(s)"
    assert materializations[0].status == "failure"


def test_a_failed_test_shows_the_rows_it_returned(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    transform_settings: TransformSettings,
    fake_workspace,
) -> None:
    payload = {
        "status": "failed",
        "models": [{"model": "analytics.orders", "status": "passed"}],
        "tests": [
            {
                "test": "analytics.orders.generated.not_null_id",
                "status": "failed",
                "row_count": 4,
                "sql": "SELECT * FROM orders WHERE id IS NULL",
                "failure": {"category": "test", "message": "test returned 4 row(s)"},
            }
        ],
    }
    asked: list[str | None] = []

    def rows(sql: str | None, root: Path) -> list[dict[str, object]]:
        asked.append(sql)
        return [{"id": None, "amount": 7}]

    monkeypatch.setattr(assets_module, "failed_rows", rows)
    monkeypatch.setattr(
        assets_module, "run_json", lambda *args, **kwargs: (payload, _invocation(returncode=1))
    )
    specs = {spec.key: spec for spec in build_workspace_asset_specs(tmp_path, transform_settings)}

    results = list(specs["orders"].run.fn(FakeRuntimeContext()))

    assert asked == ["SELECT * FROM orders WHERE id IS NULL"]
    check = next(result for result in results if isinstance(result, CheckResult))
    assert check.metadata["failed_rows"] == [{"id": None, "amount": 7}]
    written = next(result for result in results if isinstance(result, MaterializeResult))
    assert written.metadata["error"].splitlines()[1:] == [
        f"Rows that failed {check.check_name} (first 1 of 4):",
        "  id=null, amount=7",
    ]


def test_missing_test_report_is_a_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    transform_settings: TransformSettings,
    fake_workspace,
) -> None:
    payload = {"status": "skipped", "counts": {"skipped": 1}, "models": [], "tests": []}
    monkeypatch.setattr(assets_module, "run_json", lambda *args, **kwargs: (payload, _invocation()))
    specs = {spec.key: spec for spec in build_workspace_asset_specs(tmp_path, transform_settings)}

    results = list(specs["orders"].run.fn(FakeRuntimeContext()))

    check = next(result for result in results if isinstance(result, CheckResult))
    assert check.passed is False
    assert check.metadata["error"] == "test did not report a result"


def _with_a_test_of(workspace, monkeypatch, targets: tuple[str, ...]) -> None:
    """Add the test ``across``, and two models that have nothing to do with the others."""
    alone = [
        replace(workspace.models[0], name=f"analytics.{name}", sources=()) for name in ("a", "b")
    ]
    across = WorkspaceTest(id="test://across", name="across", targets=targets)
    changed = replace(workspace, models=(*workspace.models, *alone), tests=(across,))
    monkeypatch.setattr(assets_module, "load_workspace", lambda *args, **kwargs: changed)


def test_a_test_of_two_models_runs_once_the_last_one_is_built(
    tmp_path, monkeypatch, transform_settings, fake_workspace
) -> None:
    _with_a_test_of(fake_workspace, monkeypatch, ("analytics.stg_orders", "analytics.orders"))
    # The engine runs a test when a run has all the models that it reads.
    monkeypatch.setattr(
        assets_module,
        "run_json",
        lambda *args, **kwargs: (
            {
                "status": "passed",
                "models": [{"model": "analytics.stg_orders", "status": "passed"}],
                "tests": [],
            },
            _invocation(),
        ),
    )
    specs = {spec.key: spec for spec in build_workspace_asset_specs(tmp_path, transform_settings)}

    assert [check.name for check in specs["orders"].checks] == ["across"]
    assert specs["stg_orders"].checks == []
    results = list(specs["stg_orders"].run.fn(FakeRuntimeContext()))
    assert [result.status for result in results] == ["success"]


@pytest.mark.parametrize("status", ["passed", "failed"])
def test_a_test_that_also_reads_a_model_outside_the_run_is_run_after_it(
    tmp_path, monkeypatch, transform_settings, fake_workspace, status
) -> None:
    _with_a_test_of(fake_workspace, monkeypatch, ("analytics.a", "analytics.b"))
    asked: list[list[str]] = []

    def answer(binary, args, **kwargs):
        asked.append(args)
        if args[0] == "test":
            tests = [{"test": "across", "status": status}, {"test": "other", "status": "failed"}]
            return {"tests": tests}, _invocation(int(status == "failed"))
        models = [{"model": "analytics.b", "status": "passed"}]
        return {"status": "passed", "models": models, "tests": []}, _invocation()

    monkeypatch.setattr(assets_module, "run_json", answer)
    specs = {spec.key: spec for spec in build_workspace_asset_specs(tmp_path, transform_settings)}

    # Nothing in the SQL of `b` reads `a`, but its test does.
    assert "a" in specs["b"].deps
    result = specs["b"].run.group.fn(FakeRuntimeContext(), frozenset({"b"}))

    assert asked[1][:5] == ["test", "--select", "analytics.a", "--select", "analytics.b"]
    check = next(item for item in result.outcomes["b"] if isinstance(item, CheckResult))
    assert check.passed is (status == "passed")
    assert (result.error is None) is (status == "passed")


@pytest.mark.parametrize(
    ("model_status", "test_status", "expected"),
    [
        ("passed", "passed", "success"),
        ("cached", "passed", "success"),
        ("skipped", "passed", "success"),
        ("failed", "blocked", "failure"),
        ("blocked", "blocked", "failure"),
        ("cancelled", "cancelled", "failure"),
        (None, "passed", "failure"),
        ("passed", "failed", "failure"),
        ("passed", None, "failure"),
    ],
)
def test_grouped_runs_attribute_model_and_test_evidence(
    tmp_path, monkeypatch, transform_settings, fake_workspace, model_status, test_status, expected
):
    def report(binary, args, **kwargs):
        if args[0] == "explain":
            return {}, _invocation()
        models = [{"model": "analytics.stg_orders", "status": "passed"}]
        if model_status is not None:
            models.append({"model": "analytics.orders", "status": model_status})
        tests = (
            [{"test": "analytics.orders.generated.not_null_id", "status": test_status}]
            if test_status is not None
            else []
        )
        return {"status": "failed", "models": models, "tests": tests}, _invocation(1)

    monkeypatch.setattr(assets_module, "run_json", report)
    specs = build_workspace_asset_specs(tmp_path, transform_settings)
    group = specs[0].run.group
    result = group.fn(FakeRuntimeContext(), frozenset({"stg_orders", "orders"}))
    assert result.error is not None
    assert set(result.outcomes) == {"stg_orders", "orders"}
    mats = {
        key: next(item for item in items if isinstance(item, MaterializeResult))
        for key, items in result.outcomes.items()
    }
    assert mats["stg_orders"].status == "success"
    assert mats["orders"].status == expected
    assert not any(isinstance(item, CheckResult) for item in result.outcomes["stg_orders"])
    checks = [item for item in result.outcomes["orders"] if isinstance(item, CheckResult)]
    assert len(checks) == 1 and checks[0].asset_key == "orders"
    assert checks[0].passed == (test_status == "passed")
    ran = test_status in {"passed", "failed"}
    assert checks[0].metadata.get("not_run", False) is not ran


def test_grouped_subset_ignores_extra_dependency_reports(
    tmp_path, monkeypatch, transform_settings, fake_workspace
):
    def report(binary, args, **kwargs):
        if args[0] == "explain":
            return {}, _invocation()
        selected = [args[i + 1] for i, arg in enumerate(args) if arg == "--select"]
        return {
            "run_id": ",".join(selected),
            "status": "passed",
            "models": [
                {"model": "analytics.stg_orders", "status": "skipped"},
                {"model": "analytics.orders", "status": "passed"},
            ],
            "tests": [{"test": "analytics.orders.generated.not_null_id", "status": "passed"}],
        }, _invocation()

    monkeypatch.setattr(assets_module, "run_json", report)
    specs = build_workspace_asset_specs(tmp_path, transform_settings)
    result = specs[0].run.group.fn(FakeRuntimeContext(), frozenset({"orders"}))
    assert result.error is None
    assert set(result.outcomes) == {"orders"}
    mat = next(item for item in result.outcomes["orders"] if isinstance(item, MaterializeResult))
    assert mat.metadata["transform_run_id"] == "analytics.orders"


def test_grouping_can_retain_legacy_asset_execution(tmp_path, monkeypatch, fake_workspace):
    monkeypatch.setenv("PHLO_TRANSFORM_GROUP_EXECUTION", "false")
    settings = assets_module.get_settings(tmp_path)
    specs = build_workspace_asset_specs(tmp_path, settings)
    assert not settings.group_execution
    assert all(spec.run.group is None for spec in specs)


def test_activation_follows_dbt_default_then_marker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PHLO_TRANSFORMATION_PROVIDER", raising=False)
    assert has_dbt_project(tmp_path) is False
    assert provider_is_active(tmp_path) is True

    dbt_project = tmp_path / "dbt"
    dbt_project.mkdir(parents=True)
    (dbt_project / "dbt_project.yml").write_text("name: demo\n")
    assert provider_is_active(tmp_path) is False

    (tmp_path / ".phlo").mkdir()
    (tmp_path / ".phlo" / "transformation-provider").write_text("phlo-transform\n")
    assert provider_is_active(tmp_path) is True


def test_env_override_beats_project_marker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / ".phlo").mkdir()
    (tmp_path / ".phlo" / "transformation-provider").write_text("transform\n")
    monkeypatch.setenv("PHLO_TRANSFORMATION_PROVIDER", "dbt")

    assert provider_is_active(tmp_path) is False


def test_adapter_args_use_trino_engine_metadata(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PHLO_TRANSFORM_ADAPTER", raising=False)
    monkeypatch.setenv("PHLO_TRANSFORM_TRINO_ENDPOINT", "http://trino.internal:8080")
    settings = TransformSettings(_project_root=tmp_path)

    args = adapter_args(None, settings)

    assert args[:4] == ["--adapter", "trino", "--trino-endpoint", "http://trino.internal:8080"]


def test_adapter_args_use_explicit_duckdb(
    tmp_path: Path, transform_settings: TransformSettings
) -> None:
    args = adapter_args(None, transform_settings)

    assert args[:2] == ["--adapter", "duckdb"]


def test_transform_assets_skip_the_workspace_when_dbt_is_active(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    called: list[bool] = []
    monkeypatch.setattr(
        assets_module,
        "build_workspace_asset_specs",
        lambda *args, **kwargs: called.append(True) or [],
    )
    monkeypatch.setenv("PHLO_TRANSFORMATION_PROVIDER", "dbt")

    assert assets_module.build_transform_asset_specs(tmp_path) == []
    assert called == []


class _SessionEngine:
    """A query engine provider that describes its session (``SessionQueryEngine``)."""

    def __init__(self, session: EngineSession) -> None:
        self.session = session

    def engine_session(self, *, read_only: bool = False) -> EngineSession:
        return self.session


class _RefSessionEngine(_SessionEngine):
    def provision_ref_query_catalog(self, ref: str) -> str:
        return "phlo_" + ref.replace("/", "_")

    def drop_ref_query_catalog(self, ref: str) -> None:
        """Match the query-engine ref catalogue protocol."""

    def for_ref(self, ref: str) -> _SessionEngine:
        catalog = self.provision_ref_query_catalog(ref)
        return _SessionEngine(replace(self.session, catalog=catalog))


class _OneBranchEngine(_SessionEngine):
    """An engine that reads the live tables whatever ref it is given."""

    def for_ref(self, ref: str) -> _OneBranchEngine:
        return self


class _CopiesOnlyEngine(_SessionEngine):
    """An engine that knows only the copies phlo makes."""

    def for_ref(self, ref: str) -> _CopiesOnlyEngine:
        raise ValueError(f"{ref!r} is not a private copy phlo made")


def _resolution(name: str, provider: object):
    from types import SimpleNamespace

    return SimpleNamespace(name=name, provider=provider, metadata={})


def _use_engine(monkeypatch: pytest.MonkeyPatch, resolution) -> None:
    monkeypatch.setattr(
        assets_module, "_query_engine_resolution", lambda runtime, discover=False: resolution
    )


def test_adapter_args_provision_the_runtime_ref_catalog(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = EngineSession(dialect="trino", endpoint="http://trino:8080", catalog="iceberg")
    _use_engine(monkeypatch, _resolution("trino", _RefSessionEngine(session)))
    monkeypatch.setenv("PHLO_TRANSFORM_ADAPTER", "trino")
    settings = TransformSettings(_project_root=tmp_path)
    runtime = FakeRuntimeContext(tags={"phlo/ref": "ci/pr-1"})

    args = adapter_args(runtime, settings)

    assert "--catalog" in args
    assert args[args.index("--catalog") + 1] == "phlo_ci_pr-1"
    assert args[args.index("--environment") + 1] == "ci/pr-1"


def test_a_named_branch_builds_into_its_own_catalog(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = EngineSession(dialect="trino", endpoint="http://trino:8080", catalog="iceberg")
    _use_engine(monkeypatch, _resolution("trino", _RefSessionEngine(session)))

    args, _ = adapter_invocation(None, TransformSettings(_project_root=tmp_path), ref="dev")

    assert args[args.index("--catalog") + 1] == "phlo_dev"
    assert args[args.index("--environment") + 1] == "dev"


@pytest.mark.parametrize("engine", [_SessionEngine, _OneBranchEngine, _CopiesOnlyEngine])
@pytest.mark.parametrize("dialect", ["duckdb", "trino"])
def test_a_named_branch_never_builds_into_the_live_tables(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, engine: type[_SessionEngine], dialect: str
) -> None:
    session = EngineSession(dialect=dialect, catalog="lake", setup_sql=("ATTACH 'x' AS lake",))
    _use_engine(monkeypatch, _resolution("any-engine", engine(session)))
    settings = TransformSettings(_project_root=tmp_path)

    with pytest.raises(PhloConfigError, match="has no branch 'dev'"):
        adapter_invocation(None, settings, ref="dev")
    args, _ = adapter_invocation(None, settings, ref="main")

    assert args[:2] == ["--adapter", dialect]


def test_adapter_args_use_the_engine_catalog_without_a_ref(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = EngineSession(dialect="trino", endpoint="http://trino:8080", catalog="iceberg")
    _use_engine(monkeypatch, _resolution("trino", _SessionEngine(session)))
    monkeypatch.setenv("PHLO_TRANSFORM_ADAPTER", "trino")
    settings = TransformSettings(_project_root=tmp_path)

    args = adapter_args(FakeRuntimeContext(), settings)

    assert args[args.index("--catalog") + 1] == "iceberg"
    assert "--environment" not in args


def test_adapter_args_follow_the_project_query_engine_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The engine's session picks the adapter; nothing here names the engine plugin."""
    monkeypatch.delenv("PHLO_TRANSFORM_ADAPTER", raising=False)
    monkeypatch.delenv("PHLO_TRANSFORM_TRINO_ENDPOINT", raising=False)
    session = EngineSession(
        dialect="trino", endpoint="https://q:8081", user="phlo", password="s3cret", ca_file="/ca"
    )
    _use_engine(monkeypatch, _resolution("any-plugin-name", _SessionEngine(session)))
    settings = TransformSettings(_project_root=tmp_path)

    args, environment = adapter_invocation(FakeRuntimeContext(), settings)

    assert args[:4] == ["--adapter", "trino", "--trino-endpoint", "https://q:8081"]
    assert args[args.index("--trino-user") + 1] == "phlo"
    assert "s3cret" not in " ".join(args)
    assert "--trino-password" not in args
    assert environment == {"PHLO_TRINO_PASSWORD": "s3cret", "SSL_CERT_FILE": "/ca"}


def test_explicit_trino_password_travels_in_the_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PHLO_TRANSFORM_TRINO_ENDPOINT", "http://trino:8080")
    monkeypatch.setenv("PHLO_TRANSFORM_TRINO_PASSWORD", "from-settings")
    args, environment = adapter_invocation(None, TransformSettings(_project_root=tmp_path))

    assert "from-settings" not in args
    assert environment["PHLO_TRINO_PASSWORD"] == "from-settings"


def test_in_process_engine_session_attaches_the_project_tables(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PHLO_TRANSFORM_ADAPTER", raising=False)
    monkeypatch.delenv("PHLO_TRANSFORM_DUCKDB_PATH", raising=False)
    session = EngineSession(
        dialect="duckdb",
        catalog="lake",
        setup_sql=("INSTALL ducklake", "ATTACH 'ducklake:x' AS lake", "USE lake"),
    )
    _use_engine(monkeypatch, _resolution("duckdb", _SessionEngine(session)))

    args, environment = adapter_invocation(FakeRuntimeContext(), TransformSettings())

    assert args == ["--adapter", "duckdb", "--duckdb-path", ":memory:"]
    assert environment == {
        "PHLO_TRANSFORM_DUCKDB_SETUP": (
            "INSTALL ducklake;\nATTACH 'ducklake:x' AS lake;\nUSE lake;"
        )
    }


def test_adapter_args_refuse_an_engine_without_a_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PHLO_TRANSFORM_ADAPTER", raising=False)
    monkeypatch.delenv("PHLO_TRANSFORM_TRINO_ENDPOINT", raising=False)
    _use_engine(monkeypatch, _resolution("clickhouse", object()))

    with pytest.raises(PhloCapabilitySetupError, match="query engine 'clickhouse'"):
        adapter_args(FakeRuntimeContext(), TransformSettings(_project_root=tmp_path))


def test_adapter_args_refuse_a_dialect_the_binary_lacks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The installed binary's own report decides which dialects it can run."""
    monkeypatch.delenv("PHLO_TRANSFORM_ADAPTER", raising=False)
    session = EngineSession(dialect="exasol", endpoint="http://exasol:8563")
    _use_engine(monkeypatch, _resolution("exasol", _SessionEngine(session)))

    with pytest.raises(PhloCapabilitySetupError, match="no adapter for the project's query engine"):
        adapter_args(
            FakeRuntimeContext(),
            TransformSettings(_project_root=tmp_path),
            binary=tmp_path / "phlo-transform",
        )


def test_session_dialects_reach_any_adapter_the_binary_reports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A dialect phlo has no code for runs once the binary ships its adapter."""
    monkeypatch.delenv("PHLO_TRANSFORM_ADAPTER", raising=False)
    monkeypatch.delenv("PHLO_TRANSFORM_TRINO_ENDPOINT", raising=False)
    session = EngineSession(
        dialect="snowflake",
        endpoint="https://acme.snowflakecomputing.com",
        user="PHLO",
        ca_file="/ca",
        options={"account": "acme", "warehouse": "WH", "token": "pat-secret"},
    )
    _use_engine(monkeypatch, _resolution("snowflake", _SessionEngine(session)))

    args, environment = adapter_invocation(
        FakeRuntimeContext(),
        TransformSettings(_project_root=tmp_path),
        binary=tmp_path / "phlo-transform",
    )

    assert args == ["--adapter", "snowflake"]
    assert environment == {
        "SSL_CERT_FILE": "/ca",
        "PHLO_SNOWFLAKE_ENDPOINT": "https://acme.snowflakecomputing.com",
        "PHLO_SNOWFLAKE_USER": "PHLO",
        # Unset session fields clear inherited values instead of leaking them in.
        "PHLO_SNOWFLAKE_PASSWORD": None,
        "PHLO_SNOWFLAKE_ACCOUNT": "acme",
        "PHLO_SNOWFLAKE_WAREHOUSE": "WH",
        "PHLO_SNOWFLAKE_TOKEN": "pat-secret",
    }


def test_clickhouse_session_reaches_the_clickhouse_adapter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PHLO_TRANSFORM_ADAPTER", raising=False)
    monkeypatch.delenv("PHLO_TRANSFORM_TRINO_ENDPOINT", raising=False)
    session = EngineSession(
        dialect="clickhouse",
        endpoint="http://clickhouse:8123",
        user="phlo",
        password="ch-secret",
        options={"database": "analytics"},
    )
    _use_engine(monkeypatch, _resolution("clickhouse", _SessionEngine(session)))

    args, environment = adapter_invocation(
        FakeRuntimeContext(),
        TransformSettings(_project_root=tmp_path),
        binary=tmp_path / "phlo-transform",
    )

    assert args == ["--adapter", "clickhouse"]
    assert "ch-secret" not in " ".join(args)
    assert environment["PHLO_CLICKHOUSE_PASSWORD"] == "ch-secret"
    assert environment["PHLO_CLICKHOUSE_DATABASE"] == "analytics"


def test_adapter_args_never_point_trino_at_another_engine(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PHLO_TRANSFORM_TRINO_ENDPOINT", raising=False)
    session = EngineSession(
        dialect="clickhouse", endpoint="http://clickhouse:8123", catalog="clickhouse_db"
    )
    _use_engine(monkeypatch, _resolution("clickhouse", _SessionEngine(session)))
    monkeypatch.setenv("PHLO_TRANSFORM_ADAPTER", "trino")

    args = adapter_args(FakeRuntimeContext(), TransformSettings(_project_root=tmp_path))

    assert "http://clickhouse:8123" not in args
    assert "clickhouse_db" not in args


def test_phlo_approve_model_tag_holds_publication(
    tmp_path: Path, transform_settings: TransformSettings, fake_workspace, monkeypatch
) -> None:
    from dataclasses import replace

    tagged = replace(fake_workspace.models[1], tags=("phlo:approve",))
    monkeypatch.setattr(
        "phlo_transform.assets.load_workspace",
        lambda *args, **kwargs: replace(fake_workspace, models=(fake_workspace.models[0], tagged)),
    )

    specs = build_workspace_asset_specs(tmp_path, transform_settings)

    assert [spec.tags.get("phlo/approve") for spec in specs] == [None, "required"]


def test_scheduled_models_carry_their_cron(
    tmp_path: Path, transform_settings: TransformSettings, fake_workspace, monkeypatch
) -> None:
    from dataclasses import replace

    monkeypatch.setattr(
        "phlo_transform.assets.load_workspace",
        lambda *args, **kwargs: replace(
            fake_workspace, schedules={fake_workspace.models[1].name: "0 6 * * *"}
        ),
    )

    specs = build_workspace_asset_specs(tmp_path, transform_settings)

    assert [spec.run.cron for spec in specs] == [None, "0 6 * * *"]


def test_a_model_declares_the_columns_its_contract_promises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, transform_settings, fake_workspace
) -> None:
    from dataclasses import replace

    promised = {"id": "bigint"}
    monkeypatch.setattr(
        "phlo_transform.assets.load_workspace",
        lambda *args, **kwargs: replace(
            fake_workspace, contracts={fake_workspace.models[1].name: promised}
        ),
    )

    specs = build_workspace_asset_specs(tmp_path, transform_settings)

    assert [promised_columns(spec) for spec in specs] == [None, promised]


def _capture_runs(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    seen: list[list[str]] = []

    def fake_run_json(binary, args, *, settings, root, environment=None):
        seen.append(list(args))
        return {"status": "passed", "models": [], "tests": []}, _invocation()

    monkeypatch.setattr(assets_module, "run_json", fake_run_json)
    return seen


def test_full_refresh_tag_rebuilds_the_named_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, transform_settings, fake_workspace
) -> None:
    seen = _capture_runs(monkeypatch)
    specs = {spec.key: spec for spec in build_workspace_asset_specs(tmp_path, transform_settings)}

    list(specs["orders"].run.fn(FakeRuntimeContext(tags={"phlo/full_refresh_asset": "orders"})))
    list(specs["orders"].run.fn(FakeRuntimeContext(tags={"phlo/full_refresh_asset": "other"})))

    assert "--full-refresh" in seen[0]
    assert "--full-refresh" not in seen[1]


def test_full_refresh_needs_a_binary_that_supports_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, transform_settings, fake_workspace
) -> None:
    from phlo_transform.binary import BinaryCapabilities

    old = BinaryCapabilities(
        version="0.1.0", contract=1, adapters=("duckdb",), features=frozenset()
    )
    monkeypatch.setattr("phlo_transform.binary.binary_capabilities", lambda *a, **k: old)
    seen = _capture_runs(monkeypatch)
    specs = {spec.key: spec for spec in build_workspace_asset_specs(tmp_path, transform_settings)}

    with pytest.raises(PhloCapabilitySetupError, match="no 'full_refresh' feature"):
        specs["orders"].run.fn(FakeRuntimeContext(tags={"phlo/full_refresh_asset": "orders"}))
    assert seen == []


def _partitioned(fake_workspace, monkeypatch: pytest.MonkeyPatch):
    from dataclasses import replace

    daily = replace(
        fake_workspace.models[1], incremental_strategy="partition", incremental_columns=("d",)
    )
    workspace = replace(fake_workspace, models=(fake_workspace.models[0], daily))
    monkeypatch.setattr("phlo_transform.assets.load_workspace", lambda *args, **kwargs: workspace)
    return workspace


def test_single_column_partition_models_become_daily_assets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, transform_settings, fake_workspace
) -> None:
    _partitioned(fake_workspace, monkeypatch)
    seen = _capture_runs(monkeypatch)

    specs = {spec.key: spec for spec in build_workspace_asset_specs(tmp_path, transform_settings)}

    assert specs["orders"].partitions is not None
    assert specs["orders"].partitions.kind == "daily"
    assert specs["orders"].metadata["transform_partition_column"] == "d"
    assert specs["stg_orders"].partitions is None
    # A run's assets share one partitioning, so they never share a run group.
    assert specs["orders"].run.group.name != specs["stg_orders"].run.group.name

    list(specs["orders"].run.fn(FakeRuntimeContext(partition_key="2026-09-10")))
    assert seen[0][seen[0].index("--partition-key") + 1] == "2026-09-10"


def test_multi_column_partition_models_stay_unpartitioned(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, transform_settings, fake_workspace
) -> None:
    from dataclasses import replace

    wide = replace(
        fake_workspace.models[1],
        incremental_strategy="partition",
        incremental_columns=("d", "region"),
    )
    workspace = replace(fake_workspace, models=(fake_workspace.models[0], wide))
    monkeypatch.setattr("phlo_transform.assets.load_workspace", lambda *args, **kwargs: workspace)

    specs = {spec.key: spec for spec in build_workspace_asset_specs(tmp_path, transform_settings)}

    assert specs["orders"].partitions is None


def test_a_partition_never_runs_unpartitioned_models(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, transform_settings, fake_workspace
) -> None:
    workspace = _partitioned(fake_workspace, monkeypatch)
    seen = _capture_runs(monkeypatch)
    models = {"stg_orders": workspace.models[0], "orders": workspace.models[1]}

    with pytest.raises(PhloCapabilitySetupError, match="also selects unpartitioned"):
        assets_module._run_models(
            workspace, models, transform_settings, FakeRuntimeContext(partition_key="2026-09-10")
        )
    assert seen == []


def test_binary_capabilities_are_read_once_and_old_binaries_are_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json
    import stat

    from phlo_transform import binary as binary_module

    monkeypatch.undo()
    settings = TransformSettings(_project_root=tmp_path)
    calls = tmp_path / "calls"
    engine = tmp_path / "phlo-transform"
    report = {"ok": True, "version": "0.1.0", "contract": 1, "adapters": ["duckdb"], "features": []}
    engine.write_text(f"#!/bin/sh\necho x >> {calls}\necho '{json.dumps(report)}'\n")
    engine.chmod(engine.stat().st_mode | stat.S_IEXEC)

    first = binary_module.binary_capabilities(engine, settings)
    second = binary_module.binary_capabilities(engine, settings)

    assert first == second
    assert first.adapters == ("duckdb",)
    assert len(calls.read_text().splitlines()) == 1

    old = tmp_path / "old-phlo-transform"
    old.write_text("#!/bin/sh\necho 'error: unrecognized subcommand' >&2\nexit 2\n")
    old.chmod(old.stat().st_mode | stat.S_IEXEC)
    with pytest.raises(PhloCapabilitySetupError, match="does not report its capabilities"):
        binary_module.binary_capabilities(old, settings)


def test_a_failed_run_says_why_its_models_failed() -> None:
    payload = {
        "status": "failed",
        "models": [
            {"model": "analytics.ok", "status": "passed"},
            {
                "model": "analytics.stg_events",
                "status": "failed",
                "failure": {"category": "sql", "message": "SYNTAX_ERROR: mismatched input '-'"},
            },
        ],
        "tests": [{"test": "t", "status": "failed", "failure": "not a mapping"}],
    }

    assert assets_module._failure_detail(payload) == (
        ": analytics.stg_events: SYNTAX_ERROR: mismatched input '-'"
    )
    assert assets_module._failure_detail({"status": "failed"}) == ""


def test_a_test_that_warns_stops_nothing(
    tmp_path, monkeypatch, transform_settings, fake_workspace
) -> None:
    warns = WorkspaceTest(id="w", name="odd", targets=("analytics.stg_orders",), warns=True)
    workspace = replace(fake_workspace, tests=(warns,))
    monkeypatch.setattr(assets_module, "load_workspace", lambda *args, **kwargs: workspace)
    ended = {"test": "odd", "status": "warned", "row_count": 2}

    def answer(binary, args, **kwargs):
        models = [{"model": f"analytics.{name}", "status": "passed"} for name in MODELS]
        failure = {"message": "test returned 2 row(s)"}
        tests = [{**ended, "failure": failure}]
        return {"status": "passed", "models": models, "tests": tests}, _invocation()

    monkeypatch.setattr(assets_module, "run_json", answer)
    specs = {spec.key: spec for spec in build_workspace_asset_specs(tmp_path, transform_settings)}
    [declared] = specs["stg_orders"].checks
    assert declared.blocking is False
    # Its readers do not have to wait for it in a later step.
    assert specs["orders"].run.group is specs["stg_orders"].run.group

    outcomes = list(specs["stg_orders"].run.fn(FakeRuntimeContext()))
    check, built = outcomes
    assert (check.passed, check.severity) == (False, "warn")
    assert check.metadata["error"] == "test returned 2 row(s)"
    assert built.status == "success" and "error" not in built.metadata

    # One that cannot run did not find rows, and is an error.
    ended["status"] = "failed"
    check, built = specs["stg_orders"].run.fn(FakeRuntimeContext())
    assert check.severity == "error" and built.status == "failure"


def test_a_broken_model_fails_with_its_readers_and_no_others(
    tmp_path, monkeypatch, transform_settings, fake_workspace
) -> None:
    staging, orders = fake_workspace.models
    broken = replace(staging, name="analytics.bad", problem="bad.sql:1: no such word")
    reader = replace(orders, name="analytics.on_bad", depends_on=("analytics.bad",))
    # A test that also reads the broken model is not a reason for `orders` to wait for it.
    both = WorkspaceTest(id="b", name="both", targets=("analytics.bad", "analytics.orders"))
    workspace = replace(
        fake_workspace,
        models=(staging, orders, broken, reader),
        tests=(*fake_workspace.tests, both),
    )
    monkeypatch.setattr(assets_module, "load_workspace", lambda *args, **kwargs: workspace)
    ran: list[list[str]] = []

    def answer(binary, args, **kwargs):
        if args[0] != "run":
            return {}, _invocation()
        ran.append(args)
        models = [{"model": f"analytics.{name}", "status": "passed"} for name in MODELS]
        tests = [{"test": fake_workspace.tests[0].name, "status": "passed"}]
        return {"status": "passed", "models": models, "tests": tests}, _invocation()

    monkeypatch.setattr(assets_module, "run_json", answer)
    specs = {spec.key: spec for spec in build_workspace_asset_specs(tmp_path, transform_settings)}
    assert specs["orders"].deps == ["stg_orders"]
    assert [check.name for check in specs["bad"].checks] == ["both"]
    assert "no such word" in specs["on_bad"].metadata["transform_problem"]

    result = specs["bad"].run.group.fn(FakeRuntimeContext(), frozenset(specs))
    assert [arg for arg in ran[0] if arg.startswith("analytics.")] == [
        "analytics.stg_orders",
        "analytics.orders",
    ]
    ended = {
        key: next(item for item in items if isinstance(item, MaterializeResult))
        for key, items in result.outcomes.items()
    }
    assert {key: item.status for key, item in ended.items()} == {
        "stg_orders": "success",
        "orders": "success",
        "bad": "failure",
        "on_bad": "failure",
    }
    assert ended["bad"].metadata["error"] == (
        "analytics.bad cannot be built: bad.sql:1: no such word"
    )
    assert "analytics.on_bad reads analytics.bad" in ended["on_bad"].metadata["error"]

    # Alone, nothing is asked of the engine.
    ran.clear()
    outcomes = list(specs["on_bad"].run.fn(FakeRuntimeContext()))
    assert outcomes[-1].status == "failure" and ran == []


def test_a_mistake_that_shows_only_in_the_run_stops_its_model_and_readers_alone(
    tmp_path, monkeypatch, transform_settings, fake_workspace
) -> None:
    staging, orders = fake_workspace.models
    broken = replace(staging, name="analytics.bad")
    reader = replace(orders, name="analytics.on_bad", depends_on=("analytics.bad",))
    workspace = replace(fake_workspace, models=(staging, orders, broken, reader))
    monkeypatch.setattr(assets_module, "load_workspace", lambda *args, **kwargs: workspace)
    refusal = {"severity": "error", "message": "unknown column `nme`", "path": "analytics.bad"}
    others: list[dict[str, str]] = []
    ran: list[list[str]] = []

    def answer(binary, args, **kwargs):
        if args[0] != "run":
            return {}, _invocation()
        chosen = [arg for arg in args if arg.startswith("analytics.")]
        ran.append(chosen)
        if "analytics.bad" in chosen or "analytics.on_bad" in chosen:
            found = {**refusal, "models": ["analytics.bad"]}
            return {"blocked": True, "diagnostics": [found, *others]}, _invocation(returncode=1)
        models = [{"model": name, "status": "passed"} for name in chosen]
        tests = [{"test": fake_workspace.tests[0].name, "status": "passed"}]
        return {"status": "passed", "models": models, "tests": tests}, _invocation()

    monkeypatch.setattr(assets_module, "run_json", answer)
    specs = {spec.key: spec for spec in build_workspace_asset_specs(tmp_path, transform_settings)}
    group = specs["bad"].run.group.fn

    ended = {
        key: next(item for item in items if isinstance(item, MaterializeResult))
        for key, items in group(FakeRuntimeContext(), frozenset(specs)).outcomes.items()
    }
    assert {key: item.status for key, item in ended.items()} == {
        "stg_orders": "success",
        "orders": "success",
        "bad": "failure",
        "on_bad": "failure",
    }
    assert ended["bad"].metadata["error"] == "analytics.bad cannot be built: unknown column `nme`"
    assert "analytics.on_bad reads analytics.bad" in ended["on_bad"].metadata["error"]
    assert ran[1:] == [["analytics.stg_orders", "analytics.orders"]]

    # Without one that can be built, it is the run that fails.
    ran.clear()
    with pytest.raises(PhloConfigError, match="unknown column `nme`") as refused:
        group(FakeRuntimeContext(), frozenset({"bad", "on_bad"}))
    # The name that the guides show and explain.
    assert str(refused.value).startswith("PhloConfigError (PHLO-005): Nothing was built")
    assert len(ran) == 1

    # Nor when something else is wrong as well, which must not go unsaid.
    ran.clear()
    others.append({"severity": "error", "message": "no such table", "test": "t", "path": "t.sql"})
    with pytest.raises(PhloConfigError, match="no such table"):
        group(FakeRuntimeContext(), frozenset(specs))
    assert len(ran) == 1


def test_a_test_of_a_source_is_a_check_of_the_first_model_that_reads_it(
    tmp_path, monkeypatch, transform_settings, fake_workspace
) -> None:
    staging, orders = fake_workspace.models
    again = replace(orders, name="analytics.again", sources=("raw.orders",))
    test = WorkspaceTest(id="s", name="src", targets=(), sources=("raw.orders",))
    workspace = replace(fake_workspace, models=(again, orders, staging), tests=(test,))
    monkeypatch.setattr(assets_module, "load_workspace", lambda *args, **kwargs: workspace)
    failure = {"message": "the test `src` of a source that it reads failed: 3 rows"}

    def answer(binary, args, **kwargs):
        models = [{"model": "analytics.stg_orders", "status": "blocked", "failure": failure}]
        tests = [{"test": "src", "status": "failed", "failure": {"message": "3 rows"}}]
        return {"status": "failed", "models": models, "tests": tests}, _invocation(1)

    monkeypatch.setattr(assets_module, "run_json", answer)
    specs = {spec.key: spec for spec in build_workspace_asset_specs(tmp_path, transform_settings)}
    assert {key: [c.name for c in spec.checks] for key, spec in specs.items()} == {
        "again": [],
        "orders": [],
        "stg_orders": ["src"],
    }
    # The engine runs it before the models, so they can be built together.
    assert specs["orders"].run.group is specs["stg_orders"].run.group
    check, built = specs["stg_orders"].run.fn(FakeRuntimeContext())
    assert not check.passed and "not_run" not in check.metadata
    assert built.metadata["error"] == failure["message"]


def test_an_ephemeral_model_has_nothing_to_build(
    tmp_path, monkeypatch, transform_settings, fake_workspace
) -> None:
    staging, orders = fake_workspace.models
    workspace = replace(
        fake_workspace, models=(replace(staging, materialization="ephemeral"), orders)
    )
    monkeypatch.setattr(assets_module, "load_workspace", lambda *args, **kwargs: workspace)
    monkeypatch.setattr(
        assets_module, "run_json", lambda *args, **kwargs: ({"status": "passed"}, _invocation())
    )
    specs = {spec.key: spec for spec in build_workspace_asset_specs(tmp_path, transform_settings)}
    [built] = specs["stg_orders"].run.fn(FakeRuntimeContext())
    assert (built.status, built.metadata["transform_status"]) == ("success", "inlined")


def test_a_run_that_fails_around_a_model_says_why(
    tmp_path, monkeypatch, transform_settings, fake_workspace
) -> None:
    def answer(binary, args, **kwargs):
        models = [{"model": "analytics.stg_orders", "status": "skipped"}]
        tests = [{"test": "elsewhere", "status": "failed", "failure": {"message": "9 rows"}}]
        return {"status": "failed", "models": models, "tests": tests}, _invocation(1)

    monkeypatch.setattr(assets_module, "run_json", answer)
    specs = {spec.key: spec for spec in build_workspace_asset_specs(tmp_path, transform_settings)}
    [built] = specs["stg_orders"].run.fn(FakeRuntimeContext())
    assert built.status == "failure"
    assert "elsewhere: 9 rows" in built.metadata["error"]
