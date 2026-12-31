"""``phlo storage use``: keep the tables' files in a bucket, or back in the project.

The bucket is tried first, then the files are copied while everything still runs. Only the
last step stops what writes tables: it copies what came since, reads every table at the new
place and changes the settings. Until then nothing points at the new place, and the old
files stay where they are, so a move that fails leaves the project as it was.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import click

from phlo.capabilities.interfaces import (
    BucketAddress,
    CatalogueMove,
    FilesHome,
    FilesMove,
    FilesMoveError,
    MovableFilesStore,
)
from phlo.cli import show
from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.contract import PhloCommand, PhloGroup
from phlo.cli.output import (
    confirm_action,
    json_option,
    progress_on_stderr,
    prompt_missing,
    prompt_value,
    report,
    user_error,
)
from phlo.logging import get_logger
from phlo.storage.buckets import BucketPlace, r2_place, s3_place
from phlo.storage.places import size_text

logger = get_logger(__name__)

# How long the last step waits for runs that someone started in a terminal.
_WAIT_SECONDS = 1800

_folder = click.option(
    "--folder", help="The folder in the bucket. The project's name when left out."
)
_stdin = click.option(
    "--stdin",
    "from_stdin",
    is_flag=True,
    help="Read the access key and the secret key from standard input, a line each.",
)
_check = click.option("--check", is_flag=True, help="Try the place, and move nothing.")
_yes = click.option("--yes", is_flag=True, help="Move the files without asking.")


def _moves(kwargs: Mapping[str, Any]) -> bool:
    return not kwargs.get("check")


class _PlacesGroup(PhloGroup):
    """The places phlo knows itself, and the services that the installed table stores add."""

    # By name, asked each time: storage.py sets it.
    service_commands: Callable[[], Mapping[str, click.Command]] = staticmethod(dict)

    def list_commands(self, ctx: click.Context) -> list[str]:
        return sorted({*super().list_commands(ctx), *self.service_commands()})

    def get_command(self, ctx: click.Context, cmd_name: str) -> click.Command | None:
        known = super().get_command(ctx, cmd_name)
        return known if known is not None else self.service_commands().get(cmd_name)


@click.group("use", cls=_PlacesGroup)
def use_group() -> None:
    """Choose where the files of the tables are, and their catalogue.

    The files are in the project or in a bucket. Some table stores can also keep their
    catalogue at a service, which is then a command here too. The tables stay the same,
    with their history, and nothing at the old place is deleted.

    Examples:
        phlo storage use r2
        phlo storage use here
    """


@use_group.command("r2", cls=PhloCommand)
@click.option(
    "--address",
    help="The bucket's S3 API address: https://ACCOUNT_ID.r2.cloudflarestorage.com/BUCKET.",
)
@_folder
@_stdin
@_check
@_yes
@json_option
@require_mutation_authorization("storage.use", when=_moves)
@show.while_working(lambda check, **_: None if check else "Moving the tables' files")
def use_r2(
    address: str | None,
    folder: str | None,
    from_stdin: bool,
    check: bool,
    yes: bool,
    output_json: bool,
) -> None:
    """Keep the tables' files in a Cloudflare R2 bucket.

    Make the bucket and its key in Cloudflare first:

    \b
    1. Make a bucket. Its settings show the address, as "S3 API".
    2. Under "Manage API tokens", make a token with "Object Read & Write"
       for that bucket. It shows the access key and the secret key once.

    Examples:
        phlo storage use r2
        phlo storage use r2 --address https://ACCOUNT_ID.r2.cloudflarestorage.com/lake --check
    """
    [address] = prompt_missing(
        "use a bucket", [(address, "The bucket's S3 API address", "--address")]
    )
    place = _place(lambda: r2_place(address, _folder_in(folder)))
    _to_bucket(place, from_stdin=from_stdin, check=check, yes=yes, output_json=output_json)


@use_group.command("s3", cls=PhloCommand)
@click.option("--address", help="The bucket, as s3://BUCKET.")
@click.option("--region", help="The bucket's region, such as eu-west-2.")
@click.option("--endpoint", help="The service's address, when the bucket is not on Amazon S3.")
@_folder
@_stdin
@_check
@_yes
@json_option
@require_mutation_authorization("storage.use", when=_moves)
@show.while_working(lambda check, **_: None if check else "Moving the tables' files")
def use_s3(
    address: str | None,
    region: str | None,
    endpoint: str | None,
    folder: str | None,
    from_stdin: bool,
    check: bool,
    yes: bool,
    output_json: bool,
) -> None:
    """Keep the tables' files in a bucket on Amazon S3, or another S3 service.

    Examples:
        phlo storage use s3 --address s3://my-lake --region eu-west-2
        phlo storage use s3 --address s3://lake --region us-east-1 --endpoint https://nas:9000
    """
    address, region = prompt_missing(
        "use a bucket",
        [(address, "The bucket, as s3://BUCKET", "--address"), (region, "Its region", "--region")],
    )
    place = _place(lambda: s3_place(address, _folder_in(folder), region=region, endpoint=endpoint))
    _to_bucket(place, from_stdin=from_stdin, check=check, yes=yes, output_json=output_json)


@use_group.command("here", cls=PhloCommand)
@_check
@_yes
@json_option
@require_mutation_authorization("storage.use", when=_moves)
@show.while_working(lambda check, **_: None if check else "Moving the tables' files")
def use_here(check: bool, yes: bool, output_json: bool) -> None:
    """Keep the tables' files in the project again.

    That is a folder on this computer, or the object store that runs with the project.

    Examples:
        phlo storage use here
    """
    _move(None, check=check, yes=yes, output_json=output_json)


def _place(read: Callable[[], BucketPlace]) -> BucketPlace:
    try:
        return read()
    except ValueError as exc:
        raise user_error(str(exc), reason_code="invalid_address") from exc


def _folder_in(folder: str | None) -> str:
    from phlo.cli.infrastructure.utils import get_project_name

    return folder if folder is not None else get_project_name()


def _refuse_own_loopback(endpoint: str) -> None:
    """In a container, this computer's own address is the container itself."""
    from urllib.parse import urlsplit

    from phlo.config.project import runs_without_containers

    host = urlsplit(endpoint).hostname
    if host in {"localhost", "127.0.0.1", "::1"} and not runs_without_containers(Path.cwd()):
        raise user_error(
            f"the project's containers cannot reach {endpoint}",
            details=["Give the address that other computers use for that service."],
            reason_code="invalid_address",
        )


def _to_bucket(place: BucketPlace, *, from_stdin: bool, **options: bool) -> None:
    _refuse_own_loopback(place.endpoint)
    if from_stdin:
        keys = [line.strip() for line in sys.stdin.read().splitlines()[:2]]
        if len(keys) != 2 or not all(keys):
            raise user_error("--stdin needs the access key and the secret key, a line each")
    else:
        keys = [
            prompt_value(label, how="--stdin", action="use a bucket", hide_input=True).strip()
            for label in ("Access key ID", "Secret access key")
        ]
    _move(BucketAddress(place.url, place.region, place.endpoint, *keys), **options)


def table_store() -> tuple[str, Any]:
    """The project's table store, with its name."""
    from phlo.application.discovery import discover_capabilities
    from phlo.capabilities.resolver import resolve_capability

    discover_capabilities()
    found = resolve_capability("table_store")
    if found is None:
        raise user_error("this project has no table store")
    return found.name, found.provider


def movable_store() -> MovableFilesStore:
    """The project's table store; an error when its files cannot move."""
    name, provider = table_store()
    if not isinstance(provider, MovableFilesStore):
        raise user_error(
            f"the {name} table store cannot move its files",
            details=["To keep a new project's tables in a bucket, set object_store in phlo.yaml."],
            reason_code="files_cannot_move",
        )
    return provider


def home_text(home: FilesHome) -> str:
    """The place as a person reads it."""
    if "://" not in home.url:
        try:
            return f"{Path(home.url).relative_to(Path.cwd())}/"
        except ValueError:
            return home.url
    return f"{home.url} at {home.endpoint}"


def _move(bucket: BucketAddress | None, *, check: bool, yes: bool, output_json: bool) -> None:
    from phlo.backup.errors import BackupError
    from phlo.backup.stack import StackError
    from phlo.exceptions import PhloConfigError

    root = Path.cwd()
    with progress_on_stderr(output_json):
        try:
            move = movable_store().plan_files_move(bucket)
            refuse_set_elsewhere(root, move)
            source, target = home_text(move.source), home_text(move.target)
            show.meanwhile(f"Trying {target}")
            move.check()
            facts: dict[str, Any] = {"from": source, "to": target}
            if check:
                said = f"{target} works, and nothing was moved"
            else:
                show.line(
                    f"The files of the tables go from {source} to {target}. What writes tables "
                    "stops for the last part."
                )
                confirm_action("Move them?", yes=yes, abort=True)
                facts |= _carry_out(root, move)
                said = f"The tables' files are in {target} now"
        except (FilesMoveError, BackupError, StackError, TimeoutError) as exc:
            raise user_error(
                f"{exc}.\nNothing changed: the tables use the files where they were.",
                reason_code="files_not_moved",
            ) from exc
        except PhloConfigError as exc:
            raise user_error(exc.message, details=exc.suggestions) from exc
    report(
        said,
        output_json=output_json,
        facts=[]
        if check
        else [
            ("Checked", f"Read {show.count(facts['tables'], 'table')} there"),
            ("Old files", f"Still in {source}. Delete them when you no longer want them"),
        ],
        moved=not check,
        **facts,
    )


def refuse_set_elsewhere(root: Path, move: FilesMove | CatalogueMove) -> None:
    """Stop when a variable outside phlo.yaml would win over what is about to be written."""
    for name, value in {**move.settings, **move.secrets}.items():
        if (there := os.environ.get(name)) and there != value:
            raise user_error(
                f"{name} is set in this terminal, and it would win over the new setting",
                run=f"unset {name}",
                reason_code="setting_from_environment",
            )


def _in_force(root: Path, move: FilesMove | CatalogueMove) -> None:
    """Refuse to go on when another file still says something else than was just written."""
    from phlo.config.env import load_project_env

    now = load_project_env(root)
    for name, value in {**move.settings, **move.secrets}.items():
        if (now.get(name) or None) != value:
            raise user_error(
                f"{name} has another value in one of the project's files, such as .phlo/secrets/.env, "
                "and it wins over the new setting"
            )


def _carry_out(root: Path, move: FilesMove) -> dict[str, Any]:
    from phlo.backup.engine import project_lock

    with project_lock(root):
        show.meanwhile("Copying the files")
        first = move.copy(progress=show.progress)
        with writers_stopped(root, move) as change_settings:
            since = move.copy(progress=show.progress)
            copied = first.files + since.files
            before = f", {first.already_there} were there already" if first.already_there else ""
            show.fact(
                "Copied",
                f"{show.count(copied, 'file')}, {size_text(first.bytes + since.bytes)}{before}",
            )
            show.meanwhile("Reading every table there")
            tables = move.try_tables()
            change_settings()
            try:
                move.finish()
            except Exception as exc:  # reason: the move itself is done and works
                logger.warning("files_move_note_failed", error=str(exc))
    return {
        "tables": tables,
        "files": copied,
        "bytes": first.bytes + since.bytes,
    }


@contextmanager
def writers_stopped(root: Path, move: FilesMove | CatalogueMove) -> Generator[Callable[[], None]]:
    """Stop what runs the project's code; yields what puts the new settings in place.

    They run again afterwards, with the new settings or the old ones.
    """
    from phlo.backup.stack import StackError
    from phlo.cli.commands.services import processes, setting_change
    from phlo.config.project import runs_without_containers
    from phlo.deploy.hold import no_new_runs
    from phlo.plugins.discovery.services import ServiceDiscovery

    change = setting_change.plan(root, _with_settings(root, move), ())
    change.secrets = dict(move.secrets)
    native = set(processes.running(root))
    containers = _Containers(root)
    known = ServiceDiscovery().discover()
    running = native | set(containers.running())
    writers = sorted(name for name in running if name in known and known[name].phlo_dev)
    change.restarts = sorted({*change.restarts, *writers})
    if not runs_without_containers(root):
        change.processes = sorted(native.intersection(change.restarts))
    broken = setting_change.not_working(root, change)

    def change_settings() -> None:
        setting_change.apply(
            root, change, report=show.progress, broken=broken, check=lambda: _in_force(root, move)
        )

    with no_new_runs(root, wait_seconds=_WAIT_SECONDS, progress=show.progress):
        try:
            containers.stop([name for name in writers if name not in native])
            if stopping := native.intersection(writers):
                processes.stop(stopping)
            yield change_settings
        finally:
            down = set(writers) - set(containers.running()) - set(processes.running(root))
            if down:
                show.meanwhile(f"Starting {show.names(sorted(down))} again")
                try:
                    containers.start(sorted(down - native))
                    processes.restart(down & native)
                except (StackError, click.ClickException) as exc:
                    show.warning(f"Not everything started again: {exc}")
                    show.then("phlo services start", "start the rest")


def _with_settings(root: Path, move: FilesMove | CatalogueMove) -> dict[str, Any]:
    """phlo.yaml's content with what the move changes under ``env:``."""
    from phlo.cli.commands.services.utils import project_settings

    config = project_settings(root)
    environment = dict(config.pop("env", None) or {})
    for name, value in move.settings.items():
        environment.pop(name, None)
        if value is not None:
            environment[name] = value
    return {**config, "env": environment} if environment else config


class _Containers:
    """The project's containers, or none at all for a project that has no stack yet."""

    def __init__(self, root: Path) -> None:
        from phlo.backup.stack import ComposeStack
        from phlo.config.project import runs_without_containers

        # Beside processes there are only tools in containers, and those run none of its code.
        there = (root / ".phlo" / "docker-compose.yml").is_file()
        self._stack = ComposeStack(root) if there and not runs_without_containers(root) else None

    def running(self) -> list[str]:
        return self._stack.running_services() if self._stack else []

    def stop(self, names: list[str]) -> None:
        if self._stack and names:
            show.meanwhile(f"Stopping {show.names(names)}")
            self._stack.stop(names)

    def start(self, names: list[str]) -> None:
        if self._stack and names:
            self._stack.start(names)
