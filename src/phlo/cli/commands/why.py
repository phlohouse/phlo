"""``phlo why``: why an asset or a run is in the state it is in.

Reads the project's run journal, so it needs no service. The answer names the
recorded error as the cause, and labels anything inferred from a comparison
with earlier good runs as a guess.

Wired into the phlo CLI command tree by src/phlo/cli/main.py.
"""

from __future__ import annotations

import json

import click

from phlo.cli import show
from phlo.cli.output import user_error


@click.command("why")
@click.argument("subject")
@click.option("--json", "output_json", is_flag=True, help="Emit JSON.")
@click.option("--no-color", is_flag=True, help="Disable coloured output.")
def why_cmd(subject: str, output_json: bool, no_color: bool) -> None:
    """Say why an asset or a run failed, from what its runs recorded.

    SUBJECT is an asset name (its most recent run is explained), a run id,
    the start of one, 'last' or 'last-failed'.

    Examples:
        phlo why dlt_events
        phlo why last-failed
        phlo why 4e09d3ba --json
    """
    from phlo.runs import journal
    from phlo.runs.why import explain, find_subject

    root = journal.journal_root()
    if root is None:
        raise user_error(
            "this directory is not a phlo project",
            details=["Run the command from the project folder (the one holding .phlo)."],
        )
    found = find_subject(root, subject)
    if found is None:
        raise user_error(
            journal.none_like(subject) or f"no recorded run of an asset or run called '{subject}'",
            details=["Runs are kept in .phlo/runs for 14 days."],
            run="phlo logs --runs",
        )
    summary, asset = found
    answer = explain(root, summary, asset)
    if output_json:
        show.raw(json.dumps(answer.to_dict(), default=str))
        return
    failed = answer.status == "failed"
    show.answer(
        {"failed": "✗", "ok": "✓", "cancelled": "!", "interrupted": "!"}.get(answer.status, "●"),
        answer.headline,
        {
            "Cause": "\n".join(answer.cause),
            "Probably": "\n".join(answer.probably) or None,
            "Not": "\n".join(answer.not_cause) or None,
            "Effect": "\n".join(answer.effect) or None,
            "Note": answer.note or None,
        }
        if failed
        else {},
        next=answer.next_steps,
    )
