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

import sys

import click

from phlo.cli._local_user import local_user
from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.contract import PhloCommand, PhloGroup
from phlo.cli.output import confirm_action, json_envelope
from phlo.config.env import resolve_project_root
from phlo.wap_approval import ApprovalError, Decision, decide, unpublished_runs


@click.group("wap", cls=PhloGroup)
def wap_group() -> None:
    """Review Write-Audit-Publish runs that were not published."""


def _actor() -> str:
    """The configured CLI principal, or the local user when none is configured."""
    from phlo.cli.authorization import CliPrincipalResolver

    subject = CliPrincipalResolver.resolve().subject
    if subject and subject != "anonymous":
        return subject
    return f"local:{local_user()}"


@wap_group.command("list", cls=PhloCommand)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured command result.")
def pending_cmd(output_json: bool = False) -> None:
    """List the runs that were not published, and why.

    A run that waits for a person to approve or reject it also shows its candidate.
    """
    items = unpublished_runs(resolve_project_root())
    if output_json:
        click.echo(json_envelope(data={"items": items}))
        return
    if not items:
        click.echo("No WAP run is held or waiting for approval.")
        return
    for item in items:
        stale = " (changed since an earlier approval)" if item["stale"] else ""
        click.echo(f"{item['run_id']}{stale}")
        click.echo(f"  reason:      {item['reason']}")
        if item["note"]:
            click.echo(f"  note:        {item['note']}")
        if item["assets"]:
            click.echo(f"  assets:      {', '.join(item['assets'])}")
        if item["staging_ref"]:
            click.echo(f"  staging ref: {item['staging_ref']} -> {item['target_ref']}")
        if item["candidate"]:
            click.echo(f"  candidate:   {item['candidate']}")
            click.echo(f"  required by: {', '.join(item['required_by'])}")
        click.echo(f"  waiting since {item['waiting_since']}")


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
        if output_json:
            click.echo(json_envelope(status="error", errors=[str(exc)]))
        else:
            click.echo(f"Error: {exc}", err=True)
        sys.exit(1)
    if output_json:
        click.echo(json_envelope(data=result.__dict__))
        return
    verb = "Approved" if decision == "approved" else "Rejected"
    follow = (
        "It is published on the promotion sensor's next tick."
        if decision == "approved"
        else "It will not be published; its staging data is kept until retention cleans it up."
    )
    click.echo(f"{verb} {run_id} (candidate {result.candidate}) as {result.actor}. {follow}")


_candidate_option = click.option(
    "--candidate",
    help="Candidate you reviewed (from `phlo wap list`); refused if the run has changed since.",
)
_json_option = click.option(
    "--json", "output_json", is_flag=True, help="Emit a structured command result."
)


@wap_group.command("approve", cls=PhloCommand)
@click.argument("run_id")
@_candidate_option
@click.option("--reason", help="Why the data is fit to publish; kept with the run's evidence.")
@_json_option
@require_mutation_authorization("wap.approve")
def approve_cmd(
    run_id: str, candidate: str | None, reason: str | None, output_json: bool = False
) -> None:
    """Approve a held run so its audited candidate is published."""
    _decide("approved", run_id, candidate, reason, output_json)


@wap_group.command("reject", cls=PhloCommand)
@click.argument("run_id")
@_candidate_option
@click.option("--reason", required=True, help="Why the data must not be published.")
@_json_option
@require_mutation_authorization("wap.reject")
def reject_cmd(run_id: str, candidate: str | None, reason: str, output_json: bool = False) -> None:
    """Reject a held run so its candidate is never published."""
    _decide("rejected", run_id, candidate, reason, output_json)


@wap_group.command("discard", cls=PhloCommand)
@click.argument("run_id")
@click.option("--reason", help="Why the staging data can go; kept with the run's evidence.")
@click.option("--yes", "-y", is_flag=True, help="Do not ask for confirmation.")
@_json_option
@require_mutation_authorization("wap.discard")
def discard_cmd(
    run_id: str, reason: str | None, yes: bool = False, output_json: bool = False
) -> None:
    """Delete an ended, unpublished run's staging branch now, not at retention.

    For runs that failed, were cancelled, never started or are held. Reject a run
    that waits for approval first. The next
    promotion check (Dagster's sensor or Airflow's DAG)
    deletes the branch and its query catalog, after checking again that
    nothing was published.
    """
    from phlo.wap_discard import DiscardError, request_discard

    def approve() -> None:
        if not output_json:
            click.echo(
                f"This deletes run {run_id}'s staging branch and the data on it. "
                "It cannot be undone.",
                err=True,
            )
        confirm_action(f"Discard {run_id}'s staging data?", yes=yes, abort=True)

    try:
        request = request_discard(
            resolve_project_root(), run_id, actor=_actor(), reason=reason, approve=approve
        )
    except DiscardError as exc:
        if output_json:
            click.echo(json_envelope(status="error", errors=[str(exc)]))
        else:
            click.echo(f"Error: {exc}", err=True)
        sys.exit(1)
    if output_json:
        click.echo(json_envelope(data=request))
        return
    click.echo(
        f"Discard of {run_id} requested as {request['actor']}. Its staging branch and query "
        "catalog are deleted at the next promotion check."
    )


@wap_group.command("settle", cls=PhloCommand)
@click.argument("run_id")
@click.option(
    "--published/--not-published",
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
    """Say whether a held run was published, when phlo cannot tell.

    For runs held as merge_outcome_unknown, after you looked at the catalog's
    history, and for runs held as independent_gold_review_required, once a second
    person has published the branch. This never publishes anything itself. With
    --published the next promotion check finishes the run and deletes its staging
    branch. With --not-published the run goes through its checks and approval again.
    """
    from phlo.wap_settle import SettleError, request_settlement

    if published is None:
        raise click.UsageError("Say --published or --not-published.")

    def approve() -> None:
        if published and not output_json:
            click.echo(
                f"This deletes run {run_id}'s staging branch. If its data is not in the target, "
                "it is lost.",
                err=True,
            )
        question = "was published" if published else "was not published"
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
        if output_json:
            click.echo(json_envelope(status="error", errors=[str(exc)]))
        else:
            click.echo(f"Error: {exc}", err=True)
        sys.exit(1)
    if output_json:
        click.echo(json_envelope(data=request))
        return
    follow = (
        "It is recorded as published at the next promotion check."
        if published
        else "The next promotion check publishes it if its checks and approval still allow it."
    )
    click.echo(f"Settled {run_id} as {request['actor']}. {follow}")
