"""`phlo secrets`: read and change the project's generated secrets.

Projects keep their secrets in ``.phlo/secrets/.env`` (ignored by Git) until
`phlo secrets encrypt` moves them, encrypted with SOPS and age, into
``.phlo/secrets.sops.env``, which is safe to commit (the age key stays in the
user's sops key file, outside the project), or `phlo secrets use <provider>`
moves them into an external secret manager. These commands work on every form.
"""

from __future__ import annotations

import os
import sys
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

import click

from phlo.cli import show
from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.contract import PhloCommand, PhloGroup
from phlo.cli.output import (
    confirm_action,
    echo_json,
    json_envelope,
    json_option,
    prompt_value,
    user_error,
)
from phlo.config import age_keys
from phlo.config import project_secrets as store
from phlo.config.project import runs_without_containers

if TYPE_CHECKING:
    from phlo.cli.commands.services.containerless import ProcessStack

_APPLY = [("phlo services start", "give running services the new values")]


def _phlo_dir() -> Path:
    phlo_dir = Path.cwd() / ".phlo"
    if not phlo_dir.is_dir():
        raise user_error(
            "No .phlo directory here. Run this in a phlo project after it is initialised.",
            run="phlo services init",
            reason_code="project_not_initialised",
        )
    return phlo_dir


def _relative(path: Path) -> str:
    try:
        return path.relative_to(Path.cwd()).as_posix()
    except ValueError:
        return str(path)


def _where(phlo_dir: Path, path: Path) -> str:
    """Where a changed secret is now: the project's file, or its secret manager."""
    provider = _guard(lambda: store.project_provider(phlo_dir))
    return _relative(path) if provider is None else _guard(provider.describe)


def _guard(action):
    try:
        return action()
    except store.ProjectSecretsError as exc:
        raise click.ClickException(str(exc)) from exc


def _local_recipients() -> list[str]:
    try:
        return age_keys.local_recipients()
    except OSError:
        return []


def _apply_change(phlo_dir: Path, name: str, value: str | None, output_json: bool) -> list[str]:
    from phlo.cli.commands.secret_change import apply_change

    return _guard(lambda: apply_change(phlo_dir.parent, name, value, report=show.meanwhile))


@click.group("secrets", cls=PhloGroup)
def secrets_group() -> None:
    """Read and change the project's secrets, wherever the project keeps them."""


@secrets_group.command("status", cls=PhloCommand)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured result.")
def secrets_status(output_json: bool) -> None:
    """Show where the secrets live, who can decrypt them and whether this machine can."""
    phlo_dir = _phlo_dir()
    form = _guard(lambda: store.secrets_form(phlo_dir))
    local = _local_recipients()
    data: dict[str, object] = {
        "form": form,
        "key_file": str(age_keys.key_file()),
        "local_recipients": local,
    }
    recipients: list[str] = []
    if form == "provider":
        configured = _guard(lambda: store.provider_settings(phlo_dir))
        assert configured is not None
        data["provider"] = configured[0]
        provider = _guard(lambda: store.project_provider(phlo_dir))
        assert provider is not None
        data["location"] = _guard(provider.describe)
        try:
            store.read_project_secrets(phlo_dir)
            data["readable"] = True
        except store.ProjectSecretsError as exc:
            # Unreachable, refused or signed out: status reports it rather than failing.
            data["readable"] = False
            data["error"] = str(exc)
    elif form == "encrypted":
        recipients = _guard(lambda: store.project_recipients(phlo_dir))
        data["file"] = _relative(store.encrypted_secrets_path(phlo_dir))
        data["recipients"] = recipients
        data["readable"] = bool(set(local) & set(recipients))
    elif form == "plaintext":
        data["file"] = _relative(store.plaintext_secrets_path(phlo_dir))
    if output_json:
        show.raw(json_envelope(data=data))
        return
    if form == "absent":
        make = (
            "phlo secrets set NAME" if runs_without_containers(Path.cwd()) else "phlo services init"
        )
        show.line("This project has no secrets yet.")
        show.what_next([(make, "make the first")])
        return
    if form == "provider":
        show.answer(
            "✓" if data["readable"] else "✗",
            f"The secrets are in {data['location']}",
            {
                "Set in": "phlo.yaml, under secrets.provider",
                "Problem": None if data["readable"] else f"cannot be read here: {data['error']}",
            },
        )
        return
    if form == "plaintext":
        show.answer(
            "✓",
            f"The secrets are in {data['file']}",
            {"Encrypted": "no", "In git": "no"},
            next=[("phlo secrets encrypt", "encrypt them with SOPS and age, to commit them")],
        )
        return
    show.answer(
        "✓" if data["readable"] else "✗",
        f"The secrets are encrypted in {data['file']}",
        {
            "In git": "safe to commit",
            "Who can read them": "\n".join(
                f"{recipient}{' (this machine)' if recipient in local else ''}"
                for recipient in recipients
            ),
            "Problem": None if data["readable"] else "no age key on this machine opens them",
        },
        next=[]
        if data["readable"]
        else [
            ("phlo secrets key", "show this machine's key"),
            ("phlo secrets recipients add <key>", "let it in, where they can be read"),
        ],
    )


@secrets_group.command("list", cls=PhloCommand)
@click.option(
    "--details",
    is_flag=True,
    help="Also show what each one is for, what reads it and when it last changed.",
)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured result.")
def secrets_list(details: bool, output_json: bool) -> None:
    """List the names of the project's secrets (never their values)."""
    phlo_dir = _phlo_dir()
    if details:
        from phlo.cli.commands import secret_overview
        from phlo.secret_rotation import RotationError

        try:
            found = _guard(lambda: secret_overview.overview(phlo_dir.parent))
        except RotationError as exc:
            raise click.ClickException(str(exc)) from exc
        echo_json(found) if output_json else secret_overview.describe(found)
        return
    names = sorted(_guard(lambda: store.read_project_secrets(phlo_dir)))
    if output_json:
        show.raw(json_envelope(data={"names": names}))
        return
    for name in names:
        show.raw(name)


@secrets_group.command("get", cls=PhloCommand)
@click.argument("name")
@json_option
def secrets_get(name: str, output_json: bool) -> None:
    """Print one secret's value, for example to sign in to a service."""
    phlo_dir = _phlo_dir()
    values = _guard(lambda: store.read_project_secrets(phlo_dir))
    if name not in values:
        raise click.ClickException(f"{name} is not one of this project's secrets.")
    if output_json:
        echo_json({"name": name, "value": values[name]})
        return
    show.raw(values[name])


@secrets_group.command("export", cls=PhloCommand)
@json_option
def secrets_export(output_json: bool) -> None:
    """Print every secret as NAME=value lines, for scripts and migrations.

    The output is plaintext: pipe it to where it is needed rather than into a file.
    """
    phlo_dir = _phlo_dir()
    values = _guard(lambda: store.read_project_secrets(phlo_dir))
    if output_json:
        echo_json({"secrets": dict(sorted(values.items()))})
        return
    show.raw(_guard(lambda: store.render_dotenv(values)), nl=False)


@secrets_group.command(
    "exec",
    cls=PhloCommand,
    context_settings={"ignore_unknown_options": True, "allow_interspersed_args": False},
)
@click.argument("command", nargs=-1, required=True, type=click.UNPROCESSED)
def secrets_exec(command: tuple[str, ...]) -> None:
    """Run COMMAND with the project's secrets in its environment.

    Like `sops exec-env`: the secrets reach only that process, with the
    precedence phlo gives them (a variable already set in the shell wins).
    PHLO_PROJECT_SECRETS holds them all as dotenv text, as Compose expects.

        phlo secrets exec -- docker compose -f .phlo/docker-compose.yml config
    """
    import os
    import subprocess

    from phlo.plugins.compose.secret_env import PROJECT_SECRETS_VARIABLE

    phlo_dir = _phlo_dir()
    values = _guard(lambda: store.read_project_secrets(phlo_dir))
    environment = {**values, **os.environ}
    environment[PROJECT_SECRETS_VARIABLE] = _guard(lambda: store.render_runtime_secrets(values))
    try:
        completed = subprocess.run(list(command), env=environment, check=False)
    except FileNotFoundError as exc:
        raise click.ClickException(f"{command[0]}: command not found") from exc
    except OSError as exc:
        raise click.ClickException(f"{command[0]} cannot be run: {exc.strerror}") from exc
    sys.exit(completed.returncode)


@secrets_group.command("set", cls=PhloCommand)
@click.argument("name")
@click.argument("value", required=False)
@click.option("--stdin", "from_stdin", is_flag=True, help="Read the value from standard input.")
@click.option(
    "--apply",
    "apply_now",
    is_flag=True,
    help="Restart the services that read it, and put the old value back if one then fails.",
)
@json_option
@require_mutation_authorization("secrets.set", resource_id=lambda ctx: ctx.params.get("name"))
@show.while_working(lambda name, **_: f"Setting {name}")
def secrets_set(
    name: str, value: str | None, from_stdin: bool, apply_now: bool, output_json: bool
) -> None:
    """Set a secret. Without VALUE or --stdin, prompt for it without echoing.

    A value given on the command line can end up in shell history; prefer the
    prompt or --stdin for real credentials.
    """
    if value is not None and from_stdin:
        raise click.UsageError("Give VALUE or --stdin, not both.")
    if from_stdin:
        value = sys.stdin.read().rstrip("\r\n")
    elif value is None:
        value = prompt_value(
            name,
            how="VALUE or --stdin",
            action=f"set {name}",
            hide_input=True,
            confirmation_prompt=True,
        )
    from phlo.cli.commands.secret_change import refused_name

    if problem := refused_name(name):
        raise click.ClickException(problem)
    phlo_dir = _phlo_dir()
    if apply_now:
        restarted = _apply_change(phlo_dir, name, value, output_json)
        if output_json:
            echo_json({"set": name, "restarted": restarted})
        else:
            show.done(f"{name} has its new value", {"Restarted": ", ".join(restarted) or None})
        return
    path = _guard(lambda: store.update_project_secrets(phlo_dir, {name: value}))
    if output_json:
        echo_json({"set": name, "file": _relative(path)})
        return
    show.done(f"{name} is set", {"In": _where(phlo_dir, path)}, next=_APPLY)


@secrets_group.command("unset", cls=PhloCommand)
@click.argument("name")
@click.option("--yes", "-y", is_flag=True, help="Do not ask for confirmation.")
@click.option(
    "--apply",
    "apply_now",
    is_flag=True,
    help="Restart the services that read it, and put it back if one then fails.",
)
@json_option
@require_mutation_authorization("secrets.unset", resource_id=lambda ctx: ctx.params.get("name"))
@show.while_working(lambda name, **_: f"Removing {name}")
def secrets_unset(name: str, yes: bool, apply_now: bool, output_json: bool) -> None:
    """Remove a secret. Its value is gone afterwards; asks first."""
    phlo_dir = _phlo_dir()
    if name not in _guard(lambda: store.read_project_secrets(phlo_dir)):
        raise click.ClickException(f"{name} is not one of this project's secrets.")
    show.line(f"This deletes {name}'s value. It cannot be recovered.", err=True)
    confirm_action(f"Remove {name}?", yes=yes, abort=True)
    if apply_now:
        restarted = _apply_change(phlo_dir, name, None, output_json)
        if output_json:
            echo_json({"removed": name, "restarted": restarted})
        else:
            show.done(f"{name} is gone", {"Restarted": ", ".join(restarted) or None})
        return
    path = _guard(lambda: store.update_project_secrets(phlo_dir, {name: None}))
    if output_json:
        echo_json({"removed": name, "file": _relative(path)})
        return
    show.done(f"{name} is gone", {"From": _where(phlo_dir, path)}, next=_APPLY)


def _compose_reads_plaintext_file(phlo_dir: Path) -> bool:
    """Whether the generated Compose file still mounts .phlo/secrets/.env directly."""
    compose = phlo_dir / "docker-compose.yml"
    if not compose.is_file():
        return False
    from phlo.yaml_reader import load_yaml

    loaded = load_yaml(compose.read_text(encoding="utf-8")) or {}
    definitions = loaded.get("secrets") if isinstance(loaded, dict) else None
    if not isinstance(definitions, dict):
        return False
    return any(
        isinstance(item, dict) and "file" in item and "secrets/.env" in str(item["file"])
        for item in definitions.values()
    )


@secrets_group.command("encrypt", cls=PhloCommand)
@click.option(
    "--recipient",
    "recipients",
    multiple=True,
    help="Another age public key (age1...) that may decrypt; repeat for several. "
    "This machine's key always can, and is created if missing.",
)
@json_option
@require_mutation_authorization("secrets.encrypt")
def secrets_encrypt(recipients: tuple[str, ...], output_json: bool) -> None:
    """Encrypt the project's plaintext secrets and delete the plaintext file."""
    phlo_dir = _phlo_dir()
    if _compose_reads_plaintext_file(phlo_dir):
        raise user_error(
            "This project's .phlo/docker-compose.yml was generated by an earlier phlo and "
            "reads .phlo/secrets/.env directly. Regenerate it first (or run "
            "`phlo upgrade apply`), then run this again.",
            run="phlo services init --force",
            reason_code="compose_outdated",
        )
    _, created = _guard(store.own_recipient)
    path = _guard(lambda: store.encrypt_project_secrets(phlo_dir, recipients))
    if output_json:
        echo_json(
            {
                "encrypted": _relative(path),
                "created_age_key": str(created) if created is not None else None,
            }
        )
        return
    show.done(
        "The secrets are encrypted",
        {
            "File": f"{_relative(path)}, safe to commit",
            "Age key": f"{created}\nKeep a copy somewhere safe: without it nobody can start "
            "this lakehouse or restore its backups"
            if created is not None
            else None,
        },
        next=_APPLY,
    )


@secrets_group.command("decrypt", cls=PhloCommand)
@json_option
@require_mutation_authorization("secrets.decrypt")
def secrets_decrypt(output_json: bool) -> None:
    """Turn encryption off: write the secrets to .phlo/secrets/.env (mode 0600)."""
    phlo_dir = _phlo_dir()
    path = _guard(lambda: store.decrypt_project_secrets(phlo_dir))
    if output_json:
        echo_json({"decrypted_to": _relative(path)})
        return
    show.done(
        "The secrets are no longer encrypted", {"File": f"{_relative(path)}, left out of git"}
    )


def _parse_options(options: tuple[str, ...]) -> dict[str, object]:
    from phlo.yaml_reader import load_yaml

    settings: dict[str, object] = {}
    for option in options:
        key, sep, value = option.partition("=")
        key = key.strip()
        if not sep or not key or key == "provider":
            raise click.BadParameter(f"{option!r} is not KEY=VALUE", param_hint="--set")
        # YAML scalars, so numbers and booleans keep their type in phlo.yaml.
        parsed = load_yaml(value) if value.strip() else ""
        settings[key] = parsed if isinstance(parsed, str | int | float | bool) else value
    return settings


@secrets_group.command("use", cls=PhloCommand)
@click.argument("provider")
@click.option(
    "--set",
    "options",
    multiple=True,
    metavar="KEY=VALUE",
    help="A setting of the secret backend, recorded in phlo.yaml `secrets:`; repeat for "
    "several (for OpenBao: address=https://bao:8200, mount=secret, path=phlo/NAME). "
    "Default: the settings already in phlo.yaml.",
)
@json_option
@require_mutation_authorization("secrets.use")
def secrets_use(provider: str, options: tuple[str, ...], output_json: bool) -> None:
    """Move the project's secrets into PROVIDER, or back into the project with `file`.

    PROVIDER is an installed secret backend, such as `openbao`. phlo copies the
    secrets there, reads them back, records `secrets: {provider: ...}` in
    phlo.yaml and deletes the project's secrets files. `phlo secrets use file`
    writes them back to .phlo/secrets/.env and removes the block; the secret
    manager keeps its copy.
    """
    phlo_dir = _phlo_dir()
    if provider == store.PROJECT_FILE_PROVIDER:
        if options:
            raise click.BadParameter("`file` takes no settings", param_hint="--set")
        path = _guard(lambda: store.move_to_project(phlo_dir))
        if output_json:
            echo_json({"provider": provider, "file": _relative(path)})
            return
        show.done(
            "The project keeps its own secrets again",
            {
                "File": f"{_relative(path)}, left out of git",
                "Secret manager": "still holds its copy",
            },
            next=_APPLY,
        )
        return
    settings = _parse_options(options)
    if not settings:
        configured = _guard(lambda: store.provider_settings(phlo_dir))
        if configured is not None and configured[0] == provider:
            settings = configured[1]
    if _compose_reads_plaintext_file(phlo_dir):
        raise user_error(
            "This project's .phlo/docker-compose.yml was generated by an earlier phlo and "
            "reads .phlo/secrets/.env directly. Regenerate it first (or run "
            "`phlo upgrade apply`), then run this again.",
            run="phlo services init --force",
            reason_code="compose_outdated",
        )
    moved = _guard(lambda: store.move_to_provider(phlo_dir, provider, settings))
    if output_json:
        echo_json({"provider": provider, "location": _guard(moved.describe)})
        return
    show.done(
        f"The secrets are in {_guard(moved.describe)}",
        {"Set in": "phlo.yaml, under secrets", "Here": "no secrets files any more"},
        next=_APPLY,
    )


@secrets_group.group("recipients", cls=PhloGroup, invoke_without_command=True)
@click.pass_context
def recipients_group(ctx: click.Context) -> None:
    """List, add or remove the age keys that can decrypt the secrets."""
    if ctx.invoked_subcommand is not None:
        return
    phlo_dir = _phlo_dir()
    local = _local_recipients()
    recipients = _guard(lambda: store.project_recipients(phlo_dir))
    if ctx.meta.get("phlo_json"):
        echo_json(
            {"recipients": [{"key": item, "this_machine": item in local} for item in recipients]}
        )
        return
    for recipient in recipients:
        show.line(recipient, aside="this machine" if recipient in local else "")


@secrets_group.command("key", cls=PhloCommand)
@json_option
def secrets_key(output_json: bool) -> None:
    """Show this machine's public age key, and make one if it has none.

    Give the key to somebody who can already read a project's secrets. They run
    `phlo secrets recipients add` with it. The private part stays on this machine.
    """
    recipient, created = _guard(store.own_recipient)
    if output_json:
        echo_json(
            {"key": recipient, "created_age_key": str(created) if created is not None else None}
        )
        return
    show.raw(recipient)
    if created is not None:
        show.note(f"This key is new, in {created}. Keep a copy somewhere safe.", err=True)


@recipients_group.command("add", cls=PhloCommand)
@click.argument("recipient")
@json_option
@require_mutation_authorization("secrets.recipients.add")
def recipients_add(recipient: str, output_json: bool) -> None:
    """Let another age key (a teammate's or a server's age1... key) decrypt the secrets."""
    phlo_dir = _phlo_dir()
    _guard(lambda: store.add_recipient(phlo_dir, recipient))
    if output_json:
        echo_json({"added": recipient.strip()})
        return
    show.done(f"{recipient.strip()} can read the secrets")


@recipients_group.command("remove", cls=PhloCommand)
@click.argument("recipient")
@click.option("--yes", "-y", is_flag=True, help="Do not ask for confirmation.")
@json_option
@require_mutation_authorization("secrets.recipients.remove")
def recipients_remove(recipient: str, yes: bool, output_json: bool) -> None:
    """Stop an age key decrypting new versions of the secrets.

    The secrets are re-encrypted under a new data key. The removed key could
    have kept an older copy, so rotate the credentials too (`phlo secrets rotate`).
    Asks first: whoever holds only that key loses access.
    """
    phlo_dir = _phlo_dir()
    show.line(
        f"This re-encrypts the secrets without {recipient.strip()}: "
        "whoever holds only that key can no longer decrypt them.",
        err=True,
    )
    confirm_action("Remove this recipient?", yes=yes, abort=True)
    _guard(lambda: store.remove_recipient(phlo_dir, recipient))
    if output_json:
        echo_json({"removed": recipient.strip(), "rotate_credentials": True})
        return
    show.done(
        f"{recipient.strip()} cannot read new versions of the secrets",
        note="it may hold an older copy",
        next=[("phlo secrets rotate", "replace the credentials that it knows")],
    )


def _running_native_services(root: Path) -> list[str]:
    from phlo.cli.commands.services.utils import _load_native_state

    alive: list[str] = []
    for name, entry in _load_native_state(root).items():
        pid = entry.get("pid") if isinstance(entry, dict) else None
        if not isinstance(pid, int):
            continue
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            continue
        except PermissionError:
            pass  # alive, run by another user
        alive.append(name)
    return sorted(alive)


def _processes(root: Path) -> ProcessStack | None:
    """The project's services as processes, or None when they run in containers."""
    if not runs_without_containers(root):
        return None
    from phlo.cli.commands.services.containerless import ProcessStack

    return ProcessStack(root)


def _post_start_hooks(root: Path):
    def run(services) -> None:
        from phlo.cli.commands.services.utils import _run_service_hooks
        from phlo.cli.infrastructure.utils import get_project_name

        _run_service_hooks("post_start", list(services), get_project_name(), root)

    return run


@secrets_group.command("rotate", cls=PhloCommand)
@click.argument("names", nargs=-1)
@click.option("--dry-run", is_flag=True, help="Show what would happen and change nothing.")
@click.option("--yes", "-y", is_flag=True, help="Do not ask for confirmation.")
@click.option(
    "--rollback",
    is_flag=True,
    help="Undo a rotation that was interrupted, putting its old values back.",
)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured result.")
@require_mutation_authorization("secrets.rotate")
@show.while_working(lambda dry_run, **_: None if dry_run else "Replacing credentials")
def secrets_rotate(
    names: tuple[str, ...], dry_run: bool, yes: bool, rollback: bool, output_json: bool
) -> None:
    """Replace generated credentials with new ones, in the secrets and in the services.

    Without NAMES, rotates every generated secret whose services say how. Each
    service declares how it takes a new value: some keep the credential in their
    own data (a database role, an admin user), so phlo changes it there first;
    then the running services are recreated with the new values and checked.
    If anything fails, the old values are put back everywhere.

    Works the same whether the secrets are encrypted or not; encrypted secrets
    are re-encrypted under a new data key.

        phlo secrets rotate --dry-run
        phlo secrets rotate POSTGRES_PASSWORD
    """
    from phlo import secret_rotation as rotation

    root = _phlo_dir().parent
    report = show.meanwhile
    if rollback:
        if names or dry_run:
            raise click.UsageError("--rollback takes no NAMES and no --dry-run.")
        _rollback_rotation(root, report, output_json)
        return
    processes = _processes(root)
    try:
        if processes is None:
            plan = _block_on_native_services(root, rotation.plan_rotation(root, names))
        else:
            from phlo.cli.commands.services.containerless import rotated_services

            plan = rotation.plan_rotation(
                root,
                names,
                services=rotated_services(root),
                running=processes.running_services(),
            )
    except rotation.RotationError as exc:
        raise click.ClickException(str(exc)) from exc
    refused_named = [item.name for item in plan.refused if item.name in names]
    stop = plan.blockers or refused_named or not plan.rotating
    if output_json and (dry_run or stop):
        show.raw(json_envelope(data={"dry_run": dry_run, **plan.as_dict()}))
        if plan.blockers or refused_named:
            sys.exit(1)
        return
    if not output_json:
        _print_rotation_plan(plan)
    if refused_named:
        raise click.ClickException(f"Cannot rotate {', '.join(refused_named)} (see above).")
    if plan.blockers:
        raise click.ClickException("\n".join(plan.blockers))
    if not plan.rotating:
        raise click.ClickException("Nothing to rotate.")
    if dry_run:
        show.note("Nothing changed: this only looked.")
        return
    confirm_action("Rotate these credentials now?", yes=yes, abort=True)
    try:
        result = rotation.rotate(
            root,
            plan,
            stack=processes,
            after_restart=None if processes else _post_start_hooks(root),
            report=report,
        )
    except rotation.RotationError as exc:
        raise click.ClickException(str(exc)) from exc
    if output_json:
        data = {"rotated": result.rotated, "restarted": result.restarted, "steps": result.steps}
        show.raw(json_envelope(data=data))
        return
    show.done(
        f"{show.count(len(result.rotated), 'credential')} replaced",
        {
            "New": ", ".join(result.rotated),
            "Restarted": ", ".join(result.restarted) or None,
        },
        next=[("phlo secrets rotate --rollback", "put the old ones back")],
    )


def _rollback_rotation(root: Path, report, output_json: bool) -> None:
    from phlo import secret_rotation as rotation

    try:
        processes = _processes(root)
        restored = rotation.rollback(
            root,
            stack=processes,
            after_restart=None if processes else _post_start_hooks(root),
            report=report,
        )
    except rotation.RotationError as exc:
        raise click.ClickException(str(exc)) from exc
    if output_json:
        show.raw(json_envelope(data={"restored": restored}))
    else:
        show.done("The old values are back", {"Of": ", ".join(restored)})


def _block_on_native_services(root: Path, plan):
    native = _running_native_services(root)
    if not native:
        return plan
    blocker = (
        f"Native services are running ({', '.join(native)}). Stop them with "
        "`phlo services stop --native`, rotate, then start them again."
    )
    return replace(plan, blockers=(*plan.blockers, blocker))


def _print_rotation_plan(plan) -> None:
    from phlo import secret_rotation as rotation

    if plan.rotating:
        show.heading("These get a new value")
        for line in rotation.describe(plan.rotating):
            show.line(line)
    if plan.refused:
        show.heading("These stay as they are")
        for line in rotation.describe(plan.refused):
            show.line(line)
    show.line()
    if plan.running:
        show.line(f"These start again afterwards: {', '.join(plan.running)}.")
    else:
        show.line("The stack is not running: services get the new values when they start.")
