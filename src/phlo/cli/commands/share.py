"""``phlo share``: open Observatory to people in your private network, by their own names.

Without it, whoever can reach Observatory is its administrator, so it answers this computer
only. ``on`` gives it an address in a private network such as Tailscale. The network says
who opens it, and ``access/roles.yaml`` says what they may do.

A project with a machine of ``phlo host add`` is shared from that machine, so there the same
commands act on it. phlo brings the network's program to it and signs it in.
"""

from __future__ import annotations

from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

import click

from phlo.cli import show
from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.contract import PhloCommand, PhloGroup
from phlo.cli.output import (
    confirm_action,
    echo_json,
    has_terminal,
    json_option,
    progress_on_stderr,
    report,
    user_error,
)

if TYPE_CHECKING:
    from phlo.capabilities.private_networks import NetworkHere, PrivateNetwork
    from phlo.config.sharing import Sharing
    from phlo.rbac.files import AccessPlan
    from phlo.sharing import BroughtNetwork

_API = "phlo-api"
_OBSERVATORY = "observatory"
_HTTPS = 443


@click.group("share", cls=PhloGroup)
def share_group() -> None:
    """Open Observatory to people in your private network, each under their own name."""


@share_group.command("on", cls=PhloCommand)
@click.argument("network", required=False)
@click.option(
    "--admin",
    help="Who becomes administrator, given as their name in the network. "
    "Default: the project's current administrators, or else the owner of this computer.",
)
@click.option(
    "--https-port",
    type=click.IntRange(1, 65535),
    default=_HTTPS,
    show_default=True,
    help="The port of the address. Change it if something else already uses 443.",
)
@click.option(
    "--set",
    "options",
    multiple=True,
    metavar="KEY=VALUE",
    help="A setting of the network, such as socket=PATH for a tailscaled that you started "
    "yourself. Repeat for several.",
)
@click.option("--yes", "-y", is_flag=True, help="Share it without asking.")
@json_option
@require_mutation_authorization("share.on")
def share_on(
    network: str | None,
    admin: str | None,
    https_port: int,
    options: tuple[str, ...],
    yes: bool,
    output_json: bool,
) -> None:
    """Give Observatory a private HTTPS address, and sign people in under their own names.

    NETWORK is the private network, such as tailscale. It can be left out when only one is
    installed. Anyone without a role gets no access.

    If the project has a machine from `phlo host add`, this shares that machine's
    Observatory. phlo installs the network there, and shows you a link for adding the
    machine to it.

    Examples:
        phlo share on
        phlo share on tailscale --admin ana@example.com
    """
    from phlo.capabilities.private_networks import PrivateNetworkError

    root = Path.cwd()
    _on_the_machine(
        root,
        "on",
        *([network] if network else []),
        *(["--admin", admin] if admin else []),
        *("--https-port", str(https_port)),
        *(part for option in options for part in ("--set", option)),
        *(["--yes"] if yes else []),
        *(["--json"] if output_json else []),
    )
    _check_project(root)
    name, chosen = _network(network)
    given = _options(options)
    try:
        chosen = chosen.with_options(given)
        with _running_here(root, name, chosen):
            _share(root, name, chosen, given, admin, https_port, yes=yes, output_json=output_json)
    except PrivateNetworkError as exc:
        raise user_error(str(exc), reason_code="private_network_unavailable") from exc


def _share(
    root: Path,
    name: str,
    chosen: PrivateNetwork,
    given: dict[str, str],
    admin: str | None,
    https_port: int,
    *,
    yes: bool,
    output_json: bool,
) -> None:
    from phlo.capabilities.private_networks import PrivateNetworkError
    from phlo.config.sharing import Sharing, SharingUnreadableError, new_key, shared
    from phlo.hosting.machine import on_host
    from phlo.sharing import forget, keep

    here = chosen.here()
    _check_port(chosen, https_port, root)
    try:
        before, damaged = shared(root), False
    except SharingUnreadableError:
        before, damaged = None, True
    address = here.name if https_port == _HTTPS else f"{here.name}:{https_port}"
    sharing = Sharing(
        network=name,
        address=address,
        port=https_port,
        # People who are signed in stay so, when the address is the same.
        key=before.key if before is not None and before.address == address else new_key(),
        options=given,
    )
    access, admins = _administrators(root, admin, here, chosen)
    if not output_json:
        _say_plan(sharing, chosen, admins, access, away=on_host(root))
    confirm_action("Share it?", yes=yes, abort=True)

    undo: list[Callable[[], object]] = []
    with progress_on_stderr(output_json):
        try:
            if before is not None:
                undo.append(lambda: _open(root, before))
                if before != sharing:
                    _close(root, before)
            _write_access(root, access, undo)

            def remember_again() -> None:
                if before is not None:
                    keep(root, before)
                elif not damaged:
                    forget(root)
                # What was damaged stays replaced, so that the API still asks who people are.
                _restart_api(root)

            undo.append(remember_again)
            keep(root, sharing)
            # First the API asks everyone who they are, and only then can they come.
            _restart_api(root)
            targets = _targets(root, sharing)
            undo.append(lambda: chosen.withdraw(https_port, tuple(targets)))
            chosen.publish(https_port, targets)
        except BaseException as exc:
            undone = _undo(undo)
            if isinstance(exc, PrivateNetworkError):
                raise user_error(
                    f"{exc} {_what_is_left(before, whole=undone and not damaged)}",
                    reason_code="private_network_unavailable",
                ) from exc
            raise
    grant = """phlo authz sql 'GRANT ROLE viewer TO USER "name@example.com"'"""
    report(
        "Observatory is shared",
        output_json=output_json,
        facts={
            "Address": sharing.url,
            "Access": f"{show.names(admins)} as administrator" if admins else None,
            "Others": "get a role on the People and access page, or with the first command",
        },
        next=[
            (f"phlo host run -- {grant}" if on_host(root) else grant, "let someone else in"),
            ("phlo share off", "close the address again"),
        ],
        url=sharing.url,
        network=name,
        administrators=admins,
    )


@share_group.command("off", cls=PhloCommand)
@json_option
@require_mutation_authorization("share.off")
def share_off(output_json: bool) -> None:
    """Close the address. Observatory then answers only this computer, without sign-in.

    Everyone who was signed in is signed out. Their roles stay in access/roles.yaml.

    Examples:
        phlo share off
    """
    from phlo.capabilities.private_networks import PrivateNetworkError
    from phlo.config.sharing import RECORD, SharingUnreadableError, shared
    from phlo.sharing import forget, left_open

    root = Path.cwd()
    # One that this folder itself shares comes first: its services may still run.
    if not (root / RECORD).exists():
        _on_the_machine(root, "off", *(["--json"] if output_json else []))
    try:
        sharing, damaged = shared(root), False
    except SharingUnreadableError:
        sharing, damaged = None, True
    with progress_on_stderr(output_json):
        machines = _brought_before(root)
        try:
            if sharing is not None or damaged:
                for machine in machines:
                    machine.bring(show.meanwhile)
            if sharing is not None:
                _close(root, sharing)
            found = left_open(root)
            for address in found:
                address.close()
        except PrivateNetworkError as exc:
            # Whoever comes by the address would be the administrator.
            raise user_error(
                f"{exc} The address could not be closed, so Observatory still asks people who "
                "they are.",
                details=[
                    f"If this network is gone from this computer for good, delete {RECORD} and "
                    "restart the services."
                ],
                reason_code="private_network_unavailable",
            ) from exc
        if sharing is not None or damaged or found:
            forget(root)
            _restart_api(root)
            said = "Observatory answers only this computer now."
        else:
            said = "Observatory was not shared."
        for machine in machines:
            machine.stop()
    if _hosted(root):
        said += (
            " That was for this folder only. "
            "Run the command again for the Observatory on the machine."
        )
    report(said, output_json=output_json, shared=False)


@share_group.command("status", cls=PhloCommand)
@json_option
def share_status(output_json: bool) -> None:
    """Show the address, whether it works, and who has access.

    Examples:
        phlo share status
    """
    from phlo.capabilities.private_networks import NotJoinedError, PrivateNetworkError
    from phlo.config.sharing import SharingUnreadableError, last_visit, shared
    from phlo.hosting.machine import on_host
    from phlo.sharing import left_open, network_of

    root = Path.cwd()
    _on_the_machine(root, "status", *(["--json"] if output_json else []))
    try:
        sharing = shared(root)
    except SharingUnreadableError as exc:
        raise user_error(str(exc), run="phlo share off") from exc
    if sharing is None:
        if found := left_open(root):
            raise user_error(
                f"Observatory is not shared, but this computer's {found[0].network.title} "
                "address still leads to it, so it answers nobody",
                details=["phlo share on shares it again."],
                run="phlo share off",
            )
        said = "Observatory is not shared. Only this computer can open it."
        if output_json:
            echo_json({"message": said, "shared": False})
        else:
            show.line(said)
            show.what_next([("phlo share on", "let other people in")])
        return
    problem = None
    try:
        network = network_of(sharing)
        network.here()  # What it passes on, it still says after it was signed out.
        served = network.published().get(sharing.port, {})
        if any(served.get(path) != target for path, target in _targets(root, sharing).items()):
            problem = "The address no longer leads to Observatory. Run phlo share on again."
    except NotJoinedError as exc:
        problem = (
            "The machine is no longer in your private network. Run phlo share on again."
            if on_host(root)
            else str(exc)
        )
    except PrivateNetworkError as exc:
        problem = str(exc)
    if problem is None and not {_API, _OBSERVATORY} <= _running(root):
        problem = "Observatory is not running. Start it with: phlo services start"
    people = _people(root)
    visit = last_visit(root)
    if output_json:
        echo_json(
            {
                "message": f"Observatory: {sharing.url}",
                "shared": True,
                "url": sharing.url,
                "network": sharing.network,
                "problem": problem,
                "people": people,
                "last_used": visit.isoformat() if visit else None,
            }
        )
        return
    show.answer(
        "✗" if problem else "✓",
        "Observatory is shared, and its address does not work"
        if problem
        else "Observatory is shared",
        {"Address": sharing.url, "Problem": problem, "Last used": _ago(visit)},
    )
    show.line()
    show.table(
        ("Who has access", "Roles"),
        [(who, ", ".join(roles)) for who, roles in people.items()],
        empty="Nobody has access yet.",
    )


def _hosted(root: Path) -> bool:
    from phlo.cli.commands.host import hosted

    return hosted(root) is not None


def _on_the_machine(root: Path, *command: str) -> None:
    """Do it on the project's machine and end as it does there. Nothing without a machine."""
    from phlo.cli.commands.host import awake
    from phlo.config.sharing import RECORD

    if not _hosted(root):
        return
    if (root / RECORD).exists():
        show.warning(
            "This folder also shares its own Observatory. phlo share off closes that one before "
            "the machine's."
        )
    asks = has_terminal() and not {"--yes", "--json"} & set(command)
    raise SystemExit(awake().run(["phlo", "share", *command], terminal=asks))


@contextmanager
def _running_here(root: Path, name: str, network: PrivateNetwork) -> Generator[None]:
    """On a machine of phlo's, have the network there, and stay only when something is shared."""
    from phlo.config.project import load_project_model
    from phlo.config.sharing import RECORD
    from phlo.sharing import brought

    machine = brought(root, name, network)
    if machine is None:
        yield
        return

    def ask(link: str) -> None:
        show.line(
            f"Open this link to add the machine to your {network.title} network:\n\n  {link}\n\n"
            "Waiting for you to do that.",
            err=True,
        )

    host = load_project_model(root).host
    try:
        machine.bring(show.meanwhile)
        machine.network.join(host.name if host else root.name, ask)
        yield
    finally:
        if not (root / RECORD).exists():
            machine.stop()


def _brought_before(root: Path) -> list[BroughtNetwork]:
    """The networks that phlo runs on this machine."""
    from phlo.sharing import brought, networks

    found = (brought(root, name, network) for name, network in networks().items())
    return [machine for machine in found if machine is not None and machine.folder.is_dir()]


def _check_project(root: Path) -> None:
    """Refuse a project that this is not for, with what to do instead."""
    from phlo.cli.commands.services.common import load_enabled_service_names
    from phlo.cli.commands.services.utils import project_settings
    from phlo.config.project import (
        get_configured_authentication_provider_name,
        runs_without_containers,
    )
    from phlo.config.sharing import PROVIDER, SharingUnreadableError
    from phlo.infrastructure.sign_in import is_no_auth
    from phlo.security.mode import is_regulated

    if not (root / "phlo.yaml").is_file():
        raise user_error("this folder is not a phlo project", missing="phlo.yaml")
    if not runs_without_containers(root):
        raise user_error(
            "phlo share is for projects that run without containers",
            details=["This project can have people sign in with its own accounts instead."],
            run="phlo services init --auth",
        )
    if _OBSERVATORY not in load_enabled_service_names(root):
        raise user_error("this project has no Observatory", run="phlo services add observatory")
    settings = project_settings(root)
    authorization = (settings.get("api") or {}).get("authorization") or {}
    try:
        provider = get_configured_authentication_provider_name(root)
    except SharingUnreadableError:
        provider = PROVIDER
    except ValueError as exc:
        raise user_error(str(exc)) from exc
    if provider not in {"static", PROVIDER} or not is_no_auth(settings) or is_regulated():
        raise user_error(
            "this project already has a sign-in, and phlo share would conflict with it",
            details=["See authentication: in phlo.yaml for which one."],
        )
    if not authorization.get("backend") or authorization.get("mode") != "required":
        raise user_error(
            "this project does not check what people may do",
            details=["Set api.authorization in phlo.yaml to backend: default, mode: required."],
        )


def _network(name: str | None) -> tuple[str, PrivateNetwork]:
    from phlo.sharing import networks

    known = networks()
    if name is None and len(known) == 1:
        name = next(iter(known))
    if name in known:
        return name, known[name]
    if not known:
        raise user_error("no installed package provides a private network", run="uv add phlo")
    raise user_error(
        f"there is no private network {name}" if name else "say which private network to use",
        details=[f"Installed: {', '.join(sorted(known))}"],
    )


def _options(given: tuple[str, ...]) -> dict[str, str]:
    settings = {}
    for option in given:
        key, separator, value = option.partition("=")
        if not separator or not key.strip() or not value.strip():
            raise click.BadParameter(f"{option!r} is not KEY=VALUE", param_hint="--set")
        settings[key.strip()] = value.strip()
    return settings


def _targets(root: Path, sharing: Sharing) -> dict[str, str]:
    from phlo.infrastructure.sign_in import api_port, observatory_port
    from phlo.sharing import SIGN_IN_PATH, target_of

    return {
        SIGN_IN_PATH: target_of(api_port(root), sharing.door),
        "/": target_of(observatory_port(root)),
    }


def _check_port(network: PrivateNetwork, port: int, root: Path) -> None:
    """Leave alone what the address has at this port already, unless it was phlo's."""
    from phlo.infrastructure.sign_in import observatory_port
    from phlo.sharing import SIGN_IN_PATH, target_of

    taken = network.published().get(port, {})
    if taken and SIGN_IN_PATH not in taken and taken != {"/": target_of(observatory_port(root))}:
        raise user_error(
            f"{network.title} already serves something else "
            f"on port {port} of this computer's address",
            details=[f"{path} leads to {target}" for path, target in sorted(taken.items())],
            run="phlo share on --https-port 8443",
        )
    if taken.get("/") not in {None, target_of(observatory_port(root))}:
        raise user_error(
            f"port {port} of this computer's address leads to another project's Observatory",
            details=[f"/ leads to {taken['/']}"],
            run="phlo share on --https-port 8443",
        )


def _people(root: Path) -> dict[str, list[str]]:
    """Who has a role, without whoever is at this computer."""
    from phlo.capabilities.authentication import NO_AUTH_USER
    from phlo.rbac.config import RBACConfigLoader

    users = RBACConfigLoader(root).load().roles.subjects.users
    return {
        name: sorted(roles)
        for name, roles in sorted(users.items())
        if roles and name != NO_AUTH_USER
    }


def _administrators(
    root: Path, wanted: str | None, here: NetworkHere, network: PrivateNetwork
) -> tuple[AccessPlan | None, list[str]]:
    """The change that makes someone administrator, if it takes one, and who they are."""
    from phlo.capabilities.authentication import NO_AUTH_USER
    from phlo.rbac.config import RBACConfigLoader
    from phlo.rbac.files import administrators, plan_access
    from phlo.rbac.refused import AccessRefused
    from phlo.rbac.statements import RoleGrant

    try:
        present = administrators(RBACConfigLoader(root).load()) - {NO_AUTH_USER}
        name = wanted or (None if present else here.owner)
        if wanted == NO_AUTH_USER:
            raise user_error(f"{NO_AUTH_USER} means whoever is at this computer, and nobody else")
        if name is None and not present:
            raise user_error(
                f"{network.title} says that this computer does not belong to any one person",
                details=["Say who should be administrator, using their name in the network."],
                run="phlo share on --admin NAME",
            )
        if name is None or name in present:
            return None, sorted(present)
        plan = plan_access(
            root, [RoleGrant(give=True, roles=("admin",), kind="user", names=(name,))]
        )
    except AccessRefused as exc:
        raise user_error(str(exc)) from exc
    except (OSError, ValueError) as exc:
        raise user_error(f"the files in access/ cannot be used: {exc}") from exc
    return plan, sorted({*present, name})


def _say_plan(
    sharing: Sharing,
    network: PrivateNetwork,
    admins: list[str],
    access: AccessPlan | None,
    *,
    away: bool,
) -> None:
    show.heading(f"This gives Observatory the address {sharing.url}")
    show.line()
    show.facts(
        {
            "Who can open it": f"people in your {network.title} network, which says who they are",
            "Administrator": ", ".join(admins)
            + (" (written to access/roles.yaml)" if access is not None else ""),
            "Without a role": "no access: access/roles.yaml has the roles",
            "You": "use the same address, even while phlo host open keeps the machine awake"
            if away
            else "use the same address, since localhost asks you to sign in too",
            "While it sleeps": "nobody can open it, and trying does not wake it" if away else None,
            "Off while shared": "terminals and passwords in Observatory",
            "Public": f"the name {sharing.address.partition(':')[0]}, "
            "in the list of HTTPS certificates",
        }
    )
    show.line()


def _write_access(root: Path, plan: AccessPlan | None, undo: list[Callable[[], object]]) -> None:
    from phlo.rbac.files import write_access
    from phlo.rbac.refused import AccessRefused

    if plan is None:
        return
    before: Mapping[Path, str] = {root / change.path: change.before for change in plan.files}
    try:
        write_access(root, plan)
    except AccessRefused as exc:
        raise user_error(str(exc)) from exc
    undo.append(lambda: [path.write_text(text, "utf-8") for path, text in before.items()])


def _close(root: Path, sharing: Sharing) -> None:
    from phlo.sharing import network_of

    network_of(sharing).withdraw(sharing.port, tuple(_targets(root, sharing)))


def _open(root: Path, sharing: Sharing) -> None:
    from phlo.sharing import network_of

    network_of(sharing).publish(sharing.port, _targets(root, sharing))


def _what_is_left(before: Sharing | None, *, whole: bool) -> str:
    """How things stand after a change that failed."""
    if not whole:
        return "Some changes could not be undone. Run phlo share status to see the current state."
    return f"Observatory is still shared at {before.url}." if before else "Nothing is shared."


def _undo(steps: list[Callable[[], object]]) -> bool:
    """Take back what was done, last step first, and say whether all of it worked."""
    from phlo.logging import get_logger

    whole = True
    for step in reversed(steps):
        try:
            step()
        except Exception as exc:  # reason: the other steps still have to be undone
            get_logger(__name__).warning("share_undo_failed", error=str(exc))
            whole = False
    return whole


def _running(root: Path) -> set[str]:
    from phlo.cli.commands.services import processes

    return set(processes.running(root))


def _restart_api(root: Path) -> None:
    """Have the API take the new sign-in, when it runs."""
    from phlo.cli.commands.services import processes

    if _API in _running(root):
        processes.restart([_API])


def _ago(moment: datetime | None) -> str:
    if moment is None:
        return "not yet"
    minutes = int((datetime.now(UTC) - moment).total_seconds() // 60)
    for size, unit in ((1440, "day"), (60, "hour"), (1, "minute")):
        if minutes >= size:
            count = minutes // size
            return f"{count} {unit}{'' if count == 1 else 's'} ago"
    return "just now"


__all__ = ["share_group"]
