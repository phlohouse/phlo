"""``phlo settings``: what people can choose in ``phlo.yaml``, in plain words, and changing it."""

from __future__ import annotations

import json
import os
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import click
import yaml
from pydantic import ValidationError

from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.commands.services import setting_change
from phlo.cli.contract import PhloCommand, PhloGroup
from phlo.cli.output import echo_json, json_option, progress_on_stderr, user_error
from phlo.config.project import runs_without_containers
from phlo.config_schema import ProjectConfig
from phlo.exceptions import PhloConfigError
from phlo.plugins.discovery.services import ServiceDefinition, ServiceDiscovery
from phlo.plugins.discovery.setting_card import SettingCard, same
from phlo.project_settings import answered, is_on, settings_of, value_of, with_values
from phlo.yaml_reader import load_yaml

_GROUPS = {
    "runs": "Running pipelines",
    "changes": "Changes to models",
    "alerts": "Alerts",
    "ask": "Questions and notebooks",
    "machine": "This computer",
    "security": "Security",
}


@click.group("settings", cls=PhloGroup)
def settings_group() -> None:
    """See what you can choose in phlo.yaml, and change it.

    A change restarts only the services that read it. When one of them does not
    start again, phlo puts the old settings back.

    Examples:
        phlo settings list
        phlo settings set wap.enabled=true --check
        phlo settings set wap.enabled=true
    """


@settings_group.command("list", cls=PhloCommand)
@json_option
def list_settings(output_json: bool) -> None:
    """List the settings of this project, and what each one is now.

    Examples:
        phlo settings list
        phlo settings list --json
    """
    root, config = _project()
    found = [_described(card, config) for card in _cards(root, config)]
    if output_json:
        echo_json(
            {
                "settings": found,
                "branches": _catalog_has_branches(),
                "looks_after_tables": _orchestrator_looks_after_tables(),
            }
        )
        return
    group = ""
    for item in sorted(found, key=lambda item: list(_GROUPS).index(item["group"])):
        if item["group"] != group:
            group = item["group"]
            click.echo(f"{'' if item is found[0] else chr(10)}{_GROUPS[group]}")
        click.echo(f"  {item['title']}: {_label(item)}")
        click.echo(f"    {item['name']}={_written(item['value'])}")


@settings_group.command("set", cls=PhloCommand)
@click.argument("changes", nargs=-1, required=True, metavar="NAME=VALUE...")
@click.option(
    "--check", "check_only", is_flag=True, help="Say what would change, and change nothing"
)
@json_option
@require_mutation_authorization("settings.set", when=lambda given: not given["check_only"])
def set_settings(changes: tuple[str, ...], check_only: bool, output_json: bool) -> None:
    """Change settings in phlo.yaml, and restart what reads them.

    NAME is as `phlo settings list` shows it. Leave VALUE out to go back to what
    phlo does by itself, as in `wap.enabled=`.

    Examples:
        phlo settings set wap.enabled=true
        phlo settings set changes.review=required changes.commit=true
        phlo settings set wap.enabled= --check
    """
    root, config = _project()
    change = _planned(root, config, _asked(changes))
    if check_only:
        if output_json:
            echo_json(change.to_dict())
        else:
            _describe(change)
        return
    with progress_on_stderr(output_json):
        if change.before != change.after:
            setting_change.apply(root, change, report=click.echo)
    if output_json:
        echo_json(change.to_dict())
    else:
        click.echo("Nothing changed." if change.before == change.after else "The settings changed.")
        if change.before != change.after and is_on(change.config, "terminal.enabled"):
            click.echo(
                "Administrators can open a shell on this computer from Observatory. "
                "Without sign-in, that is everyone who can open Observatory."
            )


def _project() -> tuple[Path, dict[str, Any]]:
    root = Path.cwd()
    file = root / "phlo.yaml"
    if not file.is_file():
        raise user_error("there is no phlo project here", missing="phlo.yaml", run="phlo init")
    try:
        config = load_yaml(file.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise user_error("invalid phlo.yaml", details={"Error": str(exc)}) from exc
    if not isinstance(config, dict):
        raise user_error("invalid phlo.yaml", details=["The top level is not a mapping."])
    return root, config


def _services(root: Path) -> list[ServiceDefinition]:
    """The services this project runs, or would when it starts."""
    from phlo.cli.commands.services.running import rendered_services

    if runs_without_containers(root):
        from phlo.cli.commands.services.containerless import rotated_services

        return rotated_services(root)
    rendered = rendered_services(root / ".phlo")
    return [item for name, item in ServiceDiscovery().discover().items() if name in rendered]


def _cards(root: Path, config: dict[str, Any]) -> list[SettingCard]:
    return settings_of(
        _services(root),
        containers=not runs_without_containers(root),
        # Someone who turned it on without them has to find it here to turn it off.
        branches=is_on(config, "wap.enabled") or _catalog_has_branches(),
    )


def _catalog_has_branches() -> bool:
    """Whether new data can go to a branch first, and to everyone after its checks."""
    from phlo.application.discovery import discover_capabilities
    from phlo.capabilities.resolver import resolve_capability

    discover_capabilities()
    catalog = resolve_capability("catalog")
    return catalog is not None and (
        catalog.support.supports_refs and catalog.support.supports_promote
    )


def _orchestrator_looks_after_tables() -> bool:
    from phlo.orchestrators.selection import get_active_orchestrator

    try:
        return get_active_orchestrator().looks_after_tables()
    except PhloConfigError:  # None is installed, so none does.
        return False


def _described(card: SettingCard, config: dict[str, Any]) -> dict[str, Any]:
    value = value_of(config, card)
    choices = [{"value": choice.value, "label": choice.label} for choice in card.choices]
    if not answered(card, value):
        choices.append({"value": value, "label": f"{_written(value)}, set by hand"})
    return {
        "name": card.name,
        "title": card.title,
        "does": card.does,
        "group": card.group,
        "value": value,
        "default": card.default,
        "choices": choices,
        "needs": card.needs,
        "ready": card.needs is None or is_on(config, card.needs),
        # What turns it on, where a page may not.
        "command": f"phlo settings set {card.name}=true" if card.from_here_only else None,
    }


def _label(item: dict[str, Any]) -> str:
    labels = (choice["label"] for choice in item["choices"] if same(choice["value"], item["value"]))
    return next(labels, _written(item["value"]))


def _written(value: Any) -> str:
    """A value as someone types it after ``NAME=``."""
    return value if isinstance(value, str) else json.dumps(value)


def _asked(changes: Iterable[str]) -> dict[str, Any]:
    asked: dict[str, Any] = {}
    for change in changes:
        name, given, text = change.partition("=")
        if not given or not name:
            raise user_error(f"{change!r} is not NAME=VALUE", run="phlo settings list")
        try:
            asked[name] = load_yaml(text) if text.strip() else None
        except yaml.YAMLError as exc:
            raise user_error(f"{name}: {text!r} cannot be read as a value") from exc
    return asked


def _planned(
    root: Path, config: dict[str, Any], asked: dict[str, Any]
) -> setting_change.SettingChange:
    cards = {card.name: card for card in _cards(root, config)}
    if unknown := sorted(asked.keys() - cards.keys()):
        raise user_error(
            f"this project has no setting called {', '.join(unknown)}",
            run="phlo settings list",
            reason_code="unknown_setting",
        )
    try:
        changed = with_values(config, cards, asked)
        ProjectConfig.model_validate(changed)
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(part) for part in first["loc"])
        raise user_error(
            f"{where or 'phlo.yaml'}: {first['msg'].removeprefix('Value error, ')}"
        ) from exc
    except ValueError as exc:
        raise user_error(str(exc)) from exc
    differ = [
        card
        for name, card in cards.items()
        if name in asked and not same(value_of(config, card), value_of(changed, card))
    ]
    _refuse_from_a_page(differ, changed)
    return setting_change.plan(root, changed, differ)


def _refuse_from_a_page(differ: Iterable[SettingCard], changed: dict[str, Any]) -> None:
    """Someone who controls a page may not give pages more power over this computer."""
    from phlo.hostjobs.helper import job_at_hand

    for card in differ:
        if not card.from_here_only or same(value_of(changed, card), card.default):
            continue
        if job_at_hand():
            raise user_error(
                f"{card.name} can only be turned on at the lakehouse's computer",
                run=f"phlo settings set {card.name}=true",
                reason_code="setting_from_here_only",
            )
        if card.key == "terminal.enabled" and os.name == "nt":
            raise user_error("a terminal in Observatory needs macOS or Linux")


def _describe(change: setting_change.SettingChange) -> None:
    if change.before == change.after:
        click.echo("Nothing would change.")
        return
    for verb, names in (
        ("Starts", change.starts),
        ("Restarts", change.restarts),
        ("Stops", change.stops),
    ):
        if names:
            click.echo(f"{verb}: {', '.join(names)}")
    if not (change.starts or change.restarts or change.stops):
        click.echo("Nothing restarts.")
