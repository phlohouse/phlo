"""`phlo backup` and `phlo restore`: whole-lakehouse backup and in-place restore."""

from __future__ import annotations

import shlex
import tempfile
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import click

from phlo.cli import show
from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.commands.backup_remote import remote_group
from phlo.cli.commands.backup_settings import set_backup_setting
from phlo.cli.commands.backup_tables import TABLE_COMMANDS, restore_tables, tables_now
from phlo.cli.contract import PhloCommand, PhloGroup
from phlo.cli.output import json_envelope, user_error
from phlo.config.project import load_project_model, project_timezone
from phlo.hosting.machine import on_host
from phlo.hostjobs import steps

if TYPE_CHECKING:
    from phlo.backup.folder import ProjectServices


def _fail(exc: Exception) -> click.ClickException:
    return click.ClickException(str(exc))


def _alert_backup_failed(error: str, command: str = "phlo backup create") -> None:
    """Raise a backup_failed alert when phlo.yaml asks for alerts.

    A delivery problem is reported on stderr and never hides the backup error.
    """
    from datetime import UTC, datetime

    from phlo.alerts.core import AlertEvent, alerts_enabled
    from phlo.alerts.outbox import deliver

    try:
        if not alerts_enabled(Path.cwd()):
            return
        now = datetime.now(UTC)
        problems = deliver(
            [
                AlertEvent(
                    kind="backup_failed",
                    key=f"backup:{now.isoformat()}",
                    title="Backup failed",
                    message=f"{command} failed: {error}",
                    severity="critical",
                    occurred_at=now,
                )
            ],
            Path.cwd(),
        )
        if problems:
            show.warning(
                f"Could not send the backup alert, phlo tries again: {'; '.join(problems)}"
            )
    except Exception as exc:  # the backup error is what the operator must see
        show.warning(f"Could not send the backup alert: {exc}")


def _size(num: int) -> str:
    value = float(num)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024:
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"


def _backup_config():
    from phlo.config.project import ProjectConfigError, load_backup_config

    try:
        return load_backup_config(Path.cwd())
    except (ProjectConfigError, ValueError) as exc:
        raise _fail(exc) from exc


def _services() -> ProjectServices | None:
    """The processes of a project without containers, for the backup to stop and start."""
    from phlo.config.project import runs_without_containers

    if not runs_without_containers(Path.cwd()):
        if beside := _data_outside_containers(Path.cwd()):
            raise click.ClickException(
                f"phlo cannot back up or restore while {' and '.join(beside)} run as processes "
                "beside containers (phlo services start --native), because their data is then "
                "outside the containers' volumes"
            )
        return None
    from phlo.cli.commands.services.containerless import ProcessStack

    return ProcessStack(Path.cwd())


def _data_outside_containers(root: Path) -> list[str]:
    """Services that keep data in a volume, and run as processes here instead."""
    from phlo.hostjobs.processes import service_processes
    from phlo.plugins.discovery.services import ServiceDiscovery

    running = {name for name, alive in service_processes(root).items() if alive}
    if not running:
        return []
    return sorted(
        name
        for name, service in ServiceDiscovery().discover().items()
        if name in running and any(map(_is_named_volume, service.compose.get("volumes") or []))
    )


def _is_named_volume(volume: object) -> bool:
    if isinstance(volume, dict):
        return volume.get("type") == "volume"
    return str(volume)[:1] not in {".", "/", "~", "$"}


def _remote_store():
    from phlo.backup.remote import RemoteError, require_store

    try:
        return require_store(Path.cwd(), progress=show.progress)
    except RemoteError as exc:
        raise _fail(exc) from exc


def _fetch_remote(backup: str) -> Path:
    """Make a whole copy of a remote set available under .phlo/backups; return its directory.

    A local copy that is damaged is replaced, but only once the new one is here.
    """
    from phlo.backup.engine import DEFAULT_DIR, BackupError, resolve_backup, verify_backup
    from phlo.backup.remote import RemoteError

    root = Path.cwd().resolve() / DEFAULT_DIR
    try:
        local: Path | None = resolve_backup(Path.cwd(), backup)
    except BackupError:
        local = None
    if local is not None and (local != root / backup or verify_backup(local).ok):
        return local
    store = _remote_store()
    try:
        if not (root / backup).is_dir():
            return store.download(backup, root)
        show.progress(f"The local copy of {backup} is damaged; downloading it again")
        with tempfile.TemporaryDirectory(dir=root, prefix=".download-") as fresh:
            downloaded = store.download(backup, Path(fresh))
            (root / backup).rename(Path(fresh) / "damaged")
            return downloaded.rename(root / backup)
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
@click.option(
    "--online/--offline",
    "online",
    default=None,
    help="Online keeps services running that declare their state can be copied live "
    "(default: backup.online in phlo.yaml, else offline).",
)
@click.option(
    "--skip-space-check",
    is_flag=True,
    help="Start even when the target disk has less free space than the lakehouse holds.",
)
@click.option(
    "--leave-stopped",
    is_flag=True,
    help="Do not start the services again once the backup is made, for a change that needs "
    "them stopped.",
)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured result.")
@require_mutation_authorization("backup.create")
@show.while_working(lambda **_: "Making a backup")
def backup_create(
    target: Path | None,
    reason: str,
    no_upload: bool,
    online: bool | None,
    skip_space_check: bool,
    leave_stopped: bool,
    output_json: bool,
) -> None:
    """Back up the lakehouse of the project in the current directory.

    Offline (the default), writers are stopped while the backup runs and
    started again afterwards. Online, only services that cannot be copied while
    they run are paused, and only while their state is copied. A project without
    containers is always backed up offline. When phlo.yaml
    has a backup.remote block, the finished set is also uploaded there
    (encrypted and object-locked if configured).
    """
    from phlo.backup.checks import check_backup
    from phlo.backup.engine import BackupError, StackError, create_backup
    from phlo.backup.pitr import PitrError

    if online is None:
        online = _backup_config().online
    try:
        result = create_backup(
            Path.cwd(),
            reason=reason,
            target=target,
            progress=show.progress,
            online=online,
            space_check=not skip_space_check,
            services=_services(),
            tables=tables_now,
            restart=not leave_stopped,
        )
    except (BackupError, StackError, PitrError, OSError) as exc:
        _alert_backup_failed(str(exc))
        raise _fail(exc) from exc
    steps.step("Read every file of it")
    show.progress("Checking the backup")
    checked = check_backup(Path.cwd(), result.path)
    if not checked.ok:
        problems = "\n  ".join(checked.problems)
        _alert_backup_failed(problems)
        raise click.ClickException(f"the backup was written but is damaged:\n  {problems}")
    data: dict[str, Any] = {
        "backup_id": result.backup_id,
        "path": str(result.path),
        "mode": result.manifest.get("mode"),
        "paused_services": result.manifest.get("paused_services"),
    }
    uploaded = False
    if not no_upload:
        try:
            uploaded = _upload_if_configured(result.path, data)
        except click.ClickException as exc:
            _alert_backup_failed(exc.message)
            raise
    if output_json:
        show.raw(json_envelope(data=data, warnings=result.warnings))
        return
    show.done(
        f"Backup {result.backup_id} is made",
        {
            "Folder": result.path,
            "Copy": data["remote"]["location"] if uploaded else None,
        },
        next=[
            (f"phlo restore {_restore_name(result.path)}", "bring it back"),
            ("phlo backup list", "see every backup"),
        ],
    )


def _restore_name(set_dir: Path) -> str:
    """What `phlo restore` finds the set by: its id, or its path when it is kept elsewhere."""
    from phlo.backup.engine import DEFAULT_DIR

    inside = set_dir.resolve().parent == (Path.cwd() / DEFAULT_DIR).resolve()
    return set_dir.name if inside else shlex.quote(str(set_dir))


def _upload_if_configured(set_dir: Path, data: dict[str, Any]) -> bool:
    from phlo.backup.remote import RemoteError, configured_store

    try:
        store = configured_store(Path.cwd(), progress=show.progress)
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
@show.while_working(lambda backup, **_: f"Uploading {backup}")
def backup_push(backup: str, output_json: bool) -> None:
    """Upload an existing backup set to backup.remote.

    BACKUP is a backup id from `phlo backup list` or a backup directory.
    """
    from phlo.backup.engine import BackupError, resolve_backup, verify_backup
    from phlo.backup.remote import RemoteError

    store = _remote_store()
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
        show.raw(json_envelope(data=data))
        return
    show.done(
        f"Backup {set_dir.name} is uploaded",
        {"Bucket": f"{store.config.bucket}/{store.prefix}"},
    )


@backup_group.command("list", cls=PhloCommand)
@click.option("--remote", is_flag=True, help="List the sets in backup.remote instead.")
@click.option("--json", "output_json", is_flag=True, help="Emit a structured result.")
def backup_list(remote: bool, output_json: bool) -> None:
    """List the backups under .phlo/backups (or, with --remote, backup.remote), newest first."""
    from phlo.backup.engine import list_backups
    from phlo.backup.remote import RemoteError

    if remote:
        try:
            rows = _remote_store().list_backups()
        except (RemoteError, OSError) as exc:
            raise _fail(exc) from exc
    else:
        rows = list_backups(Path.cwd())
    if output_json:
        show.raw(json_envelope(data={"backups": rows}))
        return
    show.table(
        ["Backup", "Made", "phlo", "Size", "Project", "Why"],
        [
            [
                row["backup_id"],
                show.minute(row.get("created_at")),
                row.get("phlo_version") or "?",
                _size(int(row.get("size_bytes") or 0)),
                None if row.get("own", True) else row.get("project") or "?",
                row.get("reason"),
            ]
            if row.get("readable")
            else [row["backup_id"], None, None, None, None, "its manifest cannot be read"]
            for row in rows
        ],
        empty="No backups yet.",
    )
    first = [("phlo backup create", "make the first one")]
    show.what_next([("phlo restore <backup>", "bring one back")] if rows else first)


@backup_group.command("status", cls=PhloCommand)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured result.")
def backup_status(output_json: bool) -> None:
    """Show how far back you can go, the schedule, and where copies are kept."""
    from phlo.backup.overview import overview
    from phlo.config.project import ProjectConfigError

    try:
        report = overview(Path.cwd())
    except (ProjectConfigError, ValueError) as exc:
        raise _fail(exc) from exc
    if output_json:
        show.raw(json_envelope(data=report))
        return
    sets = [row for row in report["backups"] if row.get("readable")]
    timed, remote = report["schedule"], report["remote"]
    facts: dict[str, str] = {"Newest": "none yet"}
    if sets:
        newest, oldest = sets[0], sets[-1]
        check = newest["checked"]
        said = "not checked" if not check else "checked, and whole" if check["ok"] else "damaged"
        facts = {
            "Newest": f"{show.minute(newest['created_at'])} ({newest['backup_id']}), {said}",
            "Oldest": f"{show.minute(oldest['created_at'])}, {len(sets)} in all",
        }
    on = timed["state"] != "off"
    facts["Schedule"] = f"{timed['schedule']}, {timed['state']}" if on else "none"
    facts["Copies"] = (
        f"{remote['bucket']} at {remote['endpoint']}" if remote else "none away from this machine"
    )
    show.heading("Backups")
    show.line()
    show.facts(facts)
    show.what_next(
        [
            *([] if sets else [("phlo backup create", "make one now")]),
            *([] if on else [("phlo backup schedule enable", "make them on a schedule")]),
            *([] if remote else [("phlo backup remote on", "keep copies in a bucket")]),
        ]
    )


@backup_group.command("verify", cls=PhloCommand)
@click.argument("backup")
@click.option(
    "--remote",
    is_flag=True,
    help="Download the set from backup.remote into .phlo/backups first if it is not local, or damaged.",
)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured result.")
@show.while_working(lambda backup, **_: f"Checking {backup}")
def backup_verify(backup: str, remote: bool, output_json: bool) -> None:
    """Check a backup's manifest and every file digest.

    BACKUP is a backup id from `phlo backup list` or a backup directory.
    """
    from phlo.backup.checks import check_backup
    from phlo.backup.engine import BackupError, resolve_backup

    try:
        set_dir = _fetch_remote(backup) if remote else resolve_backup(Path.cwd(), backup)
        result = check_backup(Path.cwd(), set_dir)
    except BackupError as exc:
        raise _fail(exc) from exc
    data: dict[str, Any] = {
        "backup_id": result.backup_id,
        "path": str(result.path),
        "ok": result.ok,
        "problems": list(result.problems),
    }
    if output_json:
        show.raw(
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
        show.done(f"Backup {result.backup_id} is complete and intact")
        return
    show.failed(f"Backup {result.backup_id} is not whole", {"Problems": "\n".join(result.problems)})
    raise SystemExit(1)


@backup_group.command("run", cls=PhloCommand)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured result.")
@require_mutation_authorization("backup.run")
@show.while_working(lambda **_: "Making the scheduled backup")
def backup_run(output_json: bool) -> None:
    """Run one scheduled backup: create, upload, prune, record the outcome.

    This is what phlo starts when `backup.schedule` says so. It follows phlo.yaml:
    backup.online picks the mode, backup.remote uploads, backup.retention
    prunes. The outcome is written to .phlo/backups/last-run.json.
    """
    from phlo.backup.schedule import run_job

    try:
        record = run_job(
            Path.cwd(), progress=show.progress, services=_services(), tables=tables_now
        )
    except Exception as exc:
        _alert_backup_failed(str(exc), command="Scheduled backup (phlo backup run)")
        raise _fail(exc) from exc
    if output_json:
        show.raw(
            json_envelope(data=record, status=record["status"], warnings=record.get("warnings"))
        )
        return
    if record["status"] == "skipped":
        show.attention("The backup was left out", {"Why": record.get("error")})
        return
    pruned = (record.get("prune") or {}).get("local", {}).get("deleted") or []
    show.done(
        f"Scheduled backup {record['backup_id']} is made",
        {"Kind": record.get("mode"), "Deleted old ones": ", ".join(pruned) or None},
    )


@backup_group.command("prune", cls=PhloCommand)
@click.option("--keep-last", type=click.IntRange(min=1), default=None, help="Keep the newest N.")
@click.option(
    "--keep-days", type=click.IntRange(min=1), default=None, help="Keep sets younger than N days."
)
@click.option("--remote", is_flag=True, help="Also prune sets in backup.remote.")
@click.option("--apply", is_flag=True, help="Delete; without it only show what would go.")
@click.option("--json", "output_json", is_flag=True, help="Emit a structured result.")
@require_mutation_authorization("backup.prune", when=lambda params: bool(params.get("apply")))
def backup_prune(
    keep_last: int | None, keep_days: int | None, remote: bool, apply: bool, output_json: bool
) -> None:
    """Delete backup sets the retention policy no longer keeps.

    The policy is backup.retention in phlo.yaml, or --keep-last/--keep-days.
    A set is kept when any rule keeps it. The newest whole set, sets with an
    unreadable manifest and sets an upgrade can roll back to are always kept.
    A damaged set does not count as one of the newest N. In backup.remote, only
    sets of this project are deleted.
    Archived WAL that no kept base backup needs is removed too.
    """
    from phlo.backup import prune as pruning
    from phlo.backup.pitr import PitrError
    from phlo.backup.remote import RemoteError
    from phlo.backup.stack import StackError
    from phlo.config_schema import BackupRetentionConfig

    config = _backup_config()
    policy = config.retention
    if keep_last is not None or keep_days is not None:
        policy = BackupRetentionConfig(
            keep_last=keep_last,
            keep_days=keep_days,
            remote=remote or bool(policy and policy.remote),
        )
    if policy is None:
        raise click.ClickException(
            "no retention policy: set backup.retention in phlo.yaml "
            "(for example {keep_last: 7, keep_days: 30}) or pass --keep-last/--keep-days"
        )
    store = _remote_store() if (remote or policy.remote) else None
    try:
        result = pruning.prune(Path.cwd(), policy, apply=apply, store=store, progress=show.progress)
    except (RemoteError, StackError, PitrError, OSError) as exc:
        raise _fail(exc) from exc
    if output_json:
        show.raw(json_envelope(data=result, status=None if apply else "planned"))
        return
    rows, gone = [], 0
    for scope in ("local", "remote"):
        section = result.get(scope)
        if section is None:
            continue
        rows += [
            [backup_id, scope, "stays", "; ".join(reasons)]
            for backup_id, reasons in section["keep"].items()
        ]
        for backup_id in section["delete"]:
            locked = (section.get("locked") or {}).get(backup_id)
            gone += not locked
            word = "locked" if locked else "deleted" if apply else "would go"
            rows.append([backup_id, scope, word, None])
    show.table(["Backup", "Where", "What", "Why"], rows, empty="There are no backups.")
    for service, outcome in (result.get("wal") or {}).items():
        show.fact(f"WAL archive of {service}", outcome)
    show.line()
    if apply:
        show.done(f"{show.count(gone, 'backup')} deleted")
    else:
        show.note("Nothing was deleted: this only looked.")
        if gone:
            show.what_next([("phlo backup prune --apply", "delete them")])


backup_group.add_command(remote_group)
for _command in TABLE_COMMANDS:
    backup_group.add_command(_command)


@backup_group.group("schedule", cls=PhloGroup)
def schedule_group() -> None:
    """Make backups on a schedule, for as long as phlo runs. `phlo upkeep` shows it too."""


@schedule_group.command("enable", cls=PhloCommand)
@click.option(
    "--cron",
    "expression",
    default=None,
    help="Cron schedule on the project's clock (default: backup.schedule, else '0 2 * * *').",
)
@click.option(
    "--keep-days",
    type=click.IntRange(min=1),
    default=None,
    help="Also set backup.retention.keep_days: delete backups older than this many days.",
)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured result.")
@require_mutation_authorization("backup.schedule")
def schedule_enable(expression: str | None, keep_days: int | None, output_json: bool) -> None:
    """Make backups on a schedule, and record it as backup.schedule in phlo.yaml."""
    config = _backup_config()
    on_machine = load_project_model(Path.cwd()).host
    try:
        done = turn_on_schedule(expression or config.schedule or "0 2 * * *")
        if keep_days is not None:
            kept = config.retention.model_dump(exclude_none=True) if config.retention else {}
            set_backup_setting("retention", {**kept, "keep_days": keep_days})
    except (ValueError, OSError) as exc:
        raise _fail(exc) from exc
    if output_json:
        show.raw(json_envelope(data=done, warnings=[done["warning"]] if done["warning"] else None))
        return
    show.done(
        "Backups are made on a schedule",
        {
            "When": _when(done["schedule"]),
            "By": done["by"],
            "Kept": "every one: no backup.retention is set, such as {keep_last: 7, keep_days: 30}"
            if config.retention is None and keep_days is None
            else None,
        },
        next=[
            *(
                [("phlo deploy HEAD", "tell the machine, once phlo.yaml is committed")]
                if on_machine
                else []
            ),
            ("phlo backup schedule status", "see how the last one went"),
        ],
    )
    if done["warning"]:
        show.warning(done["warning"])


_HOW_THE_SCHEDULE_GOES = {
    "ok": "Backups are made on a schedule",
    "never_run": "Backups are scheduled, and none was made yet",
    "missed": "The last scheduled backup was not made",
    "failed": "The last scheduled backup failed",
}


def _when(expression: str) -> str:
    from phlo import cron

    return f"{cron.in_words(expression) or expression} ({project_timezone(Path.cwd()).key})"


def _on_the_projects_clock(moment: str) -> str:
    zone = project_timezone(Path.cwd())
    return datetime.fromisoformat(moment).astimezone(zone).strftime("%d %b %Y %H:%M")


def turn_on_schedule(expression: str) -> dict[str, Any]:
    """Set when backups are made, and see to it that this computer makes them."""
    from phlo import cron
    from phlo.backup import schedule

    root = Path.cwd()
    project = load_project_model(root)
    expression = cron.parse(expression).expression
    if project.host:
        schedule.end(root)  # The tables that this computer has are not the live ones.
        set_backup_setting("schedule", expression)
        return {
            "schedule": expression,
            "by": f"the machine {project.host.name}",
            "warning": None,
        }
    if not project.helper:
        raise user_error(
            "phlo does nothing by itself in this project: phlo.yaml says `helper: false`",
            details=[
                "Take that out, or have a scheduler of your own run `phlo backup run`.",
            ],
        )
    set_backup_setting("schedule", expression)
    return {"schedule": expression, "by": "phlo", "warning": schedule.begin(root)}


def turn_off_schedule() -> bool:
    """Make no more backups by itself. Returns whether it did."""
    from phlo.backup import schedule

    scheduled = _backup_config().schedule is not None
    schedule.end(Path.cwd())
    set_backup_setting("schedule", None)
    return scheduled


@schedule_group.command("disable", cls=PhloCommand)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured result.")
@require_mutation_authorization("backup.schedule")
def schedule_disable(output_json: bool) -> None:
    """Take the schedule out of phlo.yaml. The backups that were made stay."""
    on_machine = load_project_model(Path.cwd()).host
    removed = turn_off_schedule()
    if output_json:
        show.raw(json_envelope(data={"removed": removed}))
        return
    show.done(
        "The backup schedule is off" if removed else "Nothing changed: there was no schedule",
        {"Still": f"{on_machine.name} makes them until it has this setting"}
        if on_machine and removed
        else {},
        next=[("phlo deploy HEAD", "tell the machine, once phlo.yaml is committed")]
        if on_machine and removed
        else [],
    )


@schedule_group.command("status", cls=PhloCommand)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured result.")
def schedule_status(output_json: bool) -> None:
    """Show the schedule, the next run and whether the last run succeeded."""
    from phlo.backup.overview import schedule_report

    report = schedule_report(Path.cwd(), _backup_config())
    if output_json:
        show.raw(json_envelope(data=report))
        return
    if report["state"] == "off":
        why = report["why_not"]
        show.line(f"There is no backup schedule. {why}." if why else "There is no backup schedule.")
        if not why:
            show.what_next([("phlo backup schedule enable", "turn one on")])
        return
    on_machine = load_project_model(Path.cwd()).host
    away = on_machine and not on_host(Path.cwd())
    last = {} if away else report.get("last_run") or {}
    named = f" ({last['backup_id']})" if last.get("backup_id") else ""
    show.answer(
        "!" if report.get("problem") or last.get("error") else "✓",
        _HOW_THE_SCHEDULE_GOES["ok" if away else report["state"]],
        {
            "When": _when(report["schedule"]),
            "By": report["by"],
            "Next": _on_the_projects_clock(report["next_run"]),
            "Last": f"{last.get('status')}, {_on_the_projects_clock(last['finished_at'])}{named}"
            if last
            else None,
            "Error": last.get("error"),
            "Problem": None if away else report.get("problem"),
        },
        next=[("phlo host run -- phlo backup schedule status", "see how the last one went")]
        if away
        else [],
    )


@backup_group.group("pitr", cls=PhloGroup)
def pitr_group() -> None:
    """Point-in-time recovery for PostgreSQL (WAL archiving); off by default."""


def _apply_pitr(enabled: bool) -> dict[str, Any]:
    from phlo.backup.stack import ComposeStack, StackError
    from phlo.cli.commands.services.utils import _regenerate_compose
    from phlo.config.project import runs_without_containers
    from phlo.config.project_file import read_project_document
    from phlo.plugins.compose.backup import pitr_capable
    from phlo.plugins.discovery.services import ServiceDiscovery

    if runs_without_containers(Path.cwd()):
        raise user_error(
            "Point-in-time recovery needs PostgreSQL in a container, and this project runs "
            "without containers. Take backups on a schedule instead.",
            reason_code="pitr_needs_containers",
            run="phlo backup schedule enable",
        )
    discovery = ServiceDiscovery()
    capable = pitr_capable(list(discovery.discover().values()))
    if enabled and not capable:
        raise click.ClickException(
            "no installed service can archive its write-ahead log for point-in-time recovery"
        )
    set_backup_setting("pitr", True if enabled else None)
    config = read_project_document(Path.cwd())
    phlo_dir = Path.cwd() / ".phlo"
    _regenerate_compose(discovery, config, phlo_dir)
    stack = ComposeStack(Path.cwd())
    running = stack.running_services()
    recreated = [name for name in capable if name in running]
    try:
        if recreated:
            show.progress(f"Recreating {', '.join(recreated)} with the new settings")
            stack.up(recreated)
    except StackError as exc:
        raise _fail(exc) from exc
    return {"enabled": enabled, "services": capable, "recreated": recreated}


@pitr_group.command("enable", cls=PhloCommand)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured result.")
@require_mutation_authorization("backup.pitr")
def pitr_enable(output_json: bool) -> None:
    """Archive PostgreSQL's WAL so `phlo restore --to TIME` can recover to a moment.

    Sets backup.pitr in phlo.yaml, renders the archive settings and recreates
    PostgreSQL if it is running. Recovery reaches back to the oldest backup set
    taken while archiving is on, so take one after enabling it.
    """
    data = _apply_pitr(True)
    if output_json:
        show.raw(json_envelope(data=data))
        return
    show.done(
        "PostgreSQL can go back to any moment from the next backup on",
        {
            "Archives": ", ".join(data["services"]),
            "Starts": None if data["recreated"] else "with the next phlo services start",
        },
        next=[("phlo backup create", "make the backup that it starts from, now")],
    )


@pitr_group.command("disable", cls=PhloCommand)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured result.")
@require_mutation_authorization("backup.pitr")
def pitr_disable(output_json: bool) -> None:
    """Stop archiving WAL. The archive volume and base backups are left in place."""
    data = _apply_pitr(False)
    if output_json:
        show.raw(json_envelope(data=data))
        return
    show.done("WAL archiving is off", note="the archives and backups that exist stay")


@pitr_group.command("status", cls=PhloCommand)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured result.")
def pitr_status(output_json: bool) -> None:
    """Show each archiving service's archive and the window recovery can reach."""
    from phlo.backup import capabilities, pitr
    from phlo.backup.engine import list_backups
    from phlo.backup.stack import ComposeStack, StackError

    try:
        stack = ComposeStack(Path.cwd())
        declared = capabilities.pitr_services(stack)
        running = set(stack.running_services())
        rows = []
        bases = [row for row in list_backups(Path.cwd()) if row.get("readable")]
        for service, archive in declared.items():
            row: dict[str, Any] = {"service": service, "archive": archive}
            if service in running:
                row.update(pitr.archive_status(stack, service, archive))
            else:
                row["state"] = "not running"
            with_base = [b for b in bases if service in (b.get("pitr_base") or [])]
            row["oldest_base"] = with_base[-1]["created_at"] if with_base else None
            row["base_backups"] = len(with_base)
            rows.append(row)
    except (StackError, RuntimeError) as exc:
        raise _fail(exc) from exc
    data = {"enabled": _backup_config().pitr.enabled, "services": rows}
    if output_json:
        show.raw(json_envelope(data=data))
        return
    if not rows:
        show.line("Point-in-time recovery is off.")
        show.what_next([("phlo backup pitr enable", "turn it on")])
        return
    for row in rows:
        show.heading(row["service"], f"archive {row['archive']}")
        if row.get("state") == "not running":
            show.line("  It is not running.")
            continue
        failures = f"{row.get('failed_count')}, last {row.get('last_failed_wal')}"
        show.facts(
            {
                "Segments": f"{row['segments']} ({row['size_kb']} KB)",
                "Last archived": f"{row.get('last_archived_wal') or 'none'} at "
                f"{row.get('last_archived_time') or '-'}",
                "Failures": failures if row.get("failed_count") else None,
                "Goes back to": f"{row['oldest_base']} ({row['base_backups']} base backups)"
                if row["oldest_base"]
                else "nothing yet: it needs a backup to start from",
            }
        )
        if not row["oldest_base"]:
            show.what_next([("phlo backup create", "make that backup")])


@click.command("restore", cls=PhloCommand)
@click.argument("backup", required=False)
@click.option(
    "--to",
    "to_time",
    default=None,
    help="Recover PostgreSQL's databases to this moment (ISO 8601; UTC if no offset) "
    "from the archived WAL instead of restoring a whole set.",
)
@click.option(
    "--table",
    "tables",
    multiple=True,
    metavar="NAME",
    help="Restore only this table, as schema.table, and leave everything else running. "
    "Repeat it for more tables.",
)
@click.option(
    "--as",
    "as_name",
    metavar="NAME",
    default=None,
    help="With --table: put the backup's table beside the one of now, under this name.",
)
@click.option("--service", default=None, help="With --to: the WAL-archiving service to recover.")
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
    help="Download the set from backup.remote into .phlo/backups first if it is not local, or damaged.",
)
@click.option(
    "--keep-current",
    is_flag=True,
    help="Back up what is there now first, so that you can come back to it.",
)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured result.")
@require_mutation_authorization("restore", when=lambda params: bool(params.get("confirm")))
@show.while_working(
    lambda backup, confirm, **_: f"Restoring {backup or 'the database'}" if confirm else None
)
def restore_cmd(
    backup: str | None,
    to_time: str | None,
    tables: tuple[str, ...],
    as_name: str | None,
    service: str | None,
    confirm: str | None,
    no_restart: bool,
    remote: bool,
    keep_current: bool,
    output_json: bool,
) -> None:
    """Restore a backup into this project's stack, replacing its current data.

    BACKUP is a backup id from `phlo backup list` or a backup directory.
    Without --confirm the command only verifies the backup and says what a
    restore would replace.

    With --to TIME (and backup.pitr on) PostgreSQL's databases are recovered to
    that moment instead: the newest base backup taken before it is unpacked and
    the archived WAL replayed up to TIME. Only PostgreSQL changes. --confirm
    takes the id of the base backup the preview names.

    With --table only that table becomes what it is in the backup. The backup is
    opened beside the project for it, so every service keeps running. --as makes
    a table of another name, and replaces nothing.
    """
    if as_name and not tables:
        raise click.UsageError("--as goes with --table.")
    if tables and (to_time is not None or no_restart):
        raise click.UsageError(
            "--table goes with a BACKUP, and nothing stops for it: leave out --to and --no-restart."
        )
    if to_time is not None:
        if backup or remote or keep_current:
            raise click.ClickException(
                "--to picks its own base backup and keeps the current data as a copy; "
                "do not name BACKUP, --remote or --keep-current"
            )
        _restore_to_time(to_time, service, confirm, not no_restart, output_json)
        return
    if service:
        raise click.UsageError("--service goes with --to: a backup is restored whole.")
    if not backup:
        raise click.ClickException("name the BACKUP to restore, or pass --to TIME")
    from phlo.backup.engine import (
        BackupError,
        StackError,
        resolve_backup,
        restore_backup,
    )

    try:
        set_dir = _fetch_remote(backup) if remote else resolve_backup(Path.cwd(), backup)
    except BackupError as exc:
        raise _fail(exc) from exc
    if tables:
        _services()  # Refuses a stack whose data is partly outside its containers.
        restore_tables(
            set_dir,
            tables,
            as_name,
            confirm=confirm,
            keep_current=(lambda: _keep_current(set_dir, set_dir.name)) if keep_current else None,
            restore_name=_restore_name(set_dir),
            progress=show.progress,
            output_json=output_json,
        )
        return
    if not confirm:
        _preview_restore(set_dir, keep_current, output_json)
        return
    kept = None
    services = _services()
    try:
        if keep_current:
            kept = _keep_current(set_dir, confirm)
        result = restore_backup(
            Path.cwd(),
            set_dir,
            confirm=confirm,
            restart=not no_restart,
            progress=show.progress,
            services=services,
        )
    except (BackupError, StackError) as exc:
        raise _fail(exc) from exc
    data = {
        "backup_id": result.backup_id,
        "kept_backup_id": kept,
        "restarted": list(result.restarted),
        "evidence": result.evidence,
    }
    if output_json:
        show.raw(json_envelope(data=data, warnings=result.warnings))
        return
    show.done(
        f"Backup {result.backup_id} is back",
        {
            "Checked": "every file is back"
            if services is not None
            else "row counts and content digests match",
            "What was there": f"in backup {kept}" if kept else None,
            "Services": None if result.restarted else "stopped",
        },
        next=[] if result.restarted else [("phlo services start", "start them")],
    )


def _preview_restore(set_dir: Path, keep_current: bool, output_json: bool) -> None:
    """Check the backup and say what a restore would replace."""
    from phlo.backup.engine import verify_backup

    verification = verify_backup(set_dir)
    if not verification.ok or verification.manifest is None:
        raise click.ClickException(
            "the backup failed verification:\n  " + "\n  ".join(verification.problems)
        )
    manifest = verification.manifest
    parts = manifest["parts"]
    keep = " --keep-current" if keep_current else ""
    summary = {
        "backup_id": verification.backup_id,
        "created_at": manifest.get("created_at"),
        "databases": sorted(((parts.get("postgres") or {}).get("databases") or {}).keys()),
        "volumes": sorted(((parts.get("volumes") or {}).get("volumes") or {}).keys()),
        "project_paths": [entry["path"] for entry in parts["project"].get("paths") or []],
        "confirm_with": (
            f"phlo restore {_restore_name(set_dir)} --confirm {verification.backup_id}{keep}"
        ),
    }
    if output_json:
        show.raw(json_envelope(data=summary, status="planned"))
        return
    stack = manifest.get("containers", True)
    show.heading(
        f"Backup {summary['backup_id']}", f"from {show.minute(summary['created_at'])}, intact"
    )
    show.line("Bringing it back stops every service and replaces, in this project:\n")
    show.facts(
        {
            "Databases": ", ".join(summary["databases"]) if stack else None,
            "Volumes": (", ".join(summary["volumes"]) or "none") if stack else None,
            "Files": ", ".join(summary["project_paths"]),
        }
    )
    show.what_next([(summary["confirm_with"], "go ahead")])


def _keep_current(set_dir: Path, confirm: str) -> str:
    """Back up what is there now, before ``set_dir`` replaces it; return the new backup's id."""
    from phlo.backup.checks import check_backup
    from phlo.backup.engine import BackupError, create_backup

    if confirm != set_dir.name:
        raise BackupError(f"confirm with the backup id {set_dir.name}")
    checked = check_backup(Path.cwd(), set_dir)
    if not checked.ok:
        raise BackupError(
            "the backup is damaged and was not restored:\n  " + "\n  ".join(checked.problems)
        )
    steps.step("Back up what is there now")
    show.progress("Backing up what is there now")
    current = create_backup(
        Path.cwd(),
        reason=f"before going back to {set_dir.name}",
        progress=show.progress,
        services=_services(),
        tables=tables_now,
    )
    if not (read := check_backup(Path.cwd(), current.path)).ok:
        raise BackupError(
            "the backup of what is there now is damaged, so nothing was restored:\n  "
            + "\n  ".join(read.problems)
        )
    return current.backup_id


def _restore_to_time(
    to_time: str, service: str | None, confirm: str | None, restart: bool, output_json: bool
) -> None:
    from phlo.backup import pitr, recovery
    from phlo.backup.engine import BackupError
    from phlo.backup.stack import StackError

    try:
        plan = recovery.plan_recovery(Path.cwd(), to_time, service=service)
    except (pitr.PitrError, BackupError, StackError) as exc:
        raise _fail(exc) from exc
    summary = plan.to_dict()
    summary["confirm_with"] = (
        f"phlo restore --to {plan.target.isoformat()} --confirm {plan.backup_id}"
    )
    if not confirm:
        if output_json:
            show.raw(json_envelope(data=summary, status="planned"))
            return
        show.heading(f"Bring {plan.service} back to {show.minute(plan.target)}")
        show.line()
        show.facts(
            {
                "From": f"backup {plan.backup_id} (taken {summary['base_finished_at']}) and "
                "the archived WAL",
                "Stops": "every service",
                "Replaces": f"{plan.service}'s databases; a copy of the data volume is kept",
                "Other volumes": "stay as they are",
            }
        )
        show.what_next([(summary["confirm_with"], "go ahead")])
        return
    if confirm != plan.backup_id:
        raise click.ClickException(
            f"confirm with the base backup id {plan.backup_id}: {summary['confirm_with']}"
        )
    try:
        result = recovery.restore_to_time(Path.cwd(), plan, restart=restart, progress=show.progress)
    except (pitr.PitrError, BackupError, StackError) as exc:
        raise _fail(exc) from exc
    data = {
        "service": result.service,
        "target_time": result.target_time,
        "base_backup": result.backup_id,
        "kept_volumes": list(result.kept_volumes),
        "restarted": list(result.restarted),
        "evidence": result.evidence,
    }
    if output_json:
        show.raw(json_envelope(data=data))
        return
    last = result.evidence.get("last_transaction")
    show.done(
        f"{result.service} is back at {result.target_time}",
        {
            "Last change in it": last,
            "What was there": f"in volume {', '.join(result.kept_volumes)}",
            "Services": None if result.restarted else "stopped",
        },
        next=[] if result.restarted else [("phlo services start", "start them")],
    )
