"""``phlo change``: put a change made in Observatory live, and undo it.

A change is written on a model's page and tried with ``phlo try run --change``.
These commands write its files into the project and build what it changes. The
page runs the same commands through the helper on the host.

Wired into the phlo CLI command tree by src/phlo/cli/main.py.
"""

from __future__ import annotations

import difflib
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import click

from phlo.cli import show
from phlo.cli._local_user import local_user
from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.commands.exports import reload_orchestrator
from phlo.cli.contract import PhloCommand, PhloGroup
from phlo.cli.output import confirm_action, echo_json, json_envelope, json_option
from phlo.exceptions import PhloConfigError
from phlo.logging import get_logger

if TYPE_CHECKING:
    from phlo.changes.records import Change, ChangedFile, Outcome, PutLive, Step

logger = get_logger(__name__)

_WORDS = {
    "draft": "being written",
    "review": "waits for a review",
    "approved": "approved",
    "sent_back": "sent back by the reviewer",
    "live": "live",
    "undone": "undone",
    "thrown_away": "thrown away",
}


@click.group("change", cls=PhloGroup)
def change_group() -> None:
    """Put a change to a model live, or undo it."""


def _root() -> Path:
    from phlo.config.env import resolve_project_root

    return Path(resolve_project_root(None))


def _who(root: Path) -> str:
    """Who asked: the person on the page when a page did, or else whoever is at the terminal."""
    from phlo.hostjobs import store
    from phlo.hostjobs.helper import job_at_hand

    asked = job_at_hand()
    job = store.find(root, asked) if asked else None
    return job.asked_by if job else local_user()


def _phlo(*arguments: str) -> tuple[int, dict[str, Any]]:
    """Run another phlo command and return its structured answer. What it says is passed on."""
    done = subprocess.run(
        [sys.executable, "-m", "phlo", *arguments, "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    answer: dict[str, Any] = {}
    for text in (done.stdout, done.stderr):
        start = 0 if text.startswith("{") else text.find("\n{") + 1
        try:
            found = json.loads(text[start:])
        except ValueError:
            show.raw(text, nl=False, err=True)
            continue
        show.raw(text[:start], nl=False, err=True)
        answer = answer or found
    return done.returncode, answer


def _errors(answer: dict[str, Any], otherwise: str) -> str:
    return "\n".join(map(str, answer.get("errors") or [])) or otherwise


def _what_to_build(root: Path, change: Change) -> tuple[list[str], list[str]]:
    """What the change's try built, or would build; also shows that the project still loads."""
    from phlo.changes import words
    from phlo.tries.records import list_records

    words.check(root, change)
    if not words.builds(change):
        return [], []
    for tried in list_records():
        if (tried.change, tried.digest) == (change.id, change.digest) and tried.assets:
            return [asset["key"] for asset in tried.assets], tried.not_run
    show.meanwhile("Checking that the project loads with the change in it")
    code, answer = _phlo("try", "run", "--change", change.id, "--dry-run")
    if code:
        raise PhloConfigError(
            message=f"{change.id} cannot go live",
            suggestions=[_errors(answer, "The project does not load with it"), "Nothing changed"],
        )
    return answer["data"]["assets"], answer["data"]["left_out"]


def _without_turned_off(
    root: Path, assets: list[str], left_out: list[str]
) -> tuple[list[str], list[str]]:
    """What is built, and what is not: a table that is turned off waits until it is on."""
    from phlo.cli.commands.assets import known_assets
    from phlo.descriptions import project_descriptions

    if not any(said.turned_off for said in project_descriptions(root).values()):
        return assets, left_out
    off = {row["asset"] for row in known_assets() if row["turned_off"]}
    waits = [key for key in assets if key in off]
    if waits:
        show.warning(f"Not built, because turned off: {', '.join(waits)}")
    return [key for key in assets if key not in off], [*left_out, *waits]


def _build(root: Path, outcome: Outcome, step: PutLive, *, build: bool) -> None:
    """Load the files where the runs are, build the tables, and write down how it went."""
    from phlo.changes import records, steps, words

    step.build, step.said = "failed", "It was cut off before the tables were built."
    try:
        # What phlo reads itself is there at once, but for what schedules leave out.
        if any(not words.only_for_phlo(file) or words.turns_on_or_off(file) for file in step.files):
            with steps.step(step.steps, "Loaded the project again"):
                reload_orchestrator()
        if build and step.assets:
            step.assets, step.left_out = _without_turned_off(root, step.assets, step.left_out)
        if build and step.assets:
            many = "1 table" if len(step.assets) == 1 else f"{len(step.assets)} tables"
            show.meanwhile(f"Building {many}")
            begun = datetime.now(UTC)
            try:
                with steps.step(step.steps, f"Built {many}"):
                    code, answer = _phlo("run", "--select", ",".join(step.assets))
                    if code:
                        raise PhloConfigError(
                            message=_errors(answer, "The tables could not be built")
                        )
            finally:
                step.tables = steps.built(root, step.assets, begun)
        step.build, step.said = "done", None
    except PhloConfigError as exc:
        step.said = exc.message
    finally:
        records.keep(root, outcome)


def _commit(root: Path, outcome: Outcome, step: PutLive, files: list[ChangedFile], message: str):
    from phlo.changes import live, records
    from phlo.config.project import load_project_model

    if not load_project_model(root).changes.commit:
        return
    try:
        step.commit = live.commit(root, [file.path for file in files], message)
    except PhloConfigError as exc:
        show.warning(f"The files are written but not committed: {exc.message}")
    records.keep(root, outcome)


def _answer(outcome: Outcome, step: PutLive, done: str, output_json: bool) -> None:
    failed = step.build == "failed"
    if output_json:
        text = json_envelope(
            data=outcome.model_dump(
                mode="json",
                exclude={
                    "live": {"files"},
                    "undone": {"files"},
                    "undone_models": {"__all__": {"files"}},
                },
            ),
            status="error" if failed else "success",
            errors=[step.said or "the tables could not be built"] if failed else None,
            reason_code="build_failed" if failed else None,
        )
        show.raw(text)
    elif failed:
        show.failed(done.rstrip("."), {"But": f"the tables are not up to date: {step.said}"})
    else:
        show.done(done)
    if failed:
        sys.exit(1)


@change_group.command("list", cls=PhloCommand)
@json_option
def list_cmd(output_json: bool) -> None:
    """List the changes, the last one first.

    Examples:
        phlo change list
    """
    from phlo.changes import records

    root = _root()
    found = [
        (change, records.state_of(change, records.outcome(root, change.id)))
        for change in records.everything(root)
    ]
    if output_json:
        echo_json(
            {
                "changes": [
                    {
                        **change.model_dump(mode="json", include={"id", "note", "by"}),
                        "models": change.models,
                        "state": state,
                        "updated_at": change.updated_at.isoformat(),
                    }
                    for change, state in found
                ]
            }
        )
        return
    show.table(
        ["Change", "State", "Note"],
        [
            [change.id, _WORDS[state], change.note.splitlines()[0] if change.note else None]
            for change, state in found
        ],
        empty="There are no changes. Make one on a model's page in Observatory.",
    )
    if found:
        show.what_next([("phlo change show <change>", "see what one does to the files")])


@change_group.command("show", cls=PhloCommand)
@click.argument("change_id", metavar="CHANGE")
@json_option
def show_cmd(change_id: str, output_json: bool) -> None:
    """Show what a change does to the files.

    Examples:
        phlo change show orders_clean-1
    """
    from phlo.changes import records

    root = _root()
    change = records.get(root, change_id)
    outcome = records.outcome(root, change_id)
    state = records.state_of(change, outcome)
    if output_json:
        echo_json(
            {
                "change": change.model_dump(mode="json"),
                "state": state,
                "outcome": outcome.model_dump(mode="json") if outcome else None,
            }
        )
        return
    show.heading(f"{change.id}: {_WORDS[state]}", f"by {change.by}")
    if change.note:
        show.line(change.note)
    undone = outcome.undone_models if outcome and not outcome.undone else ()
    show.facts(
        {
            "Left out": ", ".join(item.model for item in change.left_out) or None,
            "Undone alone": ", ".join(undone) or None,
        }
    )
    for file in change.files:
        lines = difflib.unified_diff(
            (file.before or "").splitlines(),
            file.content.splitlines(),
            file.path if file.before is not None else "/dev/null",
            file.path,
            lineterm="",
        )
        show.raw("\n" + "\n".join(lines))


@change_group.command("live", cls=PhloCommand)
@click.argument("change_id", metavar="CHANGE")
@click.option("--no-build", is_flag=True, help="Write the files, and build at the next run.")
@click.option("--yes", "-y", is_flag=True, help="Do not ask first.")
@json_option
@require_mutation_authorization("change.live")
def live_cmd(change_id: str, no_build: bool, yes: bool, output_json: bool) -> None:
    """Write a change's files into the project and build the tables it changes.

    It stops before writing anything when a file changed in the meantime, or
    when the project does not load with the change in it.

    \b
    Examples:
      phlo change live orders_clean-1
      phlo change live orders_clean-1 --no-build
    """
    from phlo.changes import live, records, steps
    from phlo.config.project import load_project_model

    root = _root()
    change = records.get(root, change_id)
    took: list[Step] = []
    required = load_project_model(root).changes.review == "required"
    live.check_ready(root, change, review_required=required)
    with steps.step(took, "Checked the project with the change in it"):
        assets, left_out = _what_to_build(root, change)
    if not yes and not output_json:
        show.facts(
            {
                "Files": ", ".join(file.path for file in change.files),
                "Builds": "nothing now" if no_build or not assets else ", ".join(assets),
            }
        )
    confirm_action(f"Put {change.id} live?", yes=yes, abort=True)
    # The files may have changed while the project was checked or the question was open.
    live.check_ready(root, change, review_required=required)
    many = "1 file" if len(change.files) == 1 else f"{len(change.files)} files"
    with steps.step(took, f"Wrote {many}"):
        outcome = live.put_live(root, change, by=_who(root))
    outcome.live.assets, outcome.live.left_out = assets, left_out
    outcome.live.steps = took
    records.keep(root, outcome)
    logger.info("change_put_live", change=change.id, by=outcome.live.by)
    subject = (
        change.note.splitlines()[0] if change.note else f"Change {', '.join(change.models)}"[:200]
    )
    _commit(root, outcome, outcome.live, change.files, f"{subject}\n\nChange {change.id}")
    _build(root, outcome, outcome.live, build=not no_build)
    _answer(
        outcome,
        outcome.live,
        f"{change.id} is live. To undo it: phlo change undo {change.id}",
        output_json,
    )


@change_group.command("undo", cls=PhloCommand)
@click.argument("change_id", metavar="CHANGE")
@click.option("--model", help="Undo only this model of the change. The rest stays live.")
@click.option("--no-build", is_flag=True, help="Write the files, and build at the next run.")
@click.option("--yes", "-y", is_flag=True, help="Do not ask first.")
@json_option
@require_mutation_authorization("change.undo")
def undo_cmd(
    change_id: str, model: str | None, no_build: bool, yes: bool, output_json: bool
) -> None:
    """Write back what the files said before a change, and build the tables again.

    \b
    Examples:
      phlo change undo orders_clean-1
      phlo change undo sales_by_month-1 --model returns_by_product
    """
    from phlo.changes import live, records

    root = _root()
    outcome = live.check_undo(root, records.outcome(root, change_id), change_id, model)
    files = [file for file in outcome.still_live if model is None or file.model == model]
    # A table that only the change made has no model any more.
    gone = {
        Path(file.path).stem for file in files if file.before is None and file.path.endswith(".sql")
    }
    if gone:
        _refuse_when_read(
            change_id, {_plain(key) for key in outcome.live.assets if _short(key) in gone}
        )
    if not yes and not output_json:
        show.facts({"Files": ", ".join(file.path for file in files)})
    what = f"{model} of {change_id}" if model else change_id
    confirm_action(f"Undo {what}?", yes=yes, abort=True)
    outcome = live.check_undo(root, outcome, change_id, model)
    step = live.undo(root, outcome, by=_who(root), model=model)
    step.assets = _to_build_after(outcome, step, gone)
    logger.info("change_undone", change=change_id, model=model, by=step.by)
    _commit(root, outcome, step, files, f"Undo {what}")
    _build(root, outcome, step, build=not no_build)
    _answer(outcome, step, f"{what} is undone.", output_json)


def _plain(key: str) -> str:
    return key.replace("/", ".")


def _short(key: str) -> str:
    return _plain(key).split(".")[-1]


def _refuse_when_read(change_id: str, gone: set[str]) -> None:
    """A model that something else reads by now cannot go: the project would not load."""
    from phlo.cli.commands.assets import known_assets

    readers = {
        _plain(row["asset"])
        for row in known_assets()
        if any(_plain(read) in gone for read in row["reads"])
    } - gone
    if readers:
        raise PhloConfigError(
            message=f"{change_id} cannot be undone",
            suggestions=[f"{', '.join(sorted(readers))} is built from it, so change that first"],
        )


def _to_build_after(outcome: Outcome, step: PutLive, gone: set[str]) -> list[str]:
    """The tables to build again: none that lost its model, and none for new models alone."""
    if all(file.before is None for file in step.files):
        return []
    away = gone | {
        Path(file.path).stem
        for done in outcome.undone_models.values()
        for file in done.files
        if file.before is None
    }
    return [key for key in outcome.live.assets if _short(key) not in away]
