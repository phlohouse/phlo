"""A dbt build on a private copy cannot write the live tables."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest
import yaml
from phlo.exceptions import PhloConfigError

import phlo_dbt.runtime_config as runtime_config
from phlo_dbt.build_history import build_history_store
from phlo_dbt.private_runs import live_writes, model_unique_key, refuse_live_writes
from phlo_dbt.runtime_config import resolve_dbt_runtime_config, run_dbt_profile
from phlo_dbt.seeds import seed_record_key

if TYPE_CHECKING:
    from pathlib import Path

REF = "try-orders-1-20261222120000"
COPY = f"iceberg_{REF}"


def _node(name: str = "orders", kind: str = "model", **config: Any) -> dict[str, Any]:
    return {"resource_type": kind, "name": name, "config": config}


def _found(*nodes: dict[str, Any], copy: str = COPY) -> list[str]:
    return live_writes(nodes, live_catalog="iceberg", run_catalog=copy)


def test_a_model_or_hook_that_names_the_live_catalog_is_found() -> None:
    assert _found(_node(database="iceberg")) == ["model orders sets database: iceberg"]
    for sql in (
        "insert into iceberg.audit.log values (1)",
        'delete from "iceberg"."raw"."orders"',
    ):
        (hook,) = _found(_node(**{"post-hook": [{"sql": sql}]}))
        assert "names the live catalogue" in hook
        operation = {**_node("start", "operation"), "raw_code": sql}
        assert len(_found(operation)) == 1


def test_what_follows_the_profile_is_allowed() -> None:
    assert not _found(
        _node(),
        _node(database=COPY),
        _node(**{"pre-hook": "grant select on {{ this }} to analyst"}),
        _node(**{"post-hook": f'analyze "{COPY}".raw.orders'}),
        _node(**{"post-hook": "select 1 from my_iceberg.raw.x"}),
    )


def test_a_copy_under_the_live_name_needs_no_check_of_hooks() -> None:
    """An engine that attaches only the copy serves it under the live catalogue's name."""
    hook = _node(**{"post-hook": "analyze iceberg.raw.orders"}, database="iceberg")
    assert not _found(hook, copy="iceberg")


def _test(name: str, uid: str = "model.shop.orders", where: str | None = None, **kwargs: Any):
    return {
        "attached_node": uid,
        "test_metadata": {"name": name, "kwargs": kwargs},
        "config": {"where": where},
    }


@pytest.mark.parametrize(
    ("config", "tests", "expected"),
    [
        ({"unique_key": "id"}, [], ["id"]),
        ({"unique_key": ["day", "country"]}, [], ["day", "country"]),
        ({"unique_key": "day, country"}, [], ["day", "country"]),
        ({}, [_test("not_null", column_name="id"), _test("unique", column_name="id")], ["id"]),
        (
            {},
            [_test("unique_combination_of_columns", combination_of_columns=["a", "b"])],
            ["a", "b"],
        ),
        ({}, [_test("unique", column_name="id", where="day > 1")], []),
        ({}, [_test("unique", uid="model.shop.other", column_name="id")], []),
        ({}, [], []),
    ],
)
def test_the_key_of_a_model(config: dict, tests: list, expected: list[str]) -> None:
    nodes = {str(index): test for index, test in enumerate(tests)}
    assert model_unique_key("model.shop.orders", {"config": config}, nodes) == expected


def _runtime(ref: str = REF) -> Any:
    return SimpleNamespace(
        run_id="r", partition_key=None, tags={"phlo/ref": ref}, resources={}, logger=None
    )


@pytest.fixture(autouse=True)
def _fresh_settings() -> Any:
    yield
    runtime_config.get_dbt_settings.cache_clear()


class _Engine:
    """Makes a catalogue per ref, as an engine that declares the capability does."""

    def provision_ref_query_catalog(self, ref: str) -> str:
        return f"iceberg_{ref}"

    def drop_ref_query_catalog(self, ref: str) -> None: ...


def _select(monkeypatch: pytest.MonkeyPatch, provider: Any, name: str = "trino") -> None:
    resolution = SimpleNamespace(name=name, provider=provider, support=None)
    monkeypatch.setattr(runtime_config, "resolve_capability", lambda *_, **__: resolution)


def test_a_private_build_gets_a_profile_of_its_own(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _select(monkeypatch, _Engine())
    shared = tmp_path / "profiles"
    live = runtime_config.ensure_dbt_profile(shared, runtime=_runtime("main"))
    before = (shared / "profiles.yml").read_text()

    directory = run_dbt_profile(shared, tmp_path / "run", runtime=_runtime())

    (profile,) = yaml.safe_load((directory / "profiles.yml").read_text()).values()
    assert [output["catalog"] for output in profile["outputs"].values()] == [COPY]
    assert (shared / "profiles.yml").read_text() == before
    assert COPY not in before and live is not None


def test_a_private_build_needs_an_engine_that_makes_its_catalog(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _select(monkeypatch, object())
    with pytest.raises(PhloConfigError, match="cannot build dbt models on a private copy"):
        resolve_dbt_runtime_config(_runtime())
    _select(monkeypatch, _Engine(), name="other")
    monkeypatch.setenv("DBT_QUERY_ENGINE_TYPE", "trino")
    runtime_config.get_dbt_settings.cache_clear()
    with pytest.raises(PhloConfigError, match="dbt runs on 'trino'.*'other'"):
        resolve_dbt_runtime_config(_runtime())


def test_a_profile_for_another_warehouse_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _select(monkeypatch, _Engine())
    shared = tmp_path / "profiles"
    shared.mkdir()
    own = {"phlo": {"target": "dev", "outputs": {"dev": {"type": "snowflake", "account": "a"}}}}
    (shared / "profiles.yml").write_text(yaml.safe_dump(own))
    with pytest.raises(PhloConfigError, match="own profile for another engine"):
        run_dbt_profile(shared, tmp_path / "run", runtime=_runtime())


def test_a_private_build_leaves_no_mark_on_the_live_tables() -> None:
    assert seed_record_key(_runtime(), "dev") is None
    assert build_history_store(_runtime()) is None


LIVE_TARGET = "{{ config(database=target.database, post_hook='analyze ' ~ this) }} select 1 as id"
LIVE_NAME = "{{ config(database='iceberg') }} select 1 as id"


@pytest.fixture
def project(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    _select(monkeypatch, _Engine())
    (tmp_path / "models").mkdir()
    (tmp_path / "dbt_project.yml").write_text(
        yaml.safe_dump({"name": "shop", "version": "1.0.0", "profile": "phlo"})
    )
    (tmp_path / "models" / "follows.sql").write_text(LIVE_TARGET)
    (tmp_path / "models" / "fixed.sql").write_text(LIVE_NAME)
    return tmp_path


def test_a_config_that_follows_the_target_is_judged_as_this_build_renders_it(
    project: Path,
) -> None:
    # A live manifest holds the live catalog name for both models, even though
    # `follows` uses `target.database` and only `fixed` hardcodes `'iceberg'`.
    manifest = {
        "nodes": {
            "model.shop.follows": _node("follows", database="iceberg"),
            "model.shop.fixed": _node("fixed", database="iceberg"),
        }
    }
    target_manifest = project / "target" / "manifest.json"
    target_manifest.parent.mkdir(parents=True)
    target_manifest.write_text(json.dumps(manifest))
    before = target_manifest.read_text()

    with pytest.raises(PhloConfigError) as exc_info:
        refuse_live_writes(
            _runtime(),
            manifest,
            ["model.shop.follows", "model.shop.fixed"],
            project_dir=project,
            profiles_dir=project,
        )

    message = str(exc_info.value)
    assert "model fixed sets database: iceberg" in message
    assert "model follows" not in message
    assert target_manifest.read_text() == before


def test_unparseable_private_build_falls_back_to_live_manifest(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import subprocess

    import phlo_dbt.private_runs as private_runs

    manifest = {"nodes": {"model.shop.follows": _node("follows", database="iceberg")}}
    monkeypatch.setattr(
        private_runs.subprocess,
        "run",
        lambda cmd, **kwargs: subprocess.CompletedProcess(
            cmd, returncode=1, stdout="", stderr="parse error"
        ),
    )
    with pytest.raises(PhloConfigError, match="model follows sets database: iceberg"):
        refuse_live_writes(
            _runtime(), manifest, ["model.shop.follows"], project_dir=project, profiles_dir=project
        )


def test_live_writes_property_never_flags_run_catalog() -> None:
    from hypothesis import given
    from hypothesis import strategies as st

    ident = st.text(alphabet="abcdefghijklmnopqrstuvwxyz_", min_size=1, max_size=12)

    @given(live=ident, suffix=ident, model=ident)
    def check(live: str, suffix: str, model: str) -> None:
        copy = f"{live}_{suffix}"
        # Setting database to the run copy is always allowed.
        assert not live_writes([_node(model, database=copy)], live_catalog=live, run_catalog=copy)
        # Setting database to the live catalog when copy differs is always flagged.
        flagged = live_writes([_node(model, database=live)], live_catalog=live, run_catalog=copy)
        assert flagged == [f"model {model} sets database: {live}"]

    check()
