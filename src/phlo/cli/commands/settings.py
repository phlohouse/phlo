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

from phlo.assistant import installed_providers
from phlo.cli import show
from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.commands.services import setting_change
from phlo.cli.commands.services.utils import project_settings
from phlo.cli.contract import PhloCommand, PhloGroup
from phlo.cli.output import echo_json, json_option, only_looks, progress_on_stderr, user_error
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
    "assistant": "Flo, the AI helper",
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
@only_looks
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
            show.line()
            show.heading(_GROUPS[group])
        missing = "" if item["ready"] else f", once {item['needs']} is set"
        show.line(
            f"  {item['title']}: {_label(item)}{missing}",
            aside=f"{item['name']}={_written(item['value'])}",
        )
    show.what_next([("phlo settings set NAME=VALUE", "change one")])


@settings_group.command("set", cls=PhloCommand)
@click.argument("changes", nargs=-1, required=True, metavar="NAME=VALUE...")
@click.option(
    "--check", "check_only", is_flag=True, help="Say what would change, and change nothing"
)
@json_option
@require_mutation_authorization("settings.set", when=lambda given: not given["check_only"])
@show.while_working(lambda check_only, **_: None if check_only else "Changing the settings")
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
        if change.files:
            setting_change.apply(root, change, report=show.progress)
    if output_json:
        echo_json(change.to_dict())
    else:
        named = [asked.partition("=") for asked in changes]
        show.done(
            "Changed the settings" if change.files else "Nothing changed",
            [(name, value or "back to what phlo does by itself") for name, _, value in named],
        )
        if change.files and is_on(change.config, "terminal.enabled"):
            show.warning(
                "Administrators can open a shell on this computer from Observatory. "
                "Without sign-in, that is everyone who can open Observatory."
            )


def _project() -> tuple[Path, dict[str, Any]]:
    root = Path.cwd()
    if not (root / "phlo.yaml").is_file():
        raise user_error("there is no phlo project here", missing="phlo.yaml", run="phlo init")
    return root, project_settings(root)


def _services(root: Path) -> list[ServiceDefinition]:
    """The services this project runs, or would when it starts."""
    from phlo.cli.commands.services.running import rendered_services

    if runs_without_containers(root):
        from phlo.cli.commands.services.containerless import rotated_services

        return rotated_services(root)
    rendered = rendered_services(root / ".phlo")
    return [item for name, item in ServiceDiscovery().discover().items() if name in rendered]


def _cards(root: Path, config: dict[str, Any]) -> list[SettingCard]:
    services = _services(root)
    return settings_of(
        services,
        containers=not runs_without_containers(root),
        # Someone who turned it on without them has to find it here to turn it off.
        branches=is_on(config, "wap.enabled") or _catalog_has_branches(),
        model_providers=installed_providers(),
    )


def _catalog_has_branches() -> bool:
    """Whether new data can go to a branch first, and to everyone after its checks."""
    from phlo.wap_offer import catalog_branches

    return bool(catalog_branches())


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
        "only_when": {"name": card.only_when[0], "values": list(card.only_when[1])}
        if card.only_when
        else None,
        # What turns it on, where this setting's own switch may not.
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
    _refuse_from_a_page(root, differ, changed)
    return setting_change.plan(root, changed, differ)


def _refuse_from_a_page(root: Path, differ: Iterable[SettingCard], changed: dict[str, Any]) -> None:
    """Someone at another computer may not give pages more power over this one."""
    from phlo.hostjobs.helper import asked_at_this_computer

    for card in differ:
        if not card.from_here_only or same(value_of(changed, card), card.default):
            continue
        if not asked_at_this_computer(root):
            raise user_error(
                f"{card.name} can only be turned on at the lakehouse's computer",
                run=f"phlo settings set {card.name}=true",
                reason_code="setting_from_here_only",
            )
        if card.key == "terminal.enabled" and os.name == "nt":
            raise user_error("a terminal in Observatory needs macOS or Linux")


def _describe(change: setting_change.SettingChange) -> None:
    if not change.files:
        show.answer("✓", "Nothing would change")
        return
    show.answer(
        "✓",
        "These settings work. Nothing has changed yet.",
        [
            ("Starts", show.names(change.starts)),
            ("Restarts", show.names(change.restarts)),
            ("Stops", show.names(change.stops)),
        ],
    )
