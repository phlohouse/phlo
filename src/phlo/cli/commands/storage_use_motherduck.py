"""``phlo storage use motherduck``: keep the lakehouse's catalogue in MotherDuck, or here again.

The files of the tables stay where they are. What writes tables stops while the catalogue is
copied and every table is read through the copy. Only then do the settings change, so a move
that fails leaves the project as it was.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

import click

from phlo.capabilities.interfaces import (
    CatalogueMove,
    CatalogueMoveError,
    HostedCatalogue,
    MovableCatalogueStore,
)
from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.commands.storage_use import (
    refuse_set_elsewhere,
    table_store,
    writers_stopped,
)
from phlo.cli.contract import PhloCommand
from phlo.cli.output import (
    confirm_action,
    json_option,
    progress_on_stderr,
    prompt_value,
    report,
    user_error,
)
from phlo.logging import get_logger

if TYPE_CHECKING:
    from collections.abc import Mapping

logger = get_logger(__name__)


def _moves(kwargs: Mapping[str, Any]) -> bool:
    return not kwargs.get("check")


@click.command("motherduck", cls=PhloCommand)
@click.option("--database", help="The database's name there. The project's name when left out.")
@click.option(
    "--keep-keys",
    is_flag=True,
    help="Do not give MotherDuck the bucket's keys. It then cannot read the tables itself.",
)
@click.option("--back", is_flag=True, help="Bring the catalogue back into the project.")
@click.option(
    "--stdin", "from_stdin", is_flag=True, help="Read the access token from standard input."
)
@click.option("--check", is_flag=True, help="Try MotherDuck, and move nothing.")
@click.option("--yes", is_flag=True, help="Move the catalogue without asking.")
@json_option
@require_mutation_authorization("storage.use", when=_moves)
def use_motherduck(
    database: str | None,
    keep_keys: bool,
    back: bool,
    from_stdin: bool,
    check: bool,
    yes: bool,
    output_json: bool,
) -> None:
    """Keep the lakehouse's catalogue in MotherDuck.

    The catalogue says which tables there are and which files belong to them. In
    MotherDuck, other computers and people can open the lakehouse, and its tables show there.
    DuckDB still works on this computer, and the files stay in your bucket.

    \b
    1. The files must be in a bucket first: phlo storage use r2
    2. Make an access token with read and write access in MotherDuck, under
       Settings > Access tokens.

    Run it again to give phlo a new token, or MotherDuck new keys of the bucket.

    Examples:
        phlo storage use motherduck
        phlo storage use motherduck --database shop --check
        phlo storage use motherduck --back
    """
    if back:
        if database or keep_keys or from_stdin:
            raise user_error("--back takes no --database, --keep-keys or --stdin")
        to = None
    else:
        token = (
            sys.stdin.readline().strip()
            if from_stdin
            else prompt_value(
                "MotherDuck access token", how="--stdin", action="use MotherDuck", hide_input=True
            ).strip()
        )
        if not token:
            raise user_error("no access token was given")
        home = movable_catalogue().catalogue_home()
        chosen = database or (home.database if home else _own_name())
        to = HostedCatalogue("motherduck", chosen, token, share_files=not keep_keys)
    _move(to, check=check, yes=yes, output_json=output_json)


def _own_name() -> str:
    from phlo.cli.infrastructure.utils import get_project_name

    name = re.sub(r"[^a-z0-9]+", "_", get_project_name().lower()).strip("_")
    return name if name[:1].isalpha() else f"lake_{name}".rstrip("_")


def movable_catalogue() -> MovableCatalogueStore:
    """The project's table store; an error when no service can keep its catalogue."""
    name, provider = table_store()
    if not isinstance(provider, MovableCatalogueStore):
        raise user_error(
            f"the {name} table store cannot keep its catalogue in MotherDuck",
            details=["It works for a puddle or a pond, whose tables are in DuckLake."],
            reason_code="catalogue_cannot_move",
        )
    return provider


def _what_goes(to: HostedCatalogue | None, move: CatalogueMove) -> str:
    if to is None:
        return (
            f"The catalogue goes from {move.source} to {move.target}, and MotherDuck loses the "
            "bucket's keys. The files of the tables stay where they are."
        )
    if move.source == move.target:
        gets = "gets the bucket's keys again" if to.share_files else "gets no keys of the bucket"
        return f"phlo uses the new token for {move.target}, and MotherDuck {gets}."
    gets = "the names, columns and history of the tables"
    if to.share_files:
        gets += ", and the bucket's keys, so that it can read them"
    return (
        f"The catalogue goes from {move.source} to {move.target}. MotherDuck gets {gets}. "
        "The files stay where they are. Queries take some seconds longer from then on, and "
        "loads of small tables several times as long."
    )


def _move(to: HostedCatalogue | None, *, check: bool, yes: bool, output_json: bool) -> None:
    from phlo.backup.errors import BackupError
    from phlo.backup.stack import StackError
    from phlo.exceptions import PhloConfigError

    root = Path.cwd()
    with progress_on_stderr(output_json):
        try:
            move = movable_catalogue().plan_catalogue_move(to)
            refuse_set_elsewhere(root, move)
            click.echo(f"Trying {move.target}")
            move.check()
            facts: dict[str, Any] = {"from": move.source, "to": move.target}
            if check:
                said = f"{move.target} works. Nothing was moved."
            else:
                click.echo(f"{_what_goes(to, move)} What writes tables stops meanwhile.")
                confirm_action("Go on?", yes=yes, abort=True)
                facts["tables"] = _carry_out(root, move)
                there = "is still" if move.source == move.target else "is now"
                said = f"The catalogue {there} in {move.target}: {facts['tables']} tables read."
                if move.source != move.target:
                    said += (
                        f" What was in {move.source} is still there, and nothing uses it any more."
                    )
        except (CatalogueMoveError, BackupError, StackError, TimeoutError) as exc:
            raise user_error(
                f"{exc}.\nNothing changed: the tables use the catalogue where it was.",
                reason_code="catalogue_not_moved",
            ) from exc
        except PhloConfigError as exc:
            raise user_error(exc.message, details=exc.suggestions) from exc
    report(_sentence(said), output_json=output_json, moved=not check, **facts)


def _sentence(text: str) -> str:
    return text[:1].upper() + text[1:]


def _carry_out(root: Path, move: CatalogueMove) -> int:
    from phlo.backup.engine import project_lock

    with project_lock(root), writers_stopped(root, move) as change_settings:
        try:
            click.echo("Copying the catalogue")
            move.copy()
            click.echo("Reading every table through it")
            tables = move.try_tables()
            change_settings()
        except BaseException:
            _abandon(move)
            raise
        try:
            move.finish()
        except Exception as exc:  # noqa: BLE001  # reason: the move itself is done and works
            logger.warning("catalogue_move_clean_up_failed", error=str(exc))
            click.echo(
                "MotherDuck may still have the bucket's keys: see its settings, under Secrets."
            )
    return tables


def _abandon(move: CatalogueMove) -> None:
    try:
        move.abandon()
    except Exception as exc:  # noqa: BLE001  # reason: what stopped the move is what to report
        logger.warning("catalogue_move_not_undone", error=str(exc))
        click.echo(f"What was copied to {move.target} could not be removed again.")
