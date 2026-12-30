"""dbt for projects whose SQL uses the ``ai_`` functions: ``python -m phlo_dbt.model_answers run``.

This is dbt's own command. It only adds one step: when dbt has rendered a model
and is about to run it, the calls in its SQL are replaced by what the model says.
The models that it reads are built by then, and the texts come over the connection
that dbt builds with, so a private copy or another target is read where it is.
The file in ``target/compiled`` keeps the calls as they were written.
"""

from __future__ import annotations

import os
import sys
from importlib.util import find_spec
from pathlib import Path
from typing import TYPE_CHECKING, Any

from phlo.ai_functions.in_models import ModelTexts, mentions_a_function
from phlo.config.env import resolve_project_root
from phlo.exceptions import PhloConfigError

if TYPE_CHECKING:
    from collections.abc import Sequence

# What dbt keeps as a query, so that it would run again for every reader.
_NOT_SAVED = frozenset({"view", "materialized_view"})
# The commands of dbt that build something. The others leave the calls as they are.
_BUILDS = frozenset({"build", "run", "test", "snapshot", "retry"})


def uses_ai_functions(project_dir: Path) -> bool:
    """Whether some SQL of the project, or of its packages, may use one of the functions."""
    skipped = {project_dir / "target", project_dir / "logs"}
    for folder, names, files in os.walk(project_dir):
        names[:] = [name for name in names if Path(folder, name) not in skipped]
        for name in files:
            if not name.endswith(".sql"):
                continue
            try:
                if mentions_a_function(Path(folder, name).read_text(encoding="utf-8")):
                    return True
            except (OSError, UnicodeDecodeError):
                continue
    return False


def dbt_command(executable: str, project_dir: Path) -> list[str]:
    """The start of a dbt command for ``project_dir``: dbt itself, or dbt with the answers."""
    if find_spec("dbt.compilation") is None or not uses_ai_functions(project_dir):
        return [executable]
    # -P: a file in the project's folder must not take the place of a Python module.
    return [sys.executable, "-P", "-m", "phlo_dbt.model_answers"]


def answers_environment() -> dict[str, str]:
    """What the command has to know from here: dbt runs in its own folder of the project."""
    return {"PHLO_PROJECT_PATH": str(resolve_project_root(None))}


def with_answers_in(compiler: type[Any]) -> None:
    """Make dbt's ``compiler`` put the answers into what it is about to run."""
    from dbt.flags import get_flags

    compile_node = compiler.compile_node

    def compile_with_answers(self: Any, node: Any, *args: Any, **kwargs: Any) -> Any:
        compiled = compile_node(self, node, *args, **kwargs)
        sql = getattr(compiled, "compiled_code", None)
        builds = get_flags().WHICH in _BUILDS
        if builds and sql and compiled.language == "sql" and mentions_a_function(sql):
            compiled.compiled_code = _answered(self.config, compiled, sql)
        return compiled

    compiler.compile_node = compile_with_answers


def _answered(config: Any, node: Any, sql: str) -> str:
    from dbt.adapters.factory import get_adapter
    from dbt_common.exceptions import DbtRuntimeError

    kind = node.get_materialization() if hasattr(node, "get_materialization") else ""
    # dbt renders an ephemeral model by itself too, and never runs that.
    if kind == "ephemeral":
        return sql
    if kind in _NOT_SAVED:
        raise DbtRuntimeError(
            f"{node.name} uses ai_ functions, and is a {kind.replace('_', ' ')}. "
            "It would have no answers for rows that come later. "
            "Build it as a table or incremental model instead",
            node=node,
        )
    adapter = get_adapter(config)

    def read(query: str, _dialect: str) -> tuple[Sequence[str], Sequence[Sequence[object]]]:
        _response, table = adapter.execute(query, fetch=True)
        return table.column_names, [tuple(row) for row in table.rows]

    texts = ModelTexts(resolve_project_root(None), read, say=_say)
    try:
        return texts.answered(node.name, sql, dialect=adapter.type())
    except PhloConfigError as exc:
        raise DbtRuntimeError(str(exc), node=node) from exc


def _say(words: str) -> None:
    from dbt_common.events.functions import fire_event
    from dbt_common.events.types import Note

    fire_event(Note(msg=words))


def main() -> None:
    """Run dbt with the arguments of this process."""
    from dbt.cli.main import cli
    from dbt.compilation import Compiler
    from phlo.application.discovery import discover_resources

    # One of these words can also be the name of a target. The compiler looks again.
    if _BUILDS.intersection(sys.argv[1:]):
        discover_resources()
        with_answers_in(Compiler)
    cli(prog_name="dbt")


if __name__ == "__main__":
    main()
