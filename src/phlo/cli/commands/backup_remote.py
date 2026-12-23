"""``phlo backup remote on`` and ``off``: send a copy of every backup to a bucket.

``on`` writes to the bucket first, so an address or a key that does not work
changes nothing. The keys are kept with the project's secrets, where no service
gets them; the rest goes to ``backup.remote`` in phlo.yaml.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import click

from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.contract import PhloCommand, PhloGroup
from phlo.cli.output import json_option, prompt_value, report, user_error


@click.group("remote", cls=PhloGroup)
def remote_group() -> None:
    """Send a copy of every backup to an S3 bucket, away from this machine."""


@remote_group.command("on", cls=PhloCommand)
@click.option("--endpoint", required=True, help="S3 endpoint URL, or host:port.")
@click.option("--bucket", required=True, help="The bucket. It is created when it is not there.")
@click.option("--region", default=None, help="The bucket's region, when the service needs one.")
@click.option(
    "--lock-days",
    type=click.IntRange(min=1, max=36500),
    default=None,
    help="Lock each copy against deletion for this many days. The bucket needs object lock.",
)
@click.option(
    "--stdin",
    "from_stdin",
    is_flag=True,
    help="Read the access key and the secret key from standard input, a line each.",
)
@json_option
@require_mutation_authorization("backup.remote")
def remote_on(
    endpoint: str,
    bucket: str,
    region: str | None,
    lock_days: int | None,
    from_stdin: bool,
    output_json: bool,
) -> None:
    """Send every new backup to this bucket too.

    Tries the bucket first and changes nothing when it does not work.

    Examples:
        phlo backup remote on --endpoint https://s3.eu-west-1.amazonaws.com --bucket my-backups
        phlo backup remote on --endpoint nas.local:9000 --bucket phlo --stdin < keys.txt
    """
    from phlo.backup.remote import (
        ACCESS_KEY_VAR,
        SECRET_KEY_VAR,
        RemoteError,
        RemoteStore,
        load_backup_environment,
    )
    from phlo.cli.commands.backup import set_backup_setting
    from phlo.config.project import load_backup_config
    from phlo.config.project_secrets import read_project_secrets, update_project_secrets
    from phlo.config_schema import BackupObjectLockConfig, BackupRemoteConfig

    root = Path.cwd()
    if from_stdin:
        keys = [line.strip() for line in sys.stdin.read().splitlines()[:2]]
        if len(keys) != 2 or not all(keys):
            raise user_error("--stdin needs the access key and the secret key, a line each")
    else:
        keys = [
            prompt_value(label, how="--stdin", action="send backups to a bucket", hide_input=True)
            for label in ("Access key", "Secret key")
        ]
    secrets = dict(zip((ACCESS_KEY_VAR, SECRET_KEY_VAR), keys, strict=True))
    current = load_backup_config(root).remote
    kept = current.model_dump(exclude_none=True) if current else {}
    if lock_days is None:
        kept.pop("object_lock", None)
    else:
        mode = current.object_lock.mode if current and current.object_lock else "governance"
        kept["object_lock"] = BackupObjectLockConfig(mode=mode, days=lock_days).model_dump()
    kept.pop("region", None)
    config = BackupRemoteConfig.model_validate(
        {**kept, "endpoint": endpoint, "bucket": bucket, **({"region": region} if region else {})}
    )
    click.echo(f"Trying {bucket} at {endpoint}", err=True)
    try:
        store = RemoteStore(
            config,
            {**load_backup_environment(root), **secrets},
            progress=lambda message: click.echo(message, err=True),
        )
        locked = store.try_out()
    except RemoteError as exc:
        raise user_error(f"the bucket did not work, so nothing changed: {exc}") from exc
    if lock_days and not locked:
        raise user_error(
            f"the bucket {bucket} has no lock, so nothing changed. A bucket gets its lock when "
            "it is made: name a new one and phlo makes it, or keep copies that are not locked."
        )
    phlo_dir = root / ".phlo"
    before = {name: read_project_secrets(phlo_dir).get(name) for name in secrets}
    update_project_secrets(phlo_dir, secrets)
    try:
        set_backup_setting("remote", _setting(config))
    except BaseException:
        update_project_secrets(phlo_dir, before)
        raise
    report(
        f"New backups also go to {bucket}. Send the one you have with: phlo backup push ID",
        output_json=output_json,
        endpoint=endpoint,
        bucket=bucket,
        locked_days=lock_days,
        warnings=store.warnings,
    )


def _setting(config: Any) -> dict[str, Any]:
    """The block for phlo.yaml, without what is at its default."""
    return config.model_dump(exclude_none=True, exclude_defaults=True)


@remote_group.command("off", cls=PhloCommand)
@json_option
@require_mutation_authorization("backup.remote")
def remote_off(output_json: bool) -> None:
    """Keep backups on this machine only. What is in the bucket stays there.

    Examples:
        phlo backup remote off
    """
    from phlo.backup.remote import ACCESS_KEY_VAR, SECRET_KEY_VAR
    from phlo.cli.commands.backup import set_backup_setting
    from phlo.config.project import load_backup_config
    from phlo.config.project_secrets import update_project_secrets

    root = Path.cwd()
    if load_backup_config(root).remote is None:
        report("Backups go to no bucket already.", output_json=output_json)
        return
    set_backup_setting("remote", None)
    update_project_secrets(root / ".phlo", {ACCESS_KEY_VAR: None, SECRET_KEY_VAR: None})
    report(
        "New backups stay on this machine. The ones in the bucket were left there.",
        output_json=output_json,
    )
