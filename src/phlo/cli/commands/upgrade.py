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
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

import click

from phlo.cli import show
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


def _context():
    from phlo.upgrade.engine import UpgradeContext

    # The steps are the engine's own. This is what each one says of itself.
    return UpgradeContext(
        root=Path.cwd(), report=lambda message: show.progress(message, step=False)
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
                            show.raw(line, nl=False, err=True)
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
            show.leave()  # The other one shows its own.
            code = subprocess.call(argv, env=env)
    except FileNotFoundError as exc:
        raise UpgradeError(
            "phlo upgrade needs uv on PATH", hint="install uv: https://docs.astral.sh/uv/"
        ) from exc
    raise SystemExit(code)


def _fail(exc: Exception, output_json: bool) -> None:
    hint = getattr(exc, "hint", None)
    if output_json:
        show.raw(json_envelope(status="failed", errors=[str(exc), *([hint] if hint else [])]))
        raise SystemExit(1)
    raise click.ClickException(f"{exc}" + (f"\n{hint}" if hint else ""))


def _emit(data: dict[str, Any], status: str) -> None:
    show.raw(json_envelope(data=data, status=status))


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
    """Upgrade this lakehouse to a newer phlo release, with backup and rollback.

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
    show.heading(f"phlo {plan.from_version} to {plan.to_version}", plan.token)
    show.line()
    _print_versions(
        "package",
        {
            name: (plan.current.get(name, "-"), plan.target.get(name, "-"))
            for name in sorted(set(plan.current) | set(plan.target))
        },
    )
    _print_versions("image", plan.images)
    for service, change in plan.major_changes.items():
        show.line(
            f"{service} {change['from']} to {change['to']}: apply reloads its data from the "
            "backup into a new data directory and keeps the old one as a "
            "volume named <volume>-before-<backup id>"
        )
        show.line()
    if plan.config:
        show.heading(
            f"phlo.yaml format {plan.config['from_version']} to {plan.config['to_version']}"
        )
        for step in plan.config["steps"]:
            show.line(f"  {step['summary']}")
        if not plan.config["steps"]:
            show.line("  No setting changes. Only format_version is added.")
        show.raw(plan.config["diff"])
    if plan.domains:
        show.heading(
            "A folder for each domain, in domains/", "phlo migrate domains shows each line"
        )
        for old, new in plan.domains["moves"].items():
            show.line(f"  {old} to {new}")
        for title in ("added", "changed", "removed"):
            for path in plan.domains[title]:
                show.line(f"  {title}: {path}")
        show.line()
    if plan.stack_changes:
        show.table(
            ("Generated file", "Change"),
            [(change["path"], change["state"]) for change in plan.stack_changes],
        )
        show.line()


def _print_versions(what: str, versions: Mapping[str, Sequence[str]]) -> None:
    changed = [(name, *pair) for name, pair in versions.items() if pair[0] != pair[1]]
    if changed:
        show.table((what, "Now", "After"), changed)
        show.line()


_NOTES_SHOWN = 10


def _print_whats_new(notes: dict[str, Any] | None) -> None:
    """The release notes, cut to what fits a terminal."""
    if not notes:
        return
    show.heading("What's new in phlo")
    if notes["problem"]:
        show.line(f"  {notes['problem']}")
    for section in notes["sections"]:
        show.line(f"\n  {section['name']}", aside=str(section["count"]))
        for note in section["notes"][:_NOTES_SHOWN]:
            about = f"{', '.join(note['about'])}: " if note["about"] else ""
            show.line(f"  - {about}{note['text']}")
        if section["count"] > _NOTES_SHOWN:
            show.note(f"  and {section['count'] - _NOTES_SHOWN} more")
    show.line()
    if notes["left_out"]:
        show.note(
            f"Left out: {notes['left_out']} about tools this project does not have, "
            "or about how phlo is made."
        )
    if notes["link"]:
        show.note(f"Every change: {notes['link']}")


def _plan_packages(to_version: str | None, output_json: bool, released: bool = False) -> None:
    """The plan of a lakehouse without containers: its packages, and what is new."""
    from phlo.upgrade.engine import UpgradeError
    from phlo.upgrade.follow import git_phlo
    from phlo.upgrade.overview import note_newest
    from phlo.upgrade.packages import installed_phlo, plan_packages

    if to_version:
        raise user_error(
            "without containers, pyproject.toml chooses the version",
            run="phlo upgrade plan",
        )
    root = Path.cwd()
    try:
        plan = plan_packages(root, _context().report, released=released)
    except UpgradeError as exc:
        _fail(exc, output_json)
        return
    release = plan["to"] if plan else installed_phlo(root) or ""
    note_newest(root, release)
    if output_json:
        _emit(plan or {"release": release}, "planned" if plan else "up_to_date")
        return
    if not plan:
        from_git = git_phlo((root / "uv.lock").read_bytes())
        if from_git is None:
            show.done("Every package is the newest already")
            return
        show.done(
            f"This project takes phlo from GitHub, at commit {from_git[1][:7]}, and has the newest "
            "that fits. It does not look at phlo's releases",
            next=[
                ("phlo upgrade plan --released", "see what moving to the newest release changes")
            ],
        )
        return
    show.heading(f"phlo {plan['from']} to {plan['to']}", plan["token"])
    show.line()
    _print_versions(
        "package",
        {move["name"]: (move["before"] or "-", move["after"] or "-") for move in plan["packages"]},
    )
    _print_whats_new(plan["whats_new"])
    show.answer(
        "✓",
        "The upgrade is planned. Nothing is installed yet.",
        next=[
            (
                f"phlo upgrade packages {plan['token']}{' --released' if released else ''}",
                "make a backup, then install these",
            )
        ],
    )


@upgrade_group.command("plan", cls=PhloCommand)
@click.option("--to", "to_version", help="Release to upgrade to (default: the latest).")
@click.option(
    "--allow-untested-path",
    is_flag=True,
    help="Upgrade more than two release lines at once, which releases are not tested for.",
)
@click.option(
    "--released",
    is_flag=True,
    help="Take phlo from its releases from now on, in a project that takes it from GitHub.",
)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured command result.")
@show.while_working(lambda **_: "Planning the upgrade")
def plan_cmd(
    to_version: str | None,
    allow_untested_path: bool = False,
    released: bool = False,
    output_json: bool = False,
) -> None:
    """Review an upgrade, with what is new in phlo, without changing anything."""
    from phlo.config.project import runs_without_containers
    from phlo.upgrade.engine import DriverMismatch, NothingNewer, UpgradeError, plan_upgrade
    from phlo.upgrade.overview import keep_whats_new, note_newest

    if runs_without_containers(Path.cwd()):
        _plan_packages(to_version, output_json, released)
        return
    if released:
        raise user_error("--released is for a lakehouse that runs without containers")
    context = _context()
    try:
        plan = plan_upgrade(context, to=to_version, allow_untested_path=allow_untested_path)
        if not to_version:
            note_newest(context.root, plan.to_version)
        steps.step("Read what is new")
        notes = keep_whats_new(context.root, plan.token)
    except NothingNewer as exc:
        if not to_version:
            note_newest(context.root, exc.version)
        if output_json:
            _emit({"release": exc.version}, "up_to_date")
        else:
            show.done(f"phlo {exc.version} is the newest already")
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
    show.leave()
    _print_plan(plan)
    _print_whats_new(notes)
    if plan.untested_path:
        show.warning(
            f"Untested upgrade path, accepted with --allow-untested-path: {plan.untested_path}"
        )
    facts = [
        ("Restarts", show.names(plan.running_services) if plan.running_services else "nothing"),
        ("Data migrations", show.names(plan.migrations) if plan.migrations else None),
    ]
    if plan.blockers:
        show.answer(
            "✗",
            f"The upgrade cannot go ahead: {show.count(len(plan.blockers), 'thing')} to resolve",
            [*facts, *[("Resolve", blocker) for blocker in plan.blockers]],
            next=[("phlo upgrade plan", "plan again after that")],
        )
        raise SystemExit(1)
    show.answer(
        "✓",
        "The upgrade is planned. Nothing has changed yet.",
        facts,
        next=[
            (
                f"phlo upgrade apply {plan.token}",
                "make a backup, then upgrade. A failure puts everything back",
            )
        ],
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
@show.while_working(lambda **_: "Upgrading phlo")
def apply_cmd(token: str | None, no_rollback: bool, output_json: bool = False) -> None:
    """Apply a planned upgrade (default: the latest plan)."""
    from phlo.upgrade.engine import DriverMismatch, UpgradeError, apply_upgrade, load_plan

    ctx = _context()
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
    show.done(
        f"Upgraded to phlo {plan.to_version}",
        [("Backup", f"{journal.backup_id}, kept")],
        next=[(f"phlo upgrade rollback {plan.token} --confirm {plan.token}", "go back")],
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
@show.while_working(lambda **_: "Going back to the phlo of before")
def rollback_cmd(token: str, confirm: str, output_json: bool = False) -> None:
    """Return an applied or failed upgrade to its starting point."""
    from phlo.upgrade.engine import DriverMismatch, UpgradeError, load_plan, rollback_upgrade

    ctx = _context()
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
    show.done(f"Rolled back to phlo {plan.from_version}", [("Services", journal.left_down())])


@upgrade_group.command("check", cls=PhloCommand)
@json_option
@show.while_working(lambda **_: "Looking for a newer phlo")
def check_cmd(output_json: bool) -> None:
    """Say whether there is a newer phlo for this project. It changes nothing.

    phlo looks by itself once a day too: `phlo upkeep` shows when.

    Examples:
        phlo upgrade check
    """
    from phlo.upgrade.check import look_for_newer
    from phlo.upgrade.engine import UpgradeError
    from phlo.upgrade.overview import note_newest

    root = Path.cwd()
    try:
        found = look_for_newer(root)
    except UpgradeError as exc:
        _fail(exc, output_json)
        return
    note_newest(root, found["newest"])
    if output_json:
        _emit(found, "ready" if found["newer"] else "up_to_date")
    elif found["newer"]:
        show.done(
            f"There is a newer phlo: {found['newest']}",
            [("You have", found["now"])],
            next=[("phlo upgrade plan", "see what it changes")],
        )
    else:
        show.done(f"phlo {found['now']} is the newest that this project accepts")


@upgrade_group.command("packages", cls=PhloCommand)
@click.argument("token", required=False)
@click.option(
    "--released",
    is_flag=True,
    help="Take phlo from its releases from now on, in a project that takes it from GitHub.",
)
@json_option
@require_mutation_authorization("upgrade.packages")
@show.while_working(lambda **_: "Upgrading the packages")
def packages_cmd(token: str | None, released: bool, output_json: bool) -> None:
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
        done = upgrade_packages(
            Path.cwd(), lambda line: show.progress(line, step=False), token, released=released
        )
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
        show.line("No upgrades planned.")
        show.what_next([("phlo upgrade plan", "see what a newer phlo would change")])
        return
    show.table(
        ("Token", "From", "To", "State", "Planned"),
        [
            (
                item["token"],
                item["from"],
                item["to"],
                item["state"],
                show.minute(item["created_at"]),
            )
            for item in history
        ],
    )
