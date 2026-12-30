"""Models with the ``ai_`` functions: what is run, in which order, and with what in it."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pytest
from click.testing import CliRunner
from phlo.exceptions import PhloConfigError
from phlo.helpers.testing import FakeRuntimeContext

from phlo_transform import assets, cli_plugin, model_answers
from phlo_transform.assets import build_workspace_asset_specs
from phlo_transform.binary import Invocation
from phlo_transform.model_answers import answer_stages, only_day, reads_answers
from phlo_transform.settings import TransformSettings
from phlo_transform.workspace import TransformWorkspace, WorkspaceModel

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

TOPICS = """-- What a review is about.
-- @incremental partition=day
SELECT id, day, ai_classify(body, ['late', 'broken']) AS topic FROM shop.reviews
"""
SQL = {
    "shop.reviews": "SELECT * FROM raw.reviews",
    "shop.topics": TOPICS,
    "shop.counts": "SELECT topic, count(*) AS n FROM shop.topics GROUP BY topic",
}
READS = {"shop.reviews": (), "shop.topics": ("shop.reviews",), "shop.counts": ("shop.topics",)}


def _model(name: str, materialization: str = "table") -> WorkspaceModel:
    topics = name == "shop.topics"
    return WorkspaceModel(
        id=f"model://{name}",
        name=name,
        namespace="shop",
        materialization="incremental" if topics else materialization,
        target=name,
        version="1",
        path=f"transforms/{name}.sql",
        tags=(),
        depends_on=READS[name],
        sources=(),
        **(
            {"incremental_strategy": "partition", "incremental_columns": ("day",)} if topics else {}
        ),
    )


@pytest.fixture
def workspace(tmp_path: Path) -> TransformWorkspace:
    root = tmp_path / "project"
    (root / "transforms").mkdir(parents=True)
    (root / "phlo.toml").write_text("")
    for name, sql in SQL.items():
        (root / f"transforms/{name}.sql").write_text(sql)
    return TransformWorkspace(
        root, tmp_path / "phlo-transform", tuple(_model(name) for name in SQL), (), ()
    )


class _Texts:
    """Puts words in the place of the answers, and remembers which SQL it read."""

    asks = True

    def __init__(self, *_args: object, ask: bool = True, say: Any = None, **_more: object) -> None:
        self.asks = ask
        self.say = say or (lambda words: None)
        self.read: dict[str, str] = {}

    def answered(self, name: str, compiled: str, written: str, *, dialect: str) -> str:
        self.read[name] = compiled
        return f"SELECT 'answered' AS topic -- {len(written)}"


class _Engine:
    """Plans and runs what is selected, with what that needs and has not been built."""

    def __init__(self) -> None:
        self.built: set[str] = set()
        self.ran: list[list[str]] = []
        self.sql: list[str] = []
        self.fails = ""

    def __call__(self, _binary: Path, args: list[str], *, root: Path, **_more: object):
        command, *rest = [arg for arg in args if arg != "--json"]
        chosen = [rest[i + 1] for i, arg in enumerate(rest) if arg == "--select"] or list(SQL)
        names = [name for name in SQL if name in chosen or self._needed(name, chosen)]
        if command == "plan":
            models = [
                {
                    "id": name,
                    "membership": "selected" if name in chosen else "dependency",
                    "action": "build" if name in chosen or name not in self.built else "skip",
                    "compiled_sql": SQL[name].replace("shop.", "main."),
                }
                for name in names
            ]
            return _said({"models": models})
        if command != "run":
            return _said({})
        self.ran.append(rest)
        self.sql.append((root / "transforms/shop.topics.sql").read_text())
        done = [name for name in names if name in chosen or name not in self.built]
        self.built.update(done)
        report = {
            "status": "failed" if self.fails in done else "passed",
            "started_at": len(self.ran),
            "counts": {"passed": 0, "failed": 0, "skipped": 0},
            "models": [
                {
                    "model": name,
                    "status": ("failed" if name == self.fails else "passed")
                    if name in done
                    else "skipped",
                }
                for name in names
            ],
            "tests": [{"test": "shop.reviews.unique", "status": "passed"}],
            "events": [{"event": "run_started"}],
        }
        return _said(report, returncode=int(self.fails in done))

    @staticmethod
    def _needed(name: str, chosen: list[str]) -> bool:
        return any(name in READS[other] or name in _above(other) for other in chosen)


def _above(name: str) -> set[str]:
    return {*READS[name], *(above for parent in READS[name] for above in _above(parent))}


def _said(payload: dict[str, Any], returncode: int = 0) -> tuple[dict[str, Any], Invocation]:
    return payload, Invocation(("phlo-transform",), returncode, json.dumps(payload), "")


@pytest.fixture
def engine(monkeypatch: pytest.MonkeyPatch) -> _Engine:
    engine = _Engine()
    monkeypatch.setattr(model_answers, "run_json", engine)
    monkeypatch.setattr(assets, "run_json", engine)
    monkeypatch.setattr(assets, "ModelTexts", _Texts)
    monkeypatch.setattr(assets, "engine_reader", lambda *_args: None)
    return engine


def _run(workspace: TransformWorkspace, *names: str, **context: Any):
    models = {name.split(".")[1]: workspace.model(name) for name in names}
    return assets._run_models(
        workspace, models, TransformSettings(), FakeRuntimeContext(**context) if context else None
    )


def _selected(args: list[str]) -> list[str]:
    return [args[i + 1] for i, arg in enumerate(args) if arg == "--select"]


def test_what_a_model_reads_is_built_before_its_texts_are_read(workspace):
    assert answer_stages(workspace, SQL) == [["shop.reviews"], ["shop.counts", "shop.topics"]]
    assert answer_stages(workspace, ["shop.topics", "shop.counts"]) == [
        ["shop.counts", "shop.topics"]
    ]
    assert reads_answers(workspace, ["shop.counts"])
    assert not reads_answers(workspace, ["shop.reviews"])


def test_a_run_goes_in_parts_and_reports_as_one(workspace, engine, monkeypatch):
    monkeypatch.setenv("PHLO_TRANSFORM_ADAPTER", "duckdb")
    result = _run(workspace, *SQL)

    assert [_selected(args) for args in engine.ran] == [
        ["shop.reviews"],
        ["shop.counts", "shop.topics"],
    ]
    assert result.error is None
    assert set(result.outcomes) == {"reviews", "topics", "counts"}
    # The engine gets the answers, and still reads how to build the model.
    assert engine.sql[0] == TOPICS
    assert engine.sql[1].startswith("-- @incremental partition=day\nSELECT 'answered'")
    assert (workspace.root / "transforms/shop.topics.sql").read_text() == TOPICS


def test_a_part_that_fails_ends_the_run(workspace, engine, monkeypatch):
    monkeypatch.setenv("PHLO_TRANSFORM_ADAPTER", "duckdb")
    engine.fails = "shop.reviews"
    result = _run(workspace, *SQL)
    assert len(engine.ran) == 1
    assert "failed" in result.error


def test_a_model_after_it_gets_the_answers_too(workspace, engine, monkeypatch):
    """The engine compares the SQL of what a model reads with what it built before."""
    monkeypatch.setenv("PHLO_TRANSFORM_ADAPTER", "duckdb")
    _run(workspace, "shop.counts")
    # The parents were never built: the first of them comes first, and is not started again.
    assert [_selected(args) for args in engine.ran] == [["shop.reviews"], ["shop.counts"]]
    assert "answered" in engine.sql[1]


def test_only_what_was_asked_for_starts_again_from_nothing(workspace, engine):
    runs = model_answers.runs_with_answers(
        workspace,
        ["--select", "shop.topics", "--full-refresh", "--partition-key", "2026-12-01"],
        ["--adapter", "duckdb"],
        _Texts(),
        settings=TransformSettings(),
        environment={},
    )
    assert [args for _place, args in runs] == [
        ["--select", "shop.reviews", "--adapter", "duckdb"],
        [
            *("--full-refresh", "--partition-key", "2026-12-01"),
            *("--select", "shop.topics", "--adapter", "duckdb"),
        ],
    ]


def test_the_copy_shares_the_engines_memory_and_is_gone_after(workspace):
    planned = [{"id": "shop.topics", "action": "build", "compiled_sql": "SELECT 1"}]
    with model_answers.with_model_answers(workspace, planned, _Texts(), dialect="duckdb") as copy:
        assert copy.root != workspace.root
        (copy.root / ".phlo/state.db").write_text("built")
    assert not copy.root.exists()
    assert (workspace.root / ".phlo/state.db").read_text() == "built"


def test_a_view_that_only_names_a_function_is_no_problem(workspace):
    (workspace.root / "transforms/shop.counts.sql").write_text("SELECT 'ai_filter' AS note")
    assert not model_answers.uses_ai_functions(workspace, _model("shop.counts", "view"))


def test_a_model_that_is_not_saved_is_refused(workspace):
    (workspace.root / "transforms/shop.counts.sql").write_text("SELECT ai_filter(topic, 'Bad?')")
    models = tuple(_model(name, "view") for name in SQL)
    views = TransformWorkspace(workspace.root, workspace.binary, models, (), ())
    planned = [{"id": "shop.counts", "action": "build"}]
    with (
        pytest.raises(PhloConfigError, match="shop.counts uses ai_ functions, and is not saved"),
        model_answers.with_model_answers(views, planned, _Texts(), dialect="duckdb"),
    ):
        pass


@pytest.mark.parametrize(
    ("sql", "narrowed"),
    [
        ("SELECT id, d AS day FROM r", "WHERE CAST(d AS DATE) = CAST('2026-12-01' AS DATE)"),
        ("SELECT id, r.day FROM r WHERE id > 1", "id > 1 AND CAST(r.day AS DATE)"),
        # The day of these is only known after the rows are put together.
        ("SELECT max(d) AS day FROM r GROUP BY id", None),
        ("SELECT day, row_number() OVER (ORDER BY id) AS n FROM r", None),
        ("SELECT * FROM r", None),
        ("SELECT id, day FROM r LIMIT 5", None),
    ],
)
def test_a_run_for_one_day_only_reads_the_texts_of_that_day(sql, narrowed):
    done = only_day(sql, "day", "2026-12-01", "duckdb")
    assert (narrowed in done) if narrowed else (done == sql)


def test_assets_wait_for_what_their_texts_come_from(workspace, monkeypatch):
    monkeypatch.setattr(assets, "load_workspace", lambda *_args, **_kwargs: workspace)
    specs = {spec.key: spec for spec in build_workspace_asset_specs(workspace, TransformSettings())}
    groups = {key: spec.run.group.name for key, spec in specs.items()}
    assert groups["reviews"] != groups["topics"]
    assert groups["topics"] == groups["counts"] or specs["topics"].partitions


def _command(
    workspace: TransformWorkspace, engine: _Engine, monkeypatch: pytest.MonkeyPatch
) -> Callable[..., Any]:
    def run_cli(binary, args, *, settings, root, extra_args=None, environment=None):
        return engine(binary, args, root=root)[1]

    monkeypatch.chdir(workspace.root)
    monkeypatch.setattr(cli_plugin, "_require_workspace", lambda _settings: workspace)
    monkeypatch.setattr(cli_plugin, "run_cli", run_cli)
    monkeypatch.setattr(cli_plugin, "ModelTexts", _Texts)
    monkeypatch.setattr(cli_plugin, "engine_reader", lambda **_kwargs: None)
    return lambda *args: CliRunner().invoke(
        cli_plugin.transform_group, [*args, "--adapter", "duckdb"]
    )


def test_the_run_command_gives_one_report(workspace, engine, monkeypatch):
    done = _command(workspace, engine, monkeypatch)("run", "--json")
    assert done.exit_code == 0, done.output
    report = json.loads(done.stdout)
    assert {item["model"]: item["status"] for item in report["models"]} == dict.fromkeys(
        SQL, "passed"
    )
    assert report["counts"] == {"passed": 4, "failed": 0, "skipped": 0}
    assert report["started_at"] == 1
    assert len(report["events"]) == len(engine.ran) == 2


def test_the_plan_command_builds_nothing_and_says_what_it_cannot_count(
    workspace, engine, monkeypatch
):
    done = _command(workspace, engine, monkeypatch)("plan")
    assert done.exit_code == 0, done.output
    assert "shop.topics: phlo counts the new texts after it builds shop.reviews." in done.output
    assert engine.ran == []
