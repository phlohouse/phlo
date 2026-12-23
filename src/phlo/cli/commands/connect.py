"""``phlo connect``: connect BI tools, SQL clients and engines to this lakehouse.

``phlo connect`` lists the ways into the stack (each installed package's
``connect_endpoint``) and the tools that can use them. ``phlo connect TOOL``
prints the values to type into the tool, the steps and a snippet. Secret
values are left out unless ``--show-secrets`` asks for them.

``phlo connect --reader on`` records ``connect: {reader: true}`` in phlo.yaml,
regenerates the stack and restarts the query engine, so tools can sign in as
the read-only ``phlo-reader``. It needs query sign-in (``query_auth``).
``phlo connect --catalog on`` records ``connect: {catalog: true}`` and starts
the read-only Iceberg catalogue that engines outside the stack read through.

Wired into the phlo CLI command tree by src/phlo/cli/main.py.
"""

from __future__ import annotations

import sys
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

import click

from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.contract import PhloCommand
from phlo.cli.output import json_envelope
from phlo.connect.model import ConnectEndpoint, fill_secrets
from phlo.connect.plan import ClientEntry, ConnectPlan, connect_plan
from phlo.yaml_reader import load_yaml

_CATEGORY_TITLES = {"bi": "BI tools", "sql": "SQL clients", "engine": "Engines"}
_SIGN_IN = {
    "none": "no sign-in",
    "password": "user and password",
    "token": "bearer token",
    "access_key": "access key",
    "file": "file access",
}


def endpoint_dict(endpoint: ConnectEndpoint) -> dict[str, Any]:
    data = asdict(endpoint)
    data["url"] = fill_secrets(endpoint.url)
    data["properties"] = dict(endpoint.properties)
    data["warnings"] = list(endpoint.warnings)
    data["hints"] = list(endpoint.hints)
    return data


def entry_dict(entry: ClientEntry, secrets: dict[str, str] | None = None) -> dict[str, Any]:
    client = entry.client
    data: dict[str, Any] = {
        "name": client.name,
        "title": client.title,
        "category": client.category,
        "protocols": list(client.protocols),
        "description": client.description,
        "docs_url": client.docs_url,
        "unavailable": entry.unavailable,
        "recipe": None,
    }
    if entry.recipe is not None:
        recipe = entry.recipe
        data["recipe"] = {
            "endpoint": recipe.endpoint,
            "steps": [fill_secrets(step, secrets) for step in recipe.steps],
            "fields": [
                {"label": item.label, "value": fill_secrets(item.value, secrets)}
                for item in recipe.fields
            ],
            "snippet": fill_secrets(recipe.snippet, secrets) if recipe.snippet else None,
            "snippet_language": recipe.snippet_language,
            "notes": list(recipe.notes),
            "secrets": recipe.secrets(),
        }
    return data


def _fail(message: str, output_json: bool, reason: str, fix: str | None = None) -> None:
    if output_json:
        click.echo(json_envelope(errors=[message], status="error", reason_code=reason))
    else:
        click.echo(f"Error: {message}", err=True)
        if fix:
            click.echo(f"Fix: {fix}", err=True)
    sys.exit(1)


def _access(endpoint: ConnectEndpoint) -> str:
    credential = endpoint.credential
    who = f" as {fill_secrets(credential.user)}" if credential.user else ""
    return f"{_SIGN_IN[credential.sign_in]}{who}, {credential.access} access"


def _print_endpoint(endpoint: ConnectEndpoint) -> None:
    click.echo(f"  {endpoint.title}: {fill_secrets(endpoint.url)}")
    click.echo(f"    Sign-in: {_access(endpoint)}")
    if endpoint.ca_file:
        click.echo(f"    Trust: {endpoint.ca_file}")
    for warning in endpoint.warnings:
        click.echo(f"    Warning: {warning}")
    for hint in endpoint.hints:
        click.echo(f"    {hint}")


def _print_plan(plan: ConnectPlan) -> None:
    if not plan.endpoints:
        click.echo("This project publishes no endpoint for tools outside the stack.")
        click.echo("Run `phlo services init` and `phlo services start` first.")
    else:
        click.echo("Endpoints")
        for endpoint in plan.endpoints:
            _print_endpoint(endpoint)
    for problem in plan.problems:
        click.echo(f"Problem: {problem}")
    click.echo("")
    for category, title in _CATEGORY_TITLES.items():
        entries = [entry for entry in plan.clients if entry.client.category == category]
        if not entries:
            continue
        click.echo(title)
        width = max(len(entry.client.name) for entry in entries)
        for entry in entries:
            if entry.recipe is not None:
                status = f"through {entry.recipe.endpoint}"
            else:
                status = f"not available: {entry.unavailable}"
            click.echo(f"  {entry.client.name.ljust(width)}  {entry.client.title} ({status})")
        click.echo("")
    click.echo("Run `phlo connect <tool>` for the values and steps.")


def _print_recipe(plan: ConnectPlan, entry: ClientEntry, secrets: dict[str, str] | None) -> None:
    recipe = entry.recipe
    assert recipe is not None
    endpoint = plan.endpoint(recipe.endpoint)
    title = f"{entry.client.title}, through {endpoint.title if endpoint else recipe.endpoint}"
    click.echo(title)
    if entry.client.description:
        click.echo(entry.client.description)
    if recipe.fields:
        click.echo("")
        width = max(len(item.label) for item in recipe.fields)
        for item in recipe.fields:
            click.echo(f"  {item.label.ljust(width)}  {fill_secrets(item.value, secrets)}")
    click.echo("")
    for number, step in enumerate(recipe.steps, start=1):
        click.echo(f"{number}. {fill_secrets(step, secrets)}")
    if recipe.snippet:
        click.echo("")
        click.echo(fill_secrets(recipe.snippet, secrets).rstrip("\n"))
    notes = list(recipe.notes)
    if endpoint is not None:
        notes.extend(f"Warning: {warning}" for warning in endpoint.warnings)
        notes.extend(endpoint.hints)
    for name in recipe.secrets():
        if secrets is None:
            notes.append(
                f"<{name}> is a project secret: add --show-secrets, or run phlo secrets get {name}."
            )
    if notes:
        click.echo("")
        for note in notes:
            click.echo(f"- {note}")
    if entry.client.docs_url:
        click.echo("")
        click.echo(f"Docs: {entry.client.docs_url}")


def _read_secrets(names: list[str]) -> dict[str, str]:
    from phlo.config.project_secrets import ProjectSecretsError, read_project_secrets

    try:
        values = read_project_secrets(Path.cwd() / ".phlo")
    except ProjectSecretsError as exc:
        raise click.ClickException(str(exc)) from exc
    return {name: values[name] for name in names if name in values}


def _set_switch(setting: str, state: str, output_json: bool, restart: bool) -> None:
    """Record ``connect.<setting>`` in phlo.yaml and apply it to the running stack."""
    from phlo.config.query_auth import project_query_auth_enabled

    config_file = Path.cwd() / "phlo.yaml"
    if not config_file.is_file():
        _fail("No phlo.yaml here: run phlo connect in a phlo project.", output_json, "no_project")
    config = load_yaml(config_file.read_text(encoding="utf-8")) or {}
    enable = state == "on"
    if setting == "reader" and enable and not project_query_auth_enabled(config):
        _fail(
            "The read-only identity needs query sign-in: without it Trino checks no password.",
            output_json,
            "query_auth_off",
            fix="run phlo services init --query-auth, then phlo connect --reader on",
        )
    if setting == "catalog" and enable and not _catalog_services():
        _fail(
            "No installed package provides a read-only catalogue: install phlo-nessie.",
            output_json,
            "no_catalog_provider",
        )
    block = config.get("connect")
    block = dict(block) if isinstance(block, dict) else {}
    if block.get(setting, False) is enable:
        if not output_json:
            click.echo(f"connect.{setting} is already {state}.")
        if setting == "catalog":
            # Cheap and idempotent: starts the catalogue if the stack lacks it.
            _apply_catalog(config, enable=enable, restart=restart, output_json=output_json)
        if output_json:
            click.echo(json_envelope(data={setting: enable}))
        return
    from phlo.config.yaml_blocks import replace_top_level_block

    if enable:
        block[setting] = True
    else:
        block.pop(setting, None)
    config["connect"] = block
    # Only the connect block changes, so the rest of phlo.yaml keeps its comments.
    text = replace_top_level_block(config_file.read_text(encoding="utf-8"), "connect", block)
    config_file.write_text(text, encoding="utf-8")
    if not output_json:
        click.echo(f"Updated phlo.yaml: connect.{setting}: {str(enable).lower()}")
    if setting == "reader":
        _apply_reader(config, restart=restart, output_json=output_json)
    else:
        _apply_catalog(config, enable=enable, restart=restart, output_json=output_json)
    if output_json:
        click.echo(json_envelope(data={setting: enable, "restarted": restart}))
    else:
        click.echo(_DONE[setting, enable])


_DONE = {
    (
        "reader",
        True,
    ): "Tools can now sign in as phlo-reader: run phlo connect <tool> for the steps.",
    ("reader", False): "The phlo-reader identity is gone; tools using it can no longer sign in.",
    ("catalog", True): (
        "Engines can now read tables through the read-only catalogue: "
        "run phlo connect <tool> for the steps."
    ),
    ("catalog", False): "The read-only catalogue is gone; engines using it can no longer connect.",
}


def _regenerate(config: dict[str, Any]) -> bool:
    """Regenerate the stack's Compose files; False when the stack was never set up."""
    from phlo.cli.commands.services.utils import _regenerate_compose, get_phlo_dir
    from phlo.plugins.discovery.services import ServiceDiscovery

    phlo_dir = get_phlo_dir()
    if not (phlo_dir / "docker-compose.yml").is_file():
        return False
    _regenerate_compose(ServiceDiscovery(), config, phlo_dir)
    return True


def _stack():
    from phlo.secret_rotation import RotationStack
    from phlo.upgrade.engine import subprocess_runner

    return RotationStack(Path.cwd(), subprocess_runner)


def _bring_up(services: list[str], *, output_json: bool, new: bool = False) -> None:
    """Recreate running ``services``, or start ``new`` ones with what they depend on."""
    from phlo.secret_rotation import RotationError

    stack = _stack()
    if not output_json:
        click.echo(f"{'Starting' if new else 'Recreating'} {', '.join(services)}...")
    try:
        if new:
            stack.start(services)
        else:
            stack.recreate(services)
    except RotationError as exc:
        raise click.ClickException(str(exc)) from exc
    unhealthy = stack.wait_healthy(services, 300)
    if unhealthy:
        raise click.ClickException(f"{', '.join(unhealthy)} did not become healthy")


def _never_started(services: Mapping[str, Mapping[str, Any]], names: Sequence[str]) -> list[str]:
    """What ``names`` depend on that has no container yet, setup jobs included."""
    stack = _stack()
    pending, seen = list(names), set(names)
    while pending:
        needs = (services.get(pending.pop()) or {}).get("depends_on") or ()
        for name in needs:
            if name not in seen:
                seen.add(name)
                pending.append(name)
    return sorted(seen - set(stack.created_services()))


def _apply_reader(config: dict[str, Any], *, restart: bool, output_json: bool) -> None:
    """Regenerate the stack so the query engine gets the identities, then recreate it.

    Recreated, not just brought up: the identities reach the engine as a Compose
    config, and Compose does not recreate a service when only that changes.
    """
    from phlo.connect.context import load_context
    from phlo.plugins.compose.query_auth import IDENTITIES_CONFIG

    if not _regenerate(config):
        return
    context = load_context(Path.cwd())
    engines = sorted(
        name
        for name, body in context.services.items()
        if any(
            isinstance(item, dict) and item.get("source") == IDENTITIES_CONFIG
            for item in body.get("configs") or []
        )
    )
    running = [name for name in engines if name in _stack().running_services()]
    if not running:
        return
    if not restart:
        if not output_json:
            click.echo(f"Recreate {', '.join(running)} to apply: phlo services restart")
        return
    if _never_started(context.services, running):
        # The stack was set up again since it started (query sign-in was just
        # turned on, say): bring all of it up to date, or the engine starts
        # without its certificates and speaks HTTPS to services still on HTTP.
        _bring_up(sorted(_stack().running_services()), output_json=output_json, new=True)
    _bring_up(running, output_json=output_json)


def _apply_catalog(
    config: dict[str, Any], *, enable: bool, restart: bool, output_json: bool
) -> None:
    """Regenerate the stack, then start or remove the read-only catalogue.

    Only when the stack is running: otherwise the next start brings it up.
    """
    from phlo.connect.context import load_context
    from phlo.secret_rotation import RotationError

    if not _regenerate(config):
        return
    running = _stack().running_services()
    if not running:
        return
    services = load_context(Path.cwd()).services
    added = sorted(set(_catalog_services()) & set(services) - set(running))
    if not restart:
        if not output_json:
            click.echo("Run phlo services start to apply.")
        return
    if enable:
        if added:
            _bring_up(added, output_json=output_json, new=True)
        return
    try:
        _stack().remove_orphans(sorted(running)[0])
    except RotationError as exc:
        raise click.ClickException(str(exc)) from exc


def _catalog_services() -> list[str]:
    """The installed services that ``connect.catalog`` turns on."""
    from phlo.connect.plan import CATALOG_SETTING
    from phlo.plugins.discovery.services import ServiceDiscovery

    return sorted(
        name
        for name, definition in ServiceDiscovery().discover().items()
        if definition.enabled_by == CATALOG_SETTING
    )


@click.command("connect", cls=PhloCommand)
@click.argument("tool", required=False)
@click.option(
    "--show-secrets",
    is_flag=True,
    help="Fill in passwords and keys from the project's secrets instead of naming them.",
)
@click.option(
    "--reader",
    type=click.Choice(["on", "off"]),
    default=None,
    help="Turn the read-only phlo-reader identity on or off (needs query sign-in).",
)
@click.option(
    "--catalog",
    type=click.Choice(["on", "off"]),
    default=None,
    help="Run or remove the read-only Iceberg catalogue for engines outside the stack.",
)
@click.option(
    "--no-restart",
    is_flag=True,
    help="With --reader or --catalog, regenerate the stack but leave running services as they are.",
)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured command result.")
@require_mutation_authorization(
    "connect.configure",
    when=lambda kwargs: kwargs.get("reader") is not None or kwargs.get("catalog") is not None,
)
@require_mutation_authorization("secrets.get", when=lambda kwargs: bool(kwargs.get("show_secrets")))
def connect_cmd(
    tool: str | None,
    show_secrets: bool,
    reader: str | None,
    catalog: str | None,
    no_restart: bool,
    output_json: bool,
) -> None:
    """Connect BI tools, SQL clients and engines to this lakehouse.

    \b
    Examples:
        phlo connect                    # endpoints and the tools that can use them
        phlo connect powerbi            # values and steps for Power BI
        phlo connect duckdb --show-secrets
        phlo connect --reader on        # read-only phlo-reader identity for tools
        phlo connect --catalog on       # read-only Iceberg catalogue for engines
    """
    if reader is not None or catalog is not None:
        if tool is not None or (reader is not None and catalog is not None):
            _fail("Use --reader or --catalog on its own, without a tool.", output_json, "usage")
        if reader is not None:
            _set_switch("reader", reader, output_json, restart=not no_restart)
        else:
            _set_switch("catalog", catalog or "off", output_json, restart=not no_restart)
        return
    plan = connect_plan(Path.cwd())
    if tool is None:
        if output_json:
            data = {
                "endpoints": [endpoint_dict(endpoint) for endpoint in plan.endpoints],
                "clients": [entry_dict(entry) for entry in plan.clients],
                "reader": plan.reader_requested,
                "query_auth": plan.query_auth,
                "problems": list(plan.problems),
            }
            click.echo(json_envelope(data=data))
        else:
            _print_plan(plan)
        return
    entry = plan.client(tool)
    if entry is None:
        names = ", ".join(item.client.name for item in plan.clients)
        _fail(f"Unknown tool {tool!r}. Known tools: {names}.", output_json, "unknown_tool")
        return
    if entry.recipe is None:
        _fail(
            f"{entry.client.title} cannot connect to this stack: {entry.unavailable}.",
            output_json,
            "unavailable",
        )
        return
    secrets = _read_secrets(entry.recipe.secrets()) if show_secrets else None
    if output_json:
        endpoint = plan.endpoint(entry.recipe.endpoint)
        data = {
            "client": entry_dict(entry, secrets),
            "endpoint": endpoint_dict(endpoint) if endpoint else None,
        }
        click.echo(json_envelope(data=data))
    else:
        _print_recipe(plan, entry, secrets)
