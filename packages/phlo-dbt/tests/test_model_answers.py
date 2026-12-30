"""The ``ai_`` functions in dbt models, built by the real dbt with a stand-in for the model."""

from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING

import duckdb
import pytest
import yaml
from click.testing import CliRunner

from phlo_dbt.model_answers import (
    answers_environment,
    dbt_command,
    uses_ai_functions,
    with_answers_in,
)
from phlo_dbt.transformer import DbtTransformer

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

pytest.importorskip("dbt.adapters.duckdb")

ORDERS = """
select * from (values (1, 'came late', 1), (2, 'in pieces', 1), (3, 'late again', 2)) t(id, body, day)
"""
TOPICS = """
{{ config(materialized='incremental', unique_key='id') }}
select id, day, ai_classify(body, ['late', 'broken']) as topic
from {{ ref('orders') }} where day <= {{ var('until') }}
{% if is_incremental() %} and day > (select max(day) from {{ this }}) {% endif %}
"""
LABELLED = """
{{ config(materialized='ephemeral') }}
select id, ai_classify(body, ['late', 'broken']) as topic from {{ ref('orders') }}
"""


class _Asked(ThreadingHTTPServer):
    texts: list[str]


class _Model(BaseHTTPRequestHandler):
    """A server that speaks OpenAI's chat completions and says "late" for a text with that word."""

    server: _Asked

    def do_POST(self) -> None:
        question = json.loads(self.rfile.read(int(self.headers["content-length"])))
        text = question["messages"][-1]["content"]
        self.server.texts.append(text)
        said = json.dumps({"answer": "late" if "late" in text else "broken"})
        if question.get("stream"):
            chunk = {"choices": [{"index": 0, "delta": {"content": said}, "finish_reason": None}]}
            end = {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}
            body = f"data: {json.dumps(chunk)}\n\ndata: {json.dumps(end)}\n\ndata: [DONE]\n\n"
            kind = "text/event-stream"
        else:
            message = {"role": "assistant", "content": said}
            body = json.dumps({"choices": [{"message": message, "finish_reason": "stop"}]})
            kind = "application/json"
        self.send_response(200)
        self.send_header("content-type", kind)
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, format: str, *args: object) -> None:
        """Not in the output of the tests."""


@pytest.fixture
def server() -> Iterator[_Asked]:
    found = _Asked(("127.0.0.1", 0), _Model)
    found.texts = []
    thread = threading.Thread(target=found.serve_forever, kwargs={"poll_interval": 0.01})
    thread.start()
    yield found
    found.shutdown()
    found.server_close()
    thread.join()


@pytest.fixture
def project(tmp_path: Path, server: _Asked, monkeypatch: pytest.MonkeyPatch) -> Path:
    from dbt.compilation import Compiler
    from phlo.capabilities.registry import clear_capabilities
    from phlo.model_providers.defaults import register_default_model_providers

    # dbt's own compiler and adapter, in this process: a fresh one for every build takes
    # seconds. The test of the assets runs ``python -m phlo_dbt.model_answers`` itself.
    monkeypatch.setattr(Compiler, "compile_node", Compiler.compile_node)
    with_answers_in(Compiler)
    # Only the HTTP model provider is needed, not discovery of every installed service.
    clear_capabilities("model_provider")
    register_default_model_providers()
    # dbt's locks would otherwise start a helper process that outlives the test.
    monkeypatch.setattr("multiprocessing.synchronize.Lock", lambda **_: threading.Lock())
    monkeypatch.setattr("multiprocessing.synchronize.RLock", lambda **_: threading.RLock())
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    address = f"http://127.0.0.1:{server.server_port}/v1"
    settings = {"enabled": True, "address": address, "model": "m"}
    (tmp_path / "phlo.yaml").write_text(yaml.safe_dump({"name": "t", "assistant": settings}))
    dbt = tmp_path / "dbt"
    (dbt / "models").mkdir(parents=True)
    (dbt / "dbt_project.yml").write_text(
        yaml.safe_dump(
            {
                "name": "shop",
                "version": "1.0",
                "profile": "shop",
                "models": {"+materialized": "table"},
                "vars": {"until": 1},
            }
        )
    )
    target = {"type": "duckdb", "path": str(tmp_path / "lake.duckdb")}
    (dbt / "profiles.yml").write_text(
        yaml.safe_dump({"shop": {"target": "dev", "outputs": {"dev": target}}})
    )
    for name, sql in (("orders", ORDERS), ("topics", TOPICS)):
        (dbt / "models" / f"{name}.sql").write_text(sql)
    return dbt


def _run(project: Path, *args: str, command: str = "run") -> str:
    from dbt.adapters.duckdb.connections import DuckDBConnectionManager
    from dbt.cli.main import cli
    from dbt_common.events.event_manager_client import cleanup_event_logger

    where = ["--project-dir", str(project), "--profiles-dir", str(project)]
    try:
        # No log file: dbt would leave it open.
        done = CliRunner().invoke(
            cli,
            ["--log-level-file", "none", command, *where, *args],
            env={"DO_NOT_TRACK": "1"},
        )
    finally:
        DuckDBConnectionManager.close_all_connections()
        cleanup_event_logger()
    return f"{done.exit_code}\n{done.output}"


def _topics(project: Path) -> list[tuple[object, ...]]:
    with duckdb.connect(str(project.parent / "lake.duckdb"), read_only=True) as lake:
        return lake.execute("SELECT * FROM topics ORDER BY id").fetchall()


def test_a_run_builds_what_the_model_reads_first_and_asks_about_new_rows(project, server):
    assert (said := _run(project)).startswith("0\n"), said
    assert _topics(project) == [(1, 1, "late"), (2, 1, "broken")]
    assert "topics: The model has read 0 of 2 texts" in said
    server.texts.clear()

    assert (said := _run(project, "--vars", "{until: 2}")).startswith("0\n"), said
    assert _topics(project)[-1] == (3, 2, "late")
    assert server.texts == ["late again"]
    # The file that people read has the SQL as it was written.
    compiled = (project / "target/compiled/shop/models/topics.sql").read_text()
    assert "ai_classify" in compiled
    assert "phlo_answers" not in compiled


def test_a_view_is_refused_and_says_why(project, server):
    path = project / "models" / "topics.sql"
    path.write_text(TOPICS.replace("'incremental', unique_key='id'", "'view'"))
    said = _run(project)
    assert said.startswith("1\n")
    assert "topics uses ai_ functions, and is a view" in said
    assert server.texts == []


def test_a_view_that_only_names_a_function_is_built(project, server):
    (project / "models" / "notes.sql").write_text(
        "{{ config(materialized='view') }} select 'ai_classify(x)' as note -- not ai_filter(y)"
    )
    assert (said := _run(project)).startswith("0\n"), said


def test_a_command_that_builds_nothing_asks_nothing(project, server):
    said = _run(project, "--select", "test", "orders", "topics", command="compile")
    assert said.startswith("0\n"), said
    assert server.texts == []


def test_an_ephemeral_model_gets_its_answers_where_it_is_read(project, server):
    (project / "models" / "labelled.sql").write_text(LABELLED)
    (project / "models" / "topics.sql").write_text("select id, topic from {{ ref('labelled') }}")
    assert (said := _run(project)).startswith("0\n"), said
    assert _topics(project) == [(1, "late"), (2, "broken"), (3, "late")]


def test_only_projects_with_the_functions_get_another_command(project):
    assert uses_ai_functions(project)
    assert dbt_command("dbt", project)[0] == sys.executable
    (project / "models" / "topics.sql").write_text("select 1 as id")
    copy = project / "target" / "compiled"
    copy.mkdir(parents=True)
    (copy / "topics.sql").write_text(TOPICS)
    assert not uses_ai_functions(project)
    assert dbt_command("dbt", project) == ["dbt"]


def test_assets_are_built_the_same_way(project, server, monkeypatch):
    monkeypatch.setattr("phlo_dbt.transformer.ensure_dbt_profile", lambda *_a, **_k: None)
    transformer = DbtTransformer(
        context=None, logger=_Quiet(), project_dir=project, profiles_dir=project
    )
    done = transformer.run_transform(parameters={"select": ["orders", "topics"]})
    assert done.status == "success", done.error
    assert _topics(project) == [(1, 1, "late"), (2, 1, "broken")]


class _Quiet:
    def __getattr__(self, _name: str):
        return lambda *_args, **_kwargs: None


def test_dbt_is_told_which_project_it_works_for(project):
    assert answers_environment() == {"PHLO_PROJECT_PATH": str(project.parent)}
