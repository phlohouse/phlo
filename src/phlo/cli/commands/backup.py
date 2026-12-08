"""`phlo backup` and `phlo restore`: whole-lakehouse backup and in-place restore."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import click

from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.contract import PhloCommand, PhloGroup
from phlo.cli.output import json_envelope


def _progress(output_json: bool):
    def emit(message: str) -> None:
        if not output_json:
            click.echo(message, err=True)

    return emit


def _fail(exc: Exception) -> click.ClickException:
    return click.ClickException(str(exc))


def _alert_backup_failed(error: str) -> None:
    """Raise a backup_failed alert when phlo.yaml asks for alerts.

    A delivery problem is reported on stderr and never hides the backup error.
    """
    from datetime import UTC, datetime

    from phlo.alerts.core import AlertEvent, alerts_enabled, notify

    try:
        if not alerts_enabled(Path.cwd()):
            return
        now = datetime.now(UTC)
        notify(
            [
                AlertEvent(
                    kind="backup_failed",
                    key=f"backup:{now.isoformat()}",
                    title="Backup failed",
                    message=f"phlo backup create failed: {error}",
                    severity="critical",
                    occurred_at=now,
                )
            ],
            Path.cwd(),
        )
    except Exception as exc:  # the backup error is what the operator must see
        click.echo(f"Warning: could not send the backup alert: {exc}", err=True)


def _size(num: int) -> str:
    value = float(num)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024:
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"


def _remote_store(output_json: bool):
    from phlo.backup.remote import RemoteError, require_store

    try:
        return require_store(Path.cwd(), progress=_progress(output_json))
    except RemoteError as exc:
        raise _fail(exc) from exc


def _fetch_remote(backup: str, output_json: bool) -> Path:
    """Make a remote set available under .phlo/backups and return its directory."""
    from phlo.backup.engine import DEFAULT_DIR, BackupError, resolve_backup
    from phlo.backup.remote import RemoteError

    try:
        return resolve_backup(Path.cwd(), backup)
    except BackupError:
        pass
    store = _remote_store(output_json)
    try:
        return store.download(backup, Path.cwd().resolve() / DEFAULT_DIR)
    except (RemoteError, OSError) as exc:
        raise _fail(exc) from exc


@click.group("backup", cls=PhloGroup)
def backup_group() -> None:
    """Back up the whole lakehouse: databases, object storage, secrets and state."""


@backup_group.command("create", cls=PhloCommand)
@click.option(
    "--target",
    type=click.Path(file_okay=False, path_type=Path),
    default=None,
    help="Directory to write the backup under (default: .phlo/backups).",
)
@click.option("--reason", default="manual", show_default=True, help="Recorded in the manifest.")
@click.option(
    "--no-upload",
    is_flag=True,
    help="Do not upload to backup.remote even when it is configured.",
)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured result.")
@require_mutation_authorization("backup.create")
def backup_create(target: Path | None, reason: str, no_upload: bool, output_json: bool) -> None:
    """Back up the lakehouse of the project in the current directory.

    Writers are stopped while the backup runs and started again afterwards.
    When phlo.yaml has a backup.remote block, the finished set is also uploaded
    there (encrypted and object-locked if configured).
    """
    from phlo.backup.engine import BackupError, StackError, create_backup

    try:
        result = create_backup(
            Path.cwd(), reason=reason, target=target, progress=_progress(output_json)
        )
    except (BackupError, StackError, OSError) as exc:
        _alert_backup_failed(str(exc))
        raise _fail(exc) from exc
    data: dict[str, Any] = {"backup_id": result.backup_id, "path": str(result.path)}
    uploaded = False
    if not no_upload:
        try:
            uploaded = _upload_if_configured(result.path, data, output_json)
        except click.ClickException as exc:
            _alert_backup_failed(exc.message)
            raise
    if output_json:
        click.echo(json_envelope(data=data))
        return
    click.echo(f"Backup {result.backup_id} created at {result.path}")
    if uploaded:
        click.echo(f"Uploaded to {data['remote']['location']}")
    click.echo(f"Restore it with: phlo restore {result.backup_id}")


def _upload_if_configured(set_dir: Path, data: dict[str, Any], output_json: bool) -> bool:
    from phlo.backup.remote import RemoteError, configured_store

    try:
        store = configured_store(Path.cwd(), progress=_progress(output_json))
        if store is None:
            return False
        warnings = store.upload(set_dir)
    except (RemoteError, OSError) as exc:
        raise click.ClickException(
            f"the backup was created at {set_dir} but the upload failed: {exc}\n"
            "Fix the cause, then upload it with: phlo backup push " + set_dir.name
        ) from exc
    data["remote"] = {
        "location": f"{store.config.endpoint}/{store.config.bucket}/{store.prefix}/{set_dir.name}",
        "warnings": warnings,
    }
    return True


@backup_group.command("push", cls=PhloCommand)
@click.argument("backup")
@click.option("--json", "output_json", is_flag=True, help="Emit a structured result.")
@require_mutation_authorization("backup.push")
def backup_push(backup: str, output_json: bool) -> None:
    """Upload an existing backup set to backup.remote.

    BACKUP is a backup id from `phlo backup list` or a backup directory.
    """
    from phlo.backup.engine import BackupError, resolve_backup, verify_backup
    from phlo.backup.remote import RemoteError

    store = _remote_store(output_json)
    try:
        set_dir = resolve_backup(Path.cwd(), backup)
        verification = verify_backup(set_dir)
        if not verification.ok:
            raise BackupError(
                "the backup failed verification:\n  " + "\n  ".join(verification.problems)
            )
        warnings = store.upload(set_dir)
    except (BackupError, RemoteError, OSError) as exc:
        raise _fail(exc) from exc
    data = {"backup_id": set_dir.name, "warnings": warnings}
    if output_json:
        click.echo(json_envelope(data=data))
        return
    click.echo(f"Uploaded backup {set_dir.name} to {store.config.bucket}/{store.prefix}")


@backup_group.command("list", cls=PhloCommand)
@click.option("--remote", is_flag=True, help="List the sets in backup.remote instead.")
@click.option("--json", "output_json", is_flag=True, help="Emit a structured result.")
def backup_list(remote: bool, output_json: bool) -> None:
    """List the backups under .phlo/backups (or, with --remote, backup.remote), newest first."""
    from phlo.backup.engine import list_backups
    from phlo.backup.remote import RemoteError

    if remote:
        try:
            rows = _remote_store(output_json).list_backups()
        except (RemoteError, OSError) as exc:
            raise _fail(exc) from exc
    else:
        rows = list_backups(Path.cwd())
    if output_json:
        click.echo(json_envelope(data={"backups": rows}))
        return
    if not rows:
        click.echo("No backups yet. Create one with: phlo backup create")
        return
    for row in rows:
        if not row.get("readable"):
            click.echo(f"{row['backup_id']}  (manifest unreadable)")
            continue
        click.echo(
            f"{row['backup_id']}  {row.get('created_at', '')}  "
            f"phlo {row.get('phlo_version') or '?'}  {_size(int(row.get('size_bytes') or 0))}  "
            f"{row.get('reason') or ''}"
        )


@backup_group.command("verify", cls=PhloCommand)
@click.argument("backup")
@click.option(
    "--remote",
    is_flag=True,
    help="Download the set from backup.remote into .phlo/backups first if it is not local.",
)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured result.")
def backup_verify(backup: str, remote: bool, output_json: bool) -> None:
    """Check a backup's manifest and every file digest.

    BACKUP is a backup id from `phlo backup list` or a backup directory.
    """
    from phlo.backup.engine import BackupError, resolve_backup, verify_backup

    try:
        set_dir = (
            _fetch_remote(backup, output_json) if remote else resolve_backup(Path.cwd(), backup)
        )
        result = verify_backup(set_dir)
    except BackupError as exc:
        raise _fail(exc) from exc
    data: dict[str, Any] = {
        "backup_id": result.backup_id,
        "path": str(result.path),
        "ok": result.ok,
        "problems": list(result.problems),
    }
    if output_json:
        click.echo(
            json_envelope(
                data=data,
                errors=list(result.problems),
                reason_code=None if result.ok else "backup_invalid",
            )
        )
        if not result.ok:
            raise SystemExit(1)
        return
    if result.ok:
        click.echo(f"Backup {result.backup_id} is complete and intact.")
        return
    click.echo(f"Backup {result.backup_id} failed verification:", err=True)
    for problem in result.problems:
        click.echo(f"  {problem}", err=True)
    raise SystemExit(1)


@click.command("restore", cls=PhloCommand)
@click.argument("backup")
@click.option(
    "--confirm",
    default=None,
    help="The backup id, to confirm that this project's current data will be replaced.",
)
@click.option(
    "--no-restart",
    is_flag=True,
    help="Leave services stopped after the restore instead of recreating them.",
)
@click.option(
    "--remote",
    is_flag=True,
    help="Download the set from backup.remote into .phlo/backups first if it is not local.",
)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured result.")
@require_mutation_authorization("restore", when=lambda params: bool(params.get("confirm")))
def restore_cmd(
    backup: str, confirm: str | None, no_restart: bool, remote: bool, output_json: bool
) -> None:
    """Restore a backup into this project's stack, replacing its current data.

    BACKUP is a backup id from `phlo backup list` or a backup directory.
    Without --confirm the command only verifies the backup and says what a
    restore would replace.
    """
    from phlo.backup.engine import (
        BackupError,
        StackError,
        resolve_backup,
        restore_backup,
        verify_backup,
    )

    try:
        set_dir = (
            _fetch_remote(backup, output_json) if remote else resolve_backup(Path.cwd(), backup)
        )
    except BackupError as exc:
        raise _fail(exc) from exc
    if not confirm:
        verification = verify_backup(set_dir)
        if not verification.ok or verification.manifest is None:
            raise click.ClickException(
                "the backup failed verification:\n  " + "\n  ".join(verification.problems)
            )
        manifest = verification.manifest
        parts = manifest["parts"]
        summary = {
            "backup_id": verification.backup_id,
            "created_at": manifest.get("created_at"),
            "databases": sorted((parts["postgres"].get("databases") or {}).keys()),
            "volumes": sorted((parts["volumes"].get("volumes") or {}).keys()),
            "project_paths": [entry["path"] for entry in parts["project"].get("paths") or []],
            "confirm_with": f"phlo restore {verification.backup_id} --confirm "
            f"{verification.backup_id}",
        }
        if output_json:
            click.echo(json_envelope(data=summary, status="planned"))
            return
        click.echo(f"Backup {summary['backup_id']} from {summary['created_at']} is intact.")
        click.echo("Restoring it stops every service and replaces, in this project:")
        click.echo(f"  databases: {', '.join(summary['databases'])}")
        click.echo(f"  volumes: {', '.join(summary['volumes']) or 'none'}")
        click.echo(f"  files: {', '.join(summary['project_paths'])}")
        click.echo(f"To go ahead, run: {summary['confirm_with']}")
        return
    try:
        result = restore_backup(
            Path.cwd(),
            set_dir,
            confirm=confirm,
            restart=not no_restart,
            progress=_progress(output_json),
        )
    except (BackupError, StackError) as exc:
        raise _fail(exc) from exc
    data = {
        "backup_id": result.backup_id,
        "restarted": list(result.restarted),
        "evidence": result.evidence,
    }
    if output_json:
        click.echo(json_envelope(data=data))
        return
    click.echo(f"Restored backup {result.backup_id}; row counts and content digests match.")
    if not result.restarted:
        click.echo("Services are stopped. Start them with: phlo services start")
