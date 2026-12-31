"""Data product commands.

Canonical data product authority commands:

- ``phlo products inspect <product_id>`` returns the one canonical data product
  projection built by :mod:`phlo.data_product_projection` over the core service:
  identity, owner, classifications, review and publication state, controls and
  evidence, ordered readiness reasons, and allowed transitions. ``--json``
  emits the projection verbatim so CLI JSON and the API Profile agree.
- ``phlo products list`` projects every governed table on the surface.
- ``phlo products publish <name>`` publishes a whole data product, or one table, in one
  step (:mod:`phlo.data_product_publish`). When a table lacks something, it says what and
  changes nothing.
- ``phlo products transition <product_id> <action>`` applies one authorized
  compare-and-set transition through the core service: the client
  ``--action-id`` idempotency key drives replay, every attempt is audited in
  the durable store, and blocked attempts print the ordered policy reasons
  without writing.

``publish`` and ``transition`` require CLI mutation authorization; inspect and list are reads. Registered into the phlo CLI by
src/phlo/cli/main.py.
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import click

from phlo.application.discovery import discover_capabilities
from phlo.cli import show
from phlo.cli.authorization import CliPrincipalResolver
from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.contract import PhloCommand, PhloGroup
from phlo.cli.output import json_envelope, only_looks, user_error
from phlo.config.process import get_process_settings
from phlo.data_product.models import PUBLICATION_ACTIONS, REVIEW_ACTIONS, TransitionRequest
from phlo.data_product_projection import DataProductAuthority, build_data_product_authority
from phlo.data_product_publish import (
    PUBLISH_SCOPE,
    Group,
    Publishing,
    groups,
    look,
    publish,
)
from phlo.plugins.observatory_settings import StorageUnavailableError, get_settings_service

TRANSITION_COMMAND = "data_product.transition"


_TRANSITION_ACTIONS = sorted(REVIEW_ACTIONS | PUBLICATION_ACTIONS)


@click.group(name="products", cls=PhloGroup)
def products_group() -> None:
    """Review and publish the data products you offer."""


@products_group.command(name="inspect", cls=PhloCommand)
@click.argument("product_id")
@click.option("--action", "action", default=None, help="Say whether it is ready for this action.")
@click.option(
    "--store-mode",
    "store_mode",
    type=click.Choice(["durable", "memory"]),
    default=None,
    help="Override the store mode (default: durable; memory is the explicit test mode).",
)
@click.option("--json", "output_json", is_flag=True, help="Print the data product as JSON.")
@only_looks
def show_cmd(
    product_id: str, action: str | None, store_mode: str | None, output_json: bool
) -> None:
    """Show one data product: its owner, its state and what it still needs."""
    authority = _authority(store_mode)
    projection = authority.projection(product_id, action)
    if output_json:
        show.raw(json_envelope(data=projection))
        return
    readiness = projection["readiness"]
    state = projection["publication_state"] or projection["review_state"] or "open"
    ready = readiness["ready"]
    show.answer(
        "✓" if ready else "✗",
        f"{projection['product_id']} is {'' if ready else 'not '}ready to {readiness['action']}",
        [
            ("Table", projection["table_id"]),
            ("Owner", projection["owner"] or "nobody"),
            ("Classified", show.names(projection["classifications"]) or "not"),
            ("State", state),
            ("Missing", "\n".join(readiness["reasons"])),
        ],
    )


@products_group.command(name="list", cls=PhloCommand)
@click.option(
    "--store-mode",
    "store_mode",
    type=click.Choice(["durable", "memory"]),
    default=None,
    help="Override the store mode (default: durable; memory is the explicit test mode).",
)
@click.option("--json", "output_json", is_flag=True, help="Print the data products as JSON.")
@only_looks
def list_cmd(store_mode: str | None, output_json: bool) -> None:
    """List every governed table, with its state and whether it is ready."""
    authority = _authority(store_mode)
    projections = [authority.projection(table) for table in sorted(authority.surface.tables)]
    if output_json:
        show.raw(json_envelope(data={"data_products": projections}))
        return
    if not projections:
        show.line("This project has no governed data products.")
        return
    show.table(
        ("Data product", "State", "Next", "Ready"),
        [
            (
                item["product_id"],
                item["publication_state"] or item["review_state"] or "open",
                item["readiness"]["action"],
                item["readiness"]["ready"]
                or f"no, for {show.count(len(item['readiness']['reasons']), 'reason')}",
            )
            for item in projections
        ],
    )


@products_group.command(name="publish", cls=PhloCommand)
@click.argument("name")
@click.option("--env", default=None, help="Its environment, when several have one of this name.")
@click.option("--dry-run", is_flag=True, help="Say what each table has and lacks, no more.")
@click.option(
    "--store-mode",
    "store_mode",
    type=click.Choice(["durable", "memory"]),
    default=None,
    help="Override the store mode (default: durable; memory is the explicit test mode).",
)
@click.option("--json", "output_json", is_flag=True, help="Emit machine-readable JSON.")
@require_mutation_authorization(TRANSITION_COMMAND)
def publish_cmd(
    name: str, env: str | None, dry_run: bool, store_mode: str | None, output_json: bool
) -> None:
    """Publish a data product with all its tables, or one table.

    NAME is the data product's name or short name, or a table. When a table lacks something,
    this says what it is and publishes none of them.
    """
    authority = _authority(store_mode)
    title, tables, owner = _what_to_publish(name, env, authority)
    actor = _actor()
    done = (
        look(authority, tables, actor)
        if dry_run
        else publish(
            authority, tables, actor=actor, owner=owner, action_id=f"cli-publish-{uuid.uuid4()}"
        )
    )
    if output_json:
        show.raw(json_envelope(data={"name": title, **done.to_read_model()}))
    else:
        _show_publishing(name, title, done)
    if done.state == "blocked":
        raise click.exceptions.Exit(1)


def _what_to_publish(
    name: str, env: str | None, authority: DataProductAuthority
) -> tuple[str, tuple[str, ...], str | None]:
    """What to call it, its tables and its owner."""
    group, unread = _group(name, env)
    if group is not None:
        return group.name, group.tables, group.owner
    table = authority.governed_table(name)
    if table is not None:
        return table.table, (table.table,), None
    if unread:
        raise click.ClickException(f"phlo cannot read the data products of Observatory: {unread}")
    raise user_error(
        f"There is no data product or declared table called {name}.",
        run="phlo products list",
    )


def _group(name: str, env: str | None) -> tuple[Group | None, str | None]:
    """The data product that people made in Observatory, or why there is no telling."""
    try:
        kept = groups(get_settings_service(), Path(_project_root()))
    except StorageUnavailableError as exc:
        return None, str(exc)
    kept = [group for group in kept if env in {None, group.env}]
    found = [group for group in kept if group.product_id == name] or [
        group for group in kept if group.name.casefold() == name.casefold()
    ]
    if len(found) > 1:
        raise click.ClickException(
            f"Several data products are called {name}. Say which one with its short name and --env: "
            + ", ".join(f"{group.product_id} in {group.env}" for group in found)
        )
    return (found[0] if found else None), None


_SAYS = {
    "published": "published",
    "ready": "ready to publish",
    "review": "waiting for a review",
    "blocked": "not ready to publish",
}


def _show_publishing(name: str, title: str, done: Publishing) -> None:
    facts = [
        (
            table.table_id,
            "\n".join(
                [
                    _SAYS[table.state],
                    *(f"{show.mark('✗')} {lacks}" for lacks in table.lacks),
                    *(f"{show.mark('✓')} {has}" for has in table.has),
                ]
            ),
        )
        for table in done.tables
    ]
    says = f"{title} is {_SAYS[done.state]}"
    if done.state == "blocked":
        note = "only a part was published" if done.published_now else "nothing was published"
        show.failed(says, facts, note=note)
    elif done.state == "ready":
        show.answer("✓", says, facts)
        show.then(f'phlo products publish "{name}"', "to publish it")
    else:
        show.done(says, facts)


@products_group.command(name="transition", cls=PhloCommand)
@click.argument("product_id")
@click.argument("action", type=click.Choice(_TRANSITION_ACTIONS))
@click.option(
    "--action-id",
    "action_id",
    default=None,
    help="A name for this change. The same name twice takes effect once (default: generated).",
)
@click.option(
    "--expected-state",
    "expected_state",
    default=None,
    help="The state you expect now. The command stops if it differs (default: the stored one).",
)
@click.option(
    "--owner",
    "owner",
    default=None,
    help="Who looks after it, recorded when you claim it (default: you).",
)
@click.option(
    "--store-mode",
    "store_mode",
    type=click.Choice(["durable", "memory"]),
    default=None,
    help="Override the store mode (default: durable; memory is the explicit test mode).",
)
@click.option("--json", "output_json", is_flag=True, help="Emit machine-readable JSON.")
@require_mutation_authorization(TRANSITION_COMMAND)
def transition_cmd(
    product_id: str,
    action: str,
    action_id: str | None,
    expected_state: str | None,
    owner: str | None,
    store_mode: str | None,
    output_json: bool,
) -> None:
    """Move a data product to its next state, such as claim, review or publish."""
    actor = _actor()
    resolved_action_id = action_id or f"cli-{uuid.uuid4()}"
    authority = _authority(store_mode)
    outcome = authority.transition(
        TransitionRequest(
            resource_id=product_id,
            action=action,
            action_id=resolved_action_id,
            actor=actor,
            scope=PUBLISH_SCOPE,
            expected_state=expected_state,
            owner=owner or actor,
        )
    )
    payload = _transition_payload(outcome)
    if output_json:
        show.raw(json_envelope(data=payload))
    else:
        say = show.failed if payload["status"] in {"conflict", "blocked"} else show.done
        say(
            payload["message"], [("Missing", "\n".join(payload["reasons"]))], note=payload["status"]
        )
    if payload["status"] in {"conflict", "blocked"}:
        raise click.exceptions.Exit(1)


def _transition_payload(outcome: Any) -> dict[str, Any]:
    verdict = outcome.verdict
    return {
        "status": outcome.status.value,
        "action_id": outcome.request.action_id,
        "resource_id": outcome.request.resource_id,
        "action": outcome.request.action,
        "actor": outcome.request.actor,
        "before_state": outcome.before_state,
        "after_state": outcome.after_state,
        "message": outcome.message,
        "reasons": list(verdict.reasons) if verdict is not None else [],
        "record": outcome.record.to_read_model() if outcome.record else None,
        "audit": outcome.audit.to_read_model() if outcome.audit else None,
    }


def _authority(store_mode: str | None) -> DataProductAuthority:
    """Build the canonical authority, failing closed with guidance."""
    from phlo.orchestrators.pipelines import import_project_pipelines

    # The governed tables come from the project's pipelines, and the state store and
    # evidence sources from installed packages. Those also list the assets that the
    # pipelines declared with them, so they are asked last.
    import_project_pipelines(_project_root())
    discover_capabilities()
    try:
        return build_data_product_authority(_project_root(), store_mode=store_mode)
    except Exception as exc:
        raise click.ClickException(f"Data products are unavailable: {exc}") from exc


def _project_root() -> str:
    return str(Path(get_process_settings().get("PHLO_PROJECT_PATH", Path.cwd())).resolve())


def _actor() -> str | None:
    return CliPrincipalResolver.resolve().subject
