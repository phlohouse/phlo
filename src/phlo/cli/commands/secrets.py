"""`phlo secrets`: read and change the project's generated secrets.

New projects keep their secrets encrypted with SOPS and age in
``.phlo/secrets.sops.env``, which is safe to commit. The age key stays in the
user's sops key file, outside the project. These commands work the same on a
project that still keeps plaintext secrets in ``.phlo/secrets/.env``.
"""

from __future__ import annotations

import sys
from pathlib import Path

import click

from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.contract import PhloCommand, PhloGroup
from phlo.cli.output import json_envelope
from phlo.config import age_keys
from phlo.config import project_secrets as store

_APPLY_HINT = "Run `phlo services start` to give running services the new values."


def _phlo_dir() -> Path:
    phlo_dir = Path.cwd() / ".phlo"
    if not phlo_dir.is_dir():
        raise click.ClickException(
            "No .phlo directory here. Run this in a phlo project after `phlo services init`."
        )
    return phlo_dir


def _relative(path: Path) -> str:
    try:
        return path.relative_to(Path.cwd()).as_posix()
    except ValueError:
        return str(path)


def _guard(action):
    try:
        return action()
    except store.ProjectSecretsError as exc:
        raise click.ClickException(str(exc)) from exc


def _local_recipients() -> list[str]:
    try:
        return [age_keys.public_key(identity) for identity in age_keys.load_identities()]
    except (OSError, ValueError):
        return []


@click.group("secrets", cls=PhloGroup)
def secrets_group() -> None:
    """Read and change the project's secrets, encrypted with SOPS and age."""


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
    if form == "encrypted":
        recipients = _guard(lambda: store.project_recipients(phlo_dir))
        data["file"] = _relative(store.encrypted_secrets_path(phlo_dir))
        data["recipients"] = recipients
        data["readable"] = bool(set(local) & set(recipients))
    elif form == "plaintext":
        data["file"] = _relative(store.plaintext_secrets_path(phlo_dir))
    if output_json:
        click.echo(json_envelope(data=data))
        return
    if form == "absent":
        click.echo("This project has no secrets yet. Run `phlo services init`.")
        return
    if form == "plaintext":
        click.echo(f"Secrets are NOT encrypted: {data['file']} holds them in plaintext.")
        click.echo("Encrypt them with: phlo secrets encrypt")
        return
    click.echo(f"Secrets are encrypted in {data['file']} (safe to commit).")
    click.echo("Recipients who can decrypt them:")
    for recipient in recipients:
        marker = " (this machine)" if recipient in local else ""
        click.echo(f"  {recipient}{marker}")
    if not data["readable"]:
        click.echo(
            f"No age key on this machine opens them. Add the project's key to {data['key_file']}."
        )


@secrets_group.command("list", cls=PhloCommand)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured result.")
def secrets_list(output_json: bool) -> None:
    """List the names of the project's secrets (never their values)."""
    phlo_dir = _phlo_dir()
    names = sorted(_guard(lambda: store.read_project_secrets(phlo_dir)))
    if output_json:
        click.echo(json_envelope(data={"names": names}))
        return
    for name in names:
        click.echo(name)


@secrets_group.command("get", cls=PhloCommand)
@click.argument("name")
def secrets_get(name: str) -> None:
    """Print one secret's value, for example to sign in to a service."""
    phlo_dir = _phlo_dir()
    values = _guard(lambda: store.read_project_secrets(phlo_dir))
    if name not in values:
        raise click.ClickException(f"{name} is not one of this project's secrets.")
    click.echo(values[name])


@secrets_group.command("export", cls=PhloCommand)
def secrets_export() -> None:
    """Print every secret as NAME=value lines, for scripts and migrations.

    The output is plaintext: pipe it to where it is needed rather than into a file.
    """
    phlo_dir = _phlo_dir()
    values = _guard(lambda: store.read_project_secrets(phlo_dir))
    click.echo(_guard(lambda: store.render_dotenv(values)), nl=False)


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
    environment[PROJECT_SECRETS_VARIABLE] = _guard(lambda: store.render_dotenv(values))
    try:
        completed = subprocess.run(list(command), env=environment, check=False)
    except FileNotFoundError as exc:
        raise click.ClickException(f"{command[0]}: command not found") from exc
    sys.exit(completed.returncode)


@secrets_group.command("set", cls=PhloCommand)
@click.argument("name")
@click.argument("value", required=False)
@click.option("--stdin", "from_stdin", is_flag=True, help="Read the value from standard input.")
@require_mutation_authorization("secrets.set", resource_id=lambda ctx: ctx.params.get("name"))
def secrets_set(name: str, value: str | None, from_stdin: bool) -> None:
    """Set a secret. Without VALUE or --stdin, prompt for it without echoing.

    A value given on the command line can end up in shell history; prefer the
    prompt or --stdin for real credentials.
    """
    if value is not None and from_stdin:
        raise click.UsageError("Give VALUE or --stdin, not both.")
    if from_stdin:
        value = sys.stdin.read().rstrip("\r\n")
    elif value is None:
        value = click.prompt(name, hide_input=True, confirmation_prompt=True)
    phlo_dir = _phlo_dir()
    path = _guard(lambda: store.update_project_secrets(phlo_dir, {name: value}))
    click.echo(f"Set {name} in {_relative(path)}. {_APPLY_HINT}")


@secrets_group.command("unset", cls=PhloCommand)
@click.argument("name")
@require_mutation_authorization("secrets.unset", resource_id=lambda ctx: ctx.params.get("name"))
def secrets_unset(name: str) -> None:
    """Remove a secret."""
    phlo_dir = _phlo_dir()
    if name not in _guard(lambda: store.read_project_secrets(phlo_dir)):
        raise click.ClickException(f"{name} is not one of this project's secrets.")
    path = _guard(lambda: store.update_project_secrets(phlo_dir, {name: None}))
    click.echo(f"Removed {name} from {_relative(path)}. {_APPLY_HINT}")


def _compose_reads_plaintext_file(phlo_dir: Path) -> bool:
    """Whether the generated Compose file still mounts .phlo/secrets/.env directly."""
    compose = phlo_dir / "docker-compose.yml"
    if not compose.is_file():
        return False
    import yaml

    loaded = yaml.safe_load(compose.read_text(encoding="utf-8")) or {}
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
    help="An age public key (age1...) that may decrypt; repeat for several. "
    "Default: this machine's key, created if missing.",
)
@require_mutation_authorization("secrets.encrypt")
def secrets_encrypt(recipients: tuple[str, ...]) -> None:
    """Encrypt the project's plaintext secrets and delete the plaintext file."""
    phlo_dir = _phlo_dir()
    if _compose_reads_plaintext_file(phlo_dir):
        raise click.ClickException(
            "This project's .phlo/docker-compose.yml was generated by an earlier phlo and "
            "reads .phlo/secrets/.env directly. Regenerate it first with "
            "`phlo services init --force` (or `phlo upgrade apply`), then run this again."
        )
    created: Path | None = None
    if not recipients:
        _, created = age_keys.ensure_identity()
    path = _guard(lambda: store.encrypt_project_secrets(phlo_dir, recipients))
    click.echo(f"Encrypted the project's secrets into {_relative(path)} (safe to commit).")
    if created is not None:
        click.echo(
            f"Created an age key in {created}. Back it up somewhere safe: without it "
            "nobody can start this lakehouse or restore its backups."
        )
    click.echo(_APPLY_HINT)


@secrets_group.command("decrypt", cls=PhloCommand)
@require_mutation_authorization("secrets.decrypt")
def secrets_decrypt() -> None:
    """Turn encryption off: write the secrets to .phlo/secrets/.env (mode 0600)."""
    phlo_dir = _phlo_dir()
    path = _guard(lambda: store.decrypt_project_secrets(phlo_dir))
    click.echo(f"Wrote the project's secrets unencrypted to {_relative(path)} (ignored by Git).")


@secrets_group.group("recipients", cls=PhloGroup, invoke_without_command=True)
@click.pass_context
def recipients_group(ctx: click.Context) -> None:
    """List, add or remove the age keys that can decrypt the secrets."""
    if ctx.invoked_subcommand is not None:
        return
    phlo_dir = _phlo_dir()
    local = _local_recipients()
    for recipient in _guard(lambda: store.project_recipients(phlo_dir)):
        click.echo(f"{recipient}{' (this machine)' if recipient in local else ''}")


@recipients_group.command("add", cls=PhloCommand)
@click.argument("recipient")
@require_mutation_authorization("secrets.recipients.add")
def recipients_add(recipient: str) -> None:
    """Let another age key (a teammate's or a server's age1... key) decrypt the secrets."""
    phlo_dir = _phlo_dir()
    _guard(lambda: store.add_recipient(phlo_dir, recipient))
    click.echo(f"{recipient.strip()} can now decrypt the project's secrets.")


@recipients_group.command("remove", cls=PhloCommand)
@click.argument("recipient")
@require_mutation_authorization("secrets.recipients.remove")
def recipients_remove(recipient: str) -> None:
    """Stop an age key decrypting new versions of the secrets.

    The secrets are re-encrypted under a new data key. The removed key could
    have kept an older copy, so rotate the credentials it could read too.
    """
    phlo_dir = _phlo_dir()
    _guard(lambda: store.remove_recipient(phlo_dir, recipient))
    click.echo(
        f"{recipient.strip()} can no longer decrypt new versions of the secrets. "
        "It may hold an older copy: rotate the credentials it could read."
    )
