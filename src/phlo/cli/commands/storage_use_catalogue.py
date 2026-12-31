"""``phlo storage use SERVICE``: keep the lakehouse's catalogue at a service, or here again.

Which services there are is for the installed table stores to say, so each has a command
only where one of them can use it.

The files of the tables stay where they are. What writes tables stops while the catalogue is
copied and every table is read through the copy. Only then do the settings change, so a move
that fails leaves the project as it was.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import click

from phlo.capabilities.interfaces import (
    CatalogueMove,
    CatalogueMoveError,
    CatalogueService,
    HostedCatalogue,
    MovableCatalogueStore,
)
from phlo.cli import show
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

logger = get_logger(__name__)


def _moves(kwargs: Mapping[str, Any]) -> bool:
    return not kwargs.get("check")


def _movable_stores() -> dict[str, MovableCatalogueStore]:
    """The installed table stores whose catalogue a service can keep, by name."""
    from phlo.application.discovery import discover_capabilities
    from phlo.capabilities.registry import get_capability_registry

    discover_capabilities()
    return {
        spec.name: spec.provider
        for spec in get_capability_registry().list("table_store")
        if isinstance(spec.provider, MovableCatalogueStore)
    }


def _stores_for(service: CatalogueService) -> list[str]:
    return [
        name for name, store in _movable_stores().items() if service in store.catalogue_services()
    ]


def catalogue_services() -> dict[str, CatalogueService]:
    """The services that an installed table store can keep its catalogue at, by name."""
    return {
        service.name: service
        for store in _movable_stores().values()
        for service in store.catalogue_services()
    }


def service_commands() -> dict[str, click.Command]:
    """A command for each of the services."""
    return {name: use_service(service) for name, service in catalogue_services().items()}


def use_service(service: CatalogueService) -> click.Command:
    """The command that keeps the catalogue at this service."""
    title = service.title

    @click.command(service.name, cls=PhloCommand, help=_help(service))
    @click.option("--database", help="The database's name there. The project's name when left out.")
    @click.option(
        "--keep-keys",
        is_flag=True,
        help=f"Do not give {title} the bucket's keys. It then cannot read the tables itself.",
    )
    @click.option("--back", is_flag=True, help="Bring the catalogue back into the project.")
    @click.option(
        "--stdin", "from_stdin", is_flag=True, help="Read the access token from standard input."
    )
    @click.option("--check", is_flag=True, help=f"Try {title}, and move nothing.")
    @click.option("--yes", is_flag=True, help="Move the catalogue without asking.")
    @json_option
    @require_mutation_authorization("storage.use", when=_moves)
    def use(
        database: str | None,
        keep_keys: bool,
        back: bool,
        from_stdin: bool,
        check: bool,
        yes: bool,
        output_json: bool,
    ) -> None:
        if back:
            if database or keep_keys or from_stdin:
                raise user_error("--back takes no --database, --keep-keys or --stdin")
            to = None
        else:
            token = (
                sys.stdin.readline().strip()
                if from_stdin
                else prompt_value(
                    f"{title} access token", how="--stdin", action=f"use {title}", hide_input=True
                ).strip()
            )
            if not token:
                raise user_error("no access token was given")
            home = movable_catalogue(service).catalogue_home()
            chosen = database or (home.database if home else _own_name())
            to = HostedCatalogue(service.name, chosen, token, share_files=not keep_keys)
        _move(service, to, check=check, yes=yes, output_json=output_json)

    return use


def _help(service: CatalogueService) -> str:
    return f"""Keep the lakehouse's catalogue in {service.title}.

The catalogue says which tables there are and which files belong to them. In
{service.title}, other computers and people can open the lakehouse, and its tables show
there. The files stay in your bucket.

\b
1. The files must be in a bucket first: phlo storage use r2
2. You need an access token. {service.token_help}

Run it again to give phlo a new token, or {service.title} new keys of the bucket.

Examples:
    phlo storage use {service.name}
    phlo storage use {service.name} --database shop --check
    phlo storage use {service.name} --back
"""


def _own_name() -> str:
    from phlo.cli.infrastructure.utils import get_project_name

    name = re.sub(r"[^a-z0-9]+", "_", get_project_name().lower()).strip("_")
    return name if name[:1].isalpha() else f"lake_{name}".rstrip("_")


def movable_catalogue(service: CatalogueService) -> MovableCatalogueStore:
    """The project's table store; an error when it cannot use this service."""
    name, provider = table_store()
    if not isinstance(provider, MovableCatalogueStore) or service not in (
        provider.catalogue_services()
    ):
        raise user_error(
            f"the {name} table store cannot keep its catalogue in {service.title}",
            details=[f"It works with the table store {' or '.join(_stores_for(service))}."],
            reason_code="catalogue_cannot_move",
        )
    return provider


def _what_goes(service: CatalogueService, to: HostedCatalogue | None, move: CatalogueMove) -> str:
    if to is None:
        return (
            f"The catalogue goes from {move.source} to {move.target}, and "
            f"{service.title} loses the bucket's keys. The files of the tables stay where they are."
        )
    if move.source == move.target:
        gets = "gets the bucket's keys again" if to.share_files else "gets no keys of the bucket"
        return f"phlo uses the new token for {move.target}, and {service.title} {gets}."
    gets = "the names, columns and history of the tables"
    if to.share_files:
        gets += ", and the bucket's keys, so that it can read them"
    return (
        f"The catalogue goes from {move.source} to {move.target}. {service.title} gets {gets}. "
        + " ".join(("The files stay where they are.", *service.changes))
    )


def _move(
    service: CatalogueService,
    to: HostedCatalogue | None,
    *,
    check: bool,
    yes: bool,
    output_json: bool,
) -> None:
    from phlo.backup.errors import BackupError
    from phlo.backup.stack import StackError
    from phlo.exceptions import PhloConfigError

    root = Path.cwd()
    with progress_on_stderr(output_json):
        try:
            move = movable_catalogue(service).plan_catalogue_move(to)
            refuse_set_elsewhere(root, move)
            show.meanwhile(f"Trying {move.target}")
            move.check()
            shown: list[tuple[str, str]] = []
            facts: dict[str, Any] = {"from": move.source, "to": move.target}
            if check:
                said = f"{move.target} works, and nothing was moved"
            else:
                show.line(f"{_what_goes(service, to, move)} What writes tables stops meanwhile.")
                confirm_action("Go on?", yes=yes, abort=True)
                facts["tables"] = _carry_out(service, root, move)
                there = "is still" if move.source == move.target else "is now"
                said = f"The catalogue {there} in {move.target}"
                shown.append(("Checked", f"Read {show.count(facts['tables'], 'table')} there"))
                if move.source != move.target:
                    shown.append(("Old one", f"Still in {move.source}. Nothing uses it any more"))
        except (CatalogueMoveError, BackupError, StackError, TimeoutError) as exc:
            raise user_error(
                f"{exc}.\nNothing changed: the tables use the catalogue where it was.",
                reason_code="catalogue_not_moved",
            ) from exc
        except PhloConfigError as exc:
            raise user_error(exc.message, details=exc.suggestions) from exc
    report(_sentence(said), output_json=output_json, facts=shown, moved=not check, **facts)


def _sentence(text: str) -> str:
    return text[:1].upper() + text[1:]


def _carry_out(service: CatalogueService, root: Path, move: CatalogueMove) -> int:
    from phlo.backup.engine import project_lock

    with project_lock(root), writers_stopped(root, move) as change_settings:
        try:
            show.meanwhile("Copying the catalogue")
            move.copy()
            show.meanwhile("Reading every table through it")
            tables = move.try_tables()
            change_settings()
        except BaseException:
            _abandon(move)
            raise
        try:
            move.finish()
        except Exception as exc:  # reason: the move itself is done and works
            logger.warning("catalogue_move_clean_up_failed", error=str(exc))
            show.warning(
                f"{service.title} may still have the bucket's keys: take them out in its settings."
            )
    return tables


def _abandon(move: CatalogueMove) -> None:
    try:
        move.abandon()
    except Exception as exc:  # reason: what stopped the move is what to report
        logger.warning("catalogue_move_not_undone", error=str(exc))
        show.warning(f"What was copied to {move.target} could not be removed again.")
