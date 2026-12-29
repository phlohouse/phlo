"""Models on a private copy (``phlo try``): the copy's tables, and an engine memory of their own."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from phlo.capabilities.asset_roles import supports_private_run, unique_key
from phlo.capabilities.interfaces import EngineSession
from phlo.exceptions import PhloConfigError
from phlo.helpers.testing import FakeRuntimeContext

from phlo_transform import assets as assets_module
from phlo_transform import private_runs
from phlo_transform.assets import adapter_invocation, build_workspace_asset_specs
from phlo_transform.binary import Invocation
from phlo_transform.settings import TransformSettings
from phlo_transform.workspace import TransformWorkspace, WorkspaceModel

REF = "try-orders-1-20261222120000"
ON_COPY = FakeRuntimeContext(tags={"phlo/ref": REF})


def _model(name: str = "shop.orders", **values: Any) -> WorkspaceModel:
    return WorkspaceModel(
        id=f"model://{name}",
        name=name,
        namespace="shop",
        materialization="table",
        target=name,
        version="1",
        path=f"transforms/{name}.sql",
        tags=(),
        depends_on=(),
        sources=(),
        **values,
    )


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TransformWorkspace:
    """A workspace at a project's root, whose engine has built something before."""
    monkeypatch.delenv(private_runs.STATE_VARIABLE, raising=False)
    monkeypatch.setattr(private_runs, "_workspaces", {})
    root = tmp_path / "project"
    for name in (
        "phlo.toml",
        "transforms/shop/orders.sql",
        "tests/orders_exist.sql",
        "seeds/countries.csv",
        "data/huge.csv",
        "node_modules/x/package.sql",
        "env/lib/other.sql",
        "env/pyvenv.cfg",
        ".phlo/transform/run.json",
    ):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(name, encoding="utf-8")
    _remember(root / ".phlo/transform/state.db", "live")
    return TransformWorkspace(root, Path("phlo-transform"), (_model(),), (), ())


def _remember(database: Path, run: str) -> None:
    with closing(sqlite3.connect(database)) as state, state:
        state.execute("create table if not exists runs (id text)")
        state.execute("insert into runs values (?)", (run,))


def _runs(database: Path) -> list[str]:
    with closing(sqlite3.connect(database)) as state:
        return [row[0] for row in state.execute("select id from runs")]


class _Engine:
    """A query engine that keeps a catalogue per private copy."""

    def __init__(self, dialect: str) -> None:
        self.dialect = dialect

    def engine_session(self, *, read_only: bool = False, ref: str | None = None) -> EngineSession:
        where = ref or "live"
        if self.dialect == "duckdb":
            return EngineSession(
                dialect="duckdb", catalog="lake", setup_sql=(f"ATTACH '{where}' AS lake",)
            )
        return EngineSession(dialect="trino", endpoint="http://t:8080", catalog=f"iceberg_{where}")

    def provision_ref_query_catalog(self, ref: str) -> str:
        return f"iceberg_{ref}"

    def drop_ref_query_catalog(self, ref: str) -> None:
        """Part of the catalogue protocol."""


def _use(monkeypatch: pytest.MonkeyPatch, provider: object, name: str = "engine") -> None:
    from types import SimpleNamespace

    for variable in ("PHLO_TRANSFORM_ADAPTER", "PHLO_TRANSFORM_DUCKDB_PATH"):
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setattr(
        assets_module,
        "_query_engine_resolution",
        lambda runtime, discover=False: SimpleNamespace(name=name, provider=provider),
    )


def test_an_in_process_engine_attaches_only_the_copy(monkeypatch: pytest.MonkeyPatch) -> None:
    _use(monkeypatch, _Engine("duckdb"))

    _args, environment = adapter_invocation(ON_COPY, TransformSettings())

    assert environment["PHLO_TRANSFORM_DUCKDB_SETUP"] == f"ATTACH '{REF}' AS lake;"


def test_a_service_engine_gets_the_copys_catalog_and_the_live_memory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _use(monkeypatch, _Engine("trino"))

    args, _environment = adapter_invocation(
        ON_COPY, TransformSettings(PHLO_TRANSFORM_TRINO_CATALOG="iceberg")
    )

    assert args[args.index("--catalog") + 1] == f"iceberg_{REF}"
    # Naming an environment would make every incremental model start again from nothing.
    assert "--environment" not in args


@pytest.mark.parametrize(
    ("provider", "settings", "reason"),
    [
        (_Engine("duckdb"), {"PHLO_TRANSFORM_DUCKDB_PATH": "own.duckdb"}, "database of its own"),
        (_Engine("trino"), {"PHLO_TRANSFORM_ADAPTER": "duckdb"}, "not the project's query engine"),
        (_Engine("trino"), {"PHLO_TRANSFORM_TRINO_ENDPOINT": "http://other:8080"}, "other than"),
    ],
)
def test_models_that_would_not_be_on_the_copy_are_refused(
    monkeypatch: pytest.MonkeyPatch, provider: object, settings: dict[str, str], reason: str
) -> None:
    _use(monkeypatch, provider)
    with pytest.raises(PhloConfigError, match=reason):
        adapter_invocation(ON_COPY, TransformSettings(**settings))


def test_a_private_run_works_in_a_copy_of_the_workspace(workspace: TransformWorkspace) -> None:
    copy = private_runs.isolated_workspace(workspace, REF, workspace.models, TransformSettings())

    files = {
        path.relative_to(copy.root).as_posix() for path in copy.root.rglob("*") if path.is_file()
    }
    assert files == {
        "phlo.toml",
        "transforms/shop/orders.sql",
        "tests/orders_exist.sql",
        "seeds/countries.csv",
        ".phlo/transform/state.db",
    }
    state = Path(private_runs.state_environment(copy)[private_runs.STATE_VARIABLE])
    _remember(state, "try")
    assert _runs(state) == ["live", "try"]
    assert _runs(workspace.root / ".phlo/transform/state.db") == ["live"]
    # The next step of the same run sees what this one built; another try does not.
    assert (
        private_runs.isolated_workspace(workspace, REF, (), TransformSettings()).root == copy.root
    )
    other = private_runs.isolated_workspace(
        workspace, REF.replace("-1-", "-2-"), (), TransformSettings()
    )
    assert _runs(other.root / ".phlo/transform/state.db") == ["live"]


def test_a_folder_of_links_to_the_project_is_copied_as_the_project(
    workspace: TransformWorkspace, tmp_path: Path
) -> None:
    """``phlo try run --change`` works in such a folder. Without ``phlo.toml`` tables became views."""
    linked = tmp_path / "linked"
    linked.mkdir()
    for entry in workspace.root.iterdir():
        (linked / entry.name).symlink_to(entry)
    (linked / "back").symlink_to(linked)

    copy = private_runs.isolated_workspace(
        replace(workspace, root=linked), f"{REF}-linked", (), TransformSettings()
    )

    assert (copy.root / "phlo.toml").is_file()
    assert (copy.root / "transforms/shop/orders.sql").is_file()
    assert (copy.root / "seeds/countries.csv").is_file()
    assert not (copy.root / "back").exists()


def test_state_kept_elsewhere_is_copied_from_there(
    workspace: TransformWorkspace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _remember(tmp_path / "elsewhere.db", "shared")
    monkeypatch.setenv(private_runs.STATE_VARIABLE, str(tmp_path / "elsewhere.db"))

    copy = private_runs.isolated_workspace(workspace, REF, workspace.models, TransformSettings())

    assert _runs(copy.root / ".phlo/transform/state.db") == ["shared"]


def test_state_in_postgres_stops_only_incremental_models(
    workspace: TransformWorkspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(private_runs.STATE_VARIABLE, "postgresql://me:hunter2@db/state")

    copy = private_runs.isolated_workspace(workspace, REF, workspace.models, TransformSettings())
    assert not (copy.root / ".phlo/transform/state.db").exists()
    with pytest.raises(PhloConfigError, match="shop.log would be rebuilt whole") as refused:
        private_runs.isolated_workspace(
            workspace, REF, [_model("shop.log", incremental_strategy="append")], TransformSettings()
        )
    assert "hunter2" not in str(refused.value)


def test_the_engine_is_run_in_the_copy_with_its_memory(
    workspace: TransformWorkspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use(monkeypatch, _Engine("duckdb"))
    workspace = replace(workspace, models=(_model(key=("id",)),))
    monkeypatch.setattr(assets_module, "load_workspace", lambda *_args, **_kwargs: workspace)
    calls: list[tuple[Path, dict[str, str]]] = []

    def run_json(_binary, args, *, settings, root, environment=None):
        if args[0] == "run":
            calls.append((root, dict(environment)))
        report = {"status": "passed", "models": [{"model": "shop.orders", "status": "passed"}]}
        return report, Invocation(command=(), returncode=0, stdout="", stderr="")

    monkeypatch.setattr(assets_module, "run_json", run_json)
    [spec] = build_workspace_asset_specs(workspace.root, TransformSettings())

    assert supports_private_run(spec)
    assert unique_key(spec) == ["id"]
    for runtime in (ON_COPY, FakeRuntimeContext()):
        spec.run.fn(runtime)

    (on_copy, copy_environment), (live, live_environment) = calls
    assert on_copy != workspace.root
    assert copy_environment[private_runs.STATE_VARIABLE].startswith(str(on_copy))
    assert live == workspace.root
    assert private_runs.STATE_VARIABLE not in live_environment


def test_a_private_run_has_every_settings_file(workspace: TransformWorkspace) -> None:
    files = {
        "phlo.toml": 'include = ["target/settings.toml"]\n',
        "target/settings.toml": '[transform]\ndefault_schema = "shop"\n',
        "contracts/orders.toml": "[model.orders.contract]\nenforced = true\n",
    }
    for name, text in files.items():
        (workspace.root / name).parent.mkdir(exist_ok=True)
        (workspace.root / name).write_text(text, encoding="utf-8")

    copy = private_runs.isolated_workspace(workspace, REF, workspace.models, TransformSettings())

    assert {name: (copy.root / name).read_text() for name in files} == files
