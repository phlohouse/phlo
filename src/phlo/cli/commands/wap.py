"""``phlo wap``: review WAP runs that were not published.

Assets declared with ``approve=True`` (or every asset, with
``wap.require_approval``) are audited on their WAP candidate and then held.
``list`` shows every run that is held or ended unpublished; ``approve`` and ``reject`` record a decision on
the exact candidate the run is waiting on. The promotion sensor publishes an
approved run on its next tick and leaves a rejected run unpublished. ``discard``
deletes a run's staging data, and ``settle`` says whether a run was published when
phlo cannot tell.

Wired into the phlo CLI command tree by src/phlo/cli/main.py.
"""

from __future__ import annotations

import re
import sys

import click

from phlo.cli import show
from phlo.cli._local_user import local_user
from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.contract import PhloCommand, PhloGroup
from phlo.cli.output import confirm_action, json_envelope, user_error
from phlo.config.env import resolve_project_root
from phlo.wap_approval import ApprovalError, Decision, decide, unpublished_runs


@click.group("wap", cls=PhloGroup)
def wap_group() -> None:
    """Look at write-audit-publish runs whose data did not go live."""


def _actor() -> str:
    """The configured CLI principal, or the local user when none is configured."""
    from phlo.cli.authorization import CliPrincipalResolver

    subject = CliPrincipalResolver.resolve().subject
    if subject and subject != "anonymous":
        return subject
    return f"local:{local_user()}"


def _why(reason: str | None) -> str | None:
    """A reason code as words: `dagster_run_failed` is "the run failed"."""
    if reason is None or "_" not in reason:
        return reason
    words = reason.replace("_", " ")
    # `<orchestrator>_run_<how it ended>`
    return re.sub(r"^\w+ run ", "the run ", words)


@wap_group.command("list", cls=PhloCommand)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured command result.")
def pending_cmd(output_json: bool = False) -> None:
    """List the runs whose data did not go live, and why.

    A run that waits for a person to approve or reject it also shows its private copy.
    """
    items = unpublished_runs(resolve_project_root())
    if output_json:
        show.raw(json_envelope(data={"items": items}))
        return
    if not items:
        show.line("No WAP run is held or waiting for approval.")
        return
    for item in items:
        show.heading(item["run_id"], "changed since an earlier approval" if item["stale"] else None)
        show.facts(
            {
                "Why": _why(item["reason"]),
                "Note": item["note"] or None,
                "Assets": ", ".join(item["assets"]) or None,
                "Branch": f"{item['staging_ref']}, for {item['target_ref']}"
                if item["staging_ref"]
                else None,
                "Copy": item["candidate"] or None,
                "Asked by": ", ".join(item["required_by"]) if item["candidate"] else None,
                "Since": show.minute(item["waiting_since"]),
            }
        )
        show.line()
    asked = next((item for item in items if item["candidate"]), None)
    if asked:
        show.what_next(
            [
                (f"phlo wap approve {asked['run_id']}", "put it live"),
                (f"phlo wap reject {asked['run_id']} --reason '...'", "turn it down"),
            ]
        )


def _decide(
    decision: Decision, run_id: str, candidate: str | None, reason: str | None, output_json: bool
) -> None:
    try:
        result = decide(
            resolve_project_root(),
            run_id,
            decision=decision,
            actor=_actor(),
            expected_candidate=candidate,
            reason=reason,
            channel="cli",
        )
    except ApprovalError as exc:
        if not output_json:
            raise user_error(str(exc)) from exc
        show.raw(json_envelope(status="error", errors=[str(exc)]))
        sys.exit(1)
    if output_json:
        show.raw(json_envelope(data=result.__dict__))
        return
    approved = decision == "approved"
    show.done(
        f"{run_id} is {decision}",
        {
            "Private copy": result.candidate,
            "By": result.actor,
            "Now": "phlo puts it live at its next check, within a minute or so"
            if approved
            else "it does not go live, and its copy is kept until retention deletes it",
        },
        next=[("phlo wap list", "see what else waits")],
    )


_candidate_option = click.option(
    "--copy",
    "candidate",
    help="The private copy you reviewed (from `phlo wap list`); refused if the run has changed since.",
)
_json_option = click.option(
    "--json", "output_json", is_flag=True, help="Emit a structured command result."
)


@wap_group.command("approve", cls=PhloCommand)
@click.argument("run_id")
@_candidate_option
@click.option("--reason", help="Why the data can go live; kept with the run's evidence.")
@_json_option
@require_mutation_authorization("wap.approve")
def approve_cmd(
    run_id: str, candidate: str | None, reason: str | None, output_json: bool = False
) -> None:
    """Approve a held run, so that its private copy goes live."""
    _decide("approved", run_id, candidate, reason, output_json)


@wap_group.command("reject", cls=PhloCommand)
@click.argument("run_id")
@_candidate_option
@click.option("--reason", required=True, help="Why the data must not go live.")
@_json_option
@require_mutation_authorization("wap.reject")
def reject_cmd(run_id: str, candidate: str | None, reason: str, output_json: bool = False) -> None:
    """Reject a held run, so that its private copy never goes live."""
    _decide("rejected", run_id, candidate, reason, output_json)


@wap_group.command("discard", cls=PhloCommand)
@click.argument("run_id")
@click.option("--reason", help="Why the private copy can go; kept with the run's evidence.")
@click.option("--yes", "-y", is_flag=True, help="Do not ask for confirmation.")
@_json_option
@require_mutation_authorization("wap.discard")
def discard_cmd(
    run_id: str, reason: str | None, yes: bool = False, output_json: bool = False
) -> None:
    """Delete the private copy of a run that ended without going live, without waiting for retention.

    For runs that failed, were cancelled, never started or are held. Reject a run
    that waits for approval first. The next time phlo looks for data to put
    live, it deletes the private copy, after checking again that nothing went live.
    """
    from phlo.wap_discard import DiscardError, request_discard

    def approve() -> None:
        if not output_json:
            show.line(
                f"This deletes the private copy of run {run_id}, with its data. "
                "It cannot be undone.",
                err=True,
            )
        confirm_action(f"Delete the private copy of {run_id}?", yes=yes, abort=True)

    try:
        request = request_discard(
            resolve_project_root(), run_id, actor=_actor(), reason=reason, approve=approve
        )
    except DiscardError as exc:
        if not output_json:
            raise user_error(str(exc)) from exc
        show.raw(json_envelope(status="error", errors=[str(exc)]))
        sys.exit(1)
    if output_json:
        show.raw(json_envelope(data=request))
        return
    show.done(
        f"The private copy of {run_id} will be deleted",
        {"By": request["actor"], "When": "the next time phlo looks for data to put live"},
    )


@wap_group.command("settle", cls=PhloCommand)
@click.argument("run_id")
@click.option(
    "--live/--not-live",
    "published",
    default=None,
    help="Whether the run's data is in the target branch.",
)
@click.option("--reason", required=True, help="How you know; kept with the run's evidence.")
@click.option("--yes", "-y", is_flag=True, help="Do not ask for confirmation.")
@_json_option
@require_mutation_authorization("wap.settle")
def settle_cmd(
    run_id: str,
    published: bool | None,
    reason: str,
    yes: bool = False,
    output_json: bool = False,
) -> None:
    """Say whether the data of a held run went live, when phlo cannot tell.

    For runs held as merge_outcome_unknown, after you looked at the catalogue's
    history, and for runs held as independent_gold_review_required, once a second
    person has merged the branch. This never puts anything live itself. With --live,
    phlo finishes the run and deletes its private copy. With --not-live, the run goes
    through its checks and approval again.
    """
    from phlo.wap_settle import SettleError, request_settlement

    if published is None:
        raise click.UsageError("Say --live or --not-live.")

    def approve() -> None:
        if published and not output_json:
            show.line(
                f"This deletes the private copy of run {run_id}. If its data is not live, "
                "it is lost.",
                err=True,
            )
        question = "went live" if published else "did not go live"
        confirm_action(f"Record that {run_id} {question}?", yes=yes, abort=True)

    try:
        request = request_settlement(
            resolve_project_root(),
            run_id,
            "published" if published else "not_published",
            actor=_actor(),
            reason=reason,
            approve=approve,
        )
    except SettleError as exc:
        if not output_json:
            raise user_error(str(exc)) from exc
        show.raw(json_envelope(status="error", errors=[str(exc)]))
        sys.exit(1)
    if output_json:
        show.raw(json_envelope(data=request))
        return
    follow = (
        "phlo records it as live at its next check."
        if published
        else "phlo puts it live at its next check, if its checks and approval still allow it."
    )
    show.done(f"{run_id} is settled", {"By": request["actor"], "Now": follow.rstrip(".")})
