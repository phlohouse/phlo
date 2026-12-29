"""`phlo upgrade plan|apply|rollback|status`: upgrade a lakehouse in place.

The commands re-run themselves under the target release in an isolated
``uv tool run`` environment, because apply replaces the project's own
environment. Run them from the project directory.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from dataclasses import asdict
from pathlib import Path
from typing import Any

import click

from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.contract import PhloCommand, PhloGroup
from phlo.cli.output import (
    echo_forwarded_json,
    json_envelope,
    json_option,
    report,
    user_error,
)
from phlo.hostjobs import steps
from phlo.hostjobs.lines import JSON_LINES_ENV

_RELAUNCHED = "--relaunched"


def _say(message: str) -> None:
    """Beside the answer, so that whoever follows a --json run sees how it goes too."""
    steps.part(message)
    click.echo(message, err=True)


def _context(output_json: bool):
    from phlo.upgrade.engine import UpgradeContext

    return UpgradeContext(
        root=Path.cwd(),
        report=(lambda message: _say(message))
        if output_json
        else (lambda message: click.echo(f"• {message}")),
    )


def _forward(argv: list[str], env: dict[str, str]) -> int:
    """Relay another phlo's ``--json`` run: its lines as they come, its result at the end."""
    with tempfile.TemporaryFile("w+", encoding="utf-8") as answer:
        with subprocess.Popen(
            argv, env=env, stdout=answer, stderr=subprocess.PIPE, text=True, encoding="utf-8"
        ) as process:
            failure = ""
            while True:
                try:
                    for line in process.stderr or ():
                        if line.startswith("{") and '"errors"' in line:
                            failure = line
                        else:
                            click.echo(line, nl=False, err=True)
                    break
                except KeyboardInterrupt:
                    # The other one hears it too, puts things right and says so. Wait for that.
                    continue
        answer.seek(0)
        echo_forwarded_json(answer.read(), failure)
    return process.returncode


def _relaunch(packages: dict[str, str]) -> None:
    """Run this same command again from an isolated environment of the target release."""
    from phlo.upgrade.engine import UpgradeError

    if click.get_current_context().find_root().meta.get(_RELAUNCHED):
        raise UpgradeError(
            "the isolated upgrade environment does not match the target release",
            hint="check that uv can install the target phlo packages",
        )
    # uv's own choice can be a Python too new for phlo's dependencies. This one runs phlo.
    python = f"{sys.version_info.major}.{sys.version_info.minor}"
    argv = ["uv", "tool", "run", "--python", python]
    argv += ["--from", f"phlo[defaults]=={packages['phlo']}"]
    for name, version in sorted(packages.items()):
        if name != "phlo":
            argv += ["--with", f"{name}=={version}"]
    args = sys.argv[1:]
    at = args.index("upgrade") + 1 if "upgrade" in args else 0
    argv += ["phlo", *args[:at], _RELAUNCHED, *args[at:]]
    env = {key: value for key, value in os.environ.items() if key != "VIRTUAL_ENV"}
    # The other one does the work from here, so the steps are its own.
    env.pop(steps.WHOSE_ENV, None)
    try:
        if "--json" in args:
            # The JSON result must pass through this command's own output, which
            # the CLI contract reads, not straight to the terminal. What it says
            # on the way passes through as it comes.
            code = _forward(argv, {**env, JSON_LINES_ENV: "1"})
        else:
            code = subprocess.call(argv, env=env)
    except FileNotFoundError as exc:
        raise UpgradeError(
            "phlo upgrade needs uv on PATH", hint="install uv: https://docs.astral.sh/uv/"
        ) from exc
    raise SystemExit(code)


def _fail(exc: Exception, output_json: bool) -> None:
    hint = getattr(exc, "hint", None)
    if output_json:
        click.echo(json_envelope(status="failed", errors=[str(exc), *([hint] if hint else [])]))
        raise SystemExit(1)
    raise click.ClickException(f"{exc}" + (f"\nNext: {hint}" if hint else ""))


def _emit(data: dict[str, Any], status: str) -> None:
    click.echo(json_envelope(data=data, status=status))


@click.group("upgrade", cls=PhloGroup)
@click.option(
    _RELAUNCHED,
    "relaunched",
    is_flag=True,
    hidden=True,
    help="Internal: set when phlo upgrade re-runs itself as the target release.",
)
@click.pass_context
def upgrade_group(ctx: click.Context, relaunched: bool = False) -> None:
    """Upgrade this lakehouse to a newer Phlo release, with backup and rollback.

    `plan` shows exactly what will change and changes nothing. `apply` backs the
    lakehouse up, installs the new packages, updates generated service files,
    restarts the stack, runs data migrations and checks every table, and
    rolls all of it back if anything fails. `rollback` returns an applied
    upgrade to where it started, from the same backup.
    """
    # Set when this process is already the isolated target release, so a
    # mismatch is reported instead of relaunching again.
    ctx.find_root().meta[_RELAUNCHED] = relaunched


def _print_plan(plan: Any) -> None:
    """The reviewable part of a plan: packages, images, phlo.yaml and generated files."""
    click.echo(f"\nUpgrade {plan.token}: phlo {plan.from_version} -> {plan.to_version}\n")
    click.echo("Packages:")
    for name in sorted(set(plan.current) | set(plan.target)):
        before, after = plan.current.get(name, "-"), plan.target.get(name, "-")
        if before != after:
            click.echo(f"  {name}: {before} -> {after}")
    images = {name: pair for name, pair in plan.images.items() if pair[0] != pair[1]}
    if images:
        click.echo("Images:")
        for name, (before, after) in images.items():
            click.echo(f"  {name}: {before} -> {after}")
    for service, change in plan.major_changes.items():
        click.echo(
            f"{service} {change['from']} -> {change['to']}: apply reloads its data from the "
            "backup into a new data directory and keeps the old one as a "
            "volume named <volume>-before-<backup id>"
        )
    if plan.config:
        click.echo(
            f"phlo.yaml format {plan.config['from_version']} -> {plan.config['to_version']}:"
        )
        for step in plan.config["steps"]:
            click.echo(f"  {step['summary']}")
        if not plan.config["steps"]:
            click.echo("  no setting changes; only format_version is added")
        click.echo(plan.config["diff"], nl=False)
    if plan.domains:
        click.echo(
            "A folder for each domain, in domains/ (see every line first: phlo migrate domains):"
        )
        for old, new in plan.domains["moves"].items():
            click.echo(f"  {old} -> {new}")
        for title in ("added", "changed", "removed"):
            for path in plan.domains[title]:
                click.echo(f"  {title}: {path}")
    if plan.stack_changes:
        click.echo("Generated files:")
        for change in plan.stack_changes:
            click.echo(f"  {change['state']}: {change['path']}")


_NOTES_SHOWN = 10


def _print_whats_new(notes: dict[str, Any] | None) -> None:
    """The release notes, cut to what fits a terminal."""
    if not notes:
        return
    click.echo("\nWhat's new in phlo:")
    if notes["problem"]:
        click.echo(f"  {notes['problem']}")
    for section in notes["sections"]:
        click.echo(f"\n  {section['name']} ({section['count']})")
        for note in section["notes"][:_NOTES_SHOWN]:
            about = f"{', '.join(note['about'])}: " if note["about"] else ""
            click.echo(f"    - {about}{note['text']}")
        if section["count"] > _NOTES_SHOWN:
            click.echo(f"    and {section['count'] - _NOTES_SHOWN} more")
    if notes["left_out"]:
        click.echo(
            f"\n  Left out: {notes['left_out']} about tools this project does not have, "
            "or about how phlo is made."
        )
    if notes["link"]:
        click.echo(f"  Every change: {notes['link']}")


def _plan_packages(to_version: str | None, output_json: bool) -> None:
    """The plan of a lakehouse without containers: its packages, and what is new."""
    from phlo.upgrade.engine import UpgradeError
    from phlo.upgrade.overview import note_newest
    from phlo.upgrade.packages import installed_phlo, plan_packages

    if to_version:
        raise user_error(
            "without containers, pyproject.toml chooses the version",
            run="phlo upgrade plan",
        )
    root = Path.cwd()
    try:
        plan = plan_packages(root, _context(output_json).report)
    except UpgradeError as exc:
        _fail(exc, output_json)
        return
    release = plan["to"] if plan else installed_phlo(root) or ""
    note_newest(root, release)
    if output_json:
        _emit(plan or {"release": release}, "planned" if plan else "up_to_date")
        return
    if not plan:
        click.echo("Every package is the newest already.")
        return
    click.echo(f"\nphlo {plan['from']} -> {plan['to']}\n\nPackages:")
    for move in plan["packages"]:
        click.echo(f"  {move['name']}: {move['before'] or '-'} -> {move['after'] or '-'}")
    _print_whats_new(plan["whats_new"])
    click.echo(
        "\nNothing is installed yet. The upgrade makes a backup first."
        f"\nUpgrade with: phlo upgrade packages {plan['token']}"
    )


@upgrade_group.command("plan", cls=PhloCommand)
@click.option("--to", "to_version", help="Release to upgrade to (default: the latest).")
@click.option(
    "--allow-untested-path",
    is_flag=True,
    help="Upgrade more than two release lines at once, which releases are not tested for.",
)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured command result.")
def plan_cmd(
    to_version: str | None, allow_untested_path: bool = False, output_json: bool = False
) -> None:
    """Review an upgrade, with what is new in phlo, without changing anything."""
    from phlo.config.project import runs_without_containers
    from phlo.upgrade.engine import DriverMismatch, NothingNewer, UpgradeError, plan_upgrade
    from phlo.upgrade.overview import keep_whats_new, note_newest

    if runs_without_containers(Path.cwd()):
        _plan_packages(to_version, output_json)
        return
    context = _context(output_json)
    try:
        plan = plan_upgrade(context, to=to_version, allow_untested_path=allow_untested_path)
        if not to_version:
            note_newest(context.root, plan.to_version)
        context.report("Reading what is new")
        notes = keep_whats_new(context.root, plan.token)
    except NothingNewer as exc:
        if not to_version:
            note_newest(context.root, exc.version)
        if output_json:
            _emit({"release": exc.version}, "up_to_date")
        else:
            click.echo(f"Already on phlo {exc.version}; nothing to upgrade.")
        return
    except DriverMismatch as exc:
        try:
            _relaunch(exc.packages)
        except UpgradeError as relaunch_exc:
            _fail(relaunch_exc, output_json)
        return
    except UpgradeError as exc:
        _fail(exc, output_json)
        return

    if output_json:
        _emit(
            {**plan.to_dict(), "whats_new": notes},
            "planned" if not plan.blockers else "blocked",
        )
        return
    _print_plan(plan)
    _print_whats_new(notes)
    click.echo(
        "Services to restart: " + (", ".join(plan.running_services) or "none (stack is stopped)")
    )
    if plan.migrations:
        click.echo("Data migrations run before start: " + ", ".join(plan.migrations))
    if plan.untested_path:
        click.echo(
            f"\nWarning: untested upgrade path, accepted with --allow-untested-path: {plan.untested_path}"
        )
    if plan.blockers:
        click.echo("\nBlocked; resolve these and plan again:")
        for blocker in plan.blockers:
            click.echo(f"  - {blocker}")
        raise SystemExit(1)
    click.echo(
        "\nApply takes a lakehouse backup first and rolls back automatically if anything fails."
        f"\nApply with: phlo upgrade apply {plan.token}"
    )


@upgrade_group.command("apply", cls=PhloCommand)
@click.argument("token", required=False)
@click.option(
    "--no-rollback",
    is_flag=True,
    help="On failure, leave the stack as it is for diagnosis instead of rolling back.",
)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured command result.")
@require_mutation_authorization("upgrade.apply")
def apply_cmd(token: str | None, no_rollback: bool, output_json: bool = False) -> None:
    """Apply a planned upgrade (default: the latest plan)."""
    from phlo.upgrade.engine import DriverMismatch, UpgradeError, apply_upgrade, load_plan

    ctx = _context(output_json)
    try:
        plan = load_plan(ctx.root, token)
        journal = apply_upgrade(ctx, plan.token, rollback_on_failure=not no_rollback)
    except DriverMismatch as exc:
        try:
            _relaunch(exc.packages)
        except UpgradeError as relaunch_exc:
            _fail(relaunch_exc, output_json)
        return
    except UpgradeError as exc:
        _fail(exc, output_json)
        return
    if output_json:
        _emit(journal.to_dict(), "applied")
        return
    click.echo(
        f"\nUpgraded to phlo {plan.to_version}. Backup {journal.backup_id} is kept."
        f"\nTo go back: phlo upgrade rollback {plan.token} --confirm {plan.token}"
    )


@upgrade_group.command("rollback", cls=PhloCommand)
@click.argument("token")
@click.option(
    "--confirm",
    required=True,
    help="The upgrade token again. Rollback discards data written since the upgrade began.",
)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured command result.")
@require_mutation_authorization("upgrade.rollback")
def rollback_cmd(token: str, confirm: str, output_json: bool = False) -> None:
    """Return an applied or failed upgrade to its starting point."""
    from phlo.upgrade.engine import DriverMismatch, UpgradeError, load_plan, rollback_upgrade

    ctx = _context(output_json)
    try:
        plan = load_plan(ctx.root, token)
        journal = rollback_upgrade(ctx, plan.token, confirm=confirm)
    except DriverMismatch as exc:
        try:
            _relaunch(exc.packages)
        except UpgradeError as relaunch_exc:
            _fail(relaunch_exc, output_json)
        return
    except UpgradeError as exc:
        _fail(exc, output_json)
        return
    if output_json:
        _emit(journal.to_dict(), "rolled_back")
        return
    click.echo(f"\nRolled back to phlo {plan.from_version}. {journal.left_down()}".rstrip())


@upgrade_group.command("packages", cls=PhloCommand)
@click.argument("token", required=False)
@json_option
@require_mutation_authorization("upgrade.packages")
def packages_cmd(token: str | None, output_json: bool) -> None:
    """Upgrade a lakehouse that runs without containers, such as a puddle.

    It backs the lakehouse up, installs the newest packages that the project
    accepts, and starts the services again. If a step fails, the packages of
    before come back. `phlo upgrade plan` shows them first, with what is new,
    and gives a token that installs exactly what it showed.

    Examples:
        phlo upgrade packages
    """
    from phlo.config.project import runs_without_containers
    from phlo.upgrade.engine import UpgradeError
    from phlo.upgrade.overview import note_newest
    from phlo.upgrade.packages import upgrade_packages

    if not runs_without_containers(Path.cwd()):
        raise user_error("this lakehouse runs in containers", run="phlo upgrade plan")
    try:
        done = upgrade_packages(Path.cwd(), lambda line: click.echo(line, err=output_json), token)
    except UpgradeError as exc:
        _fail(exc, output_json)
        return
    note_newest(Path.cwd(), done.after)
    if not done.changed:
        said = "Every package is the newest already."
    elif done.before == done.after:
        said = f"Installed {done.changed} newer packages. phlo itself stays at {done.after}."
    else:
        said = f"Upgraded phlo from {done.before} to {done.after}."
    report(said, output_json=output_json, **asdict(done))


@upgrade_group.command("status", cls=PhloCommand)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured command result.")
def status_cmd(output_json: bool = False) -> None:
    """List planned, applied and rolled-back upgrades.

    With --json it also says which release is installed and what the open plan changes.
    """
    from phlo.upgrade.engine import upgrade_history

    if output_json:
        from phlo.upgrade.overview import overview

        _emit(overview(Path.cwd()), "ok")
        return
    history = upgrade_history(Path.cwd())
    if not history:
        click.echo("No upgrades planned.")
        return
    for item in history:
        click.echo(
            f"{item['token']}  phlo {item['from']} -> {item['to']}  {item['state']}"
            f"  (planned {item['created_at']})"
        )
