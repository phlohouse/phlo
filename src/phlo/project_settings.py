"""The settings of ``phlo.yaml`` that people choose between, and changing them.

phlo's own are listed here; those of a service are in its ``service.yaml``
(:mod:`phlo.plugins.discovery.setting_card`), and count while the project runs it.
Everything here works on the parsed file, and changes nothing by itself.
"""

from __future__ import annotations

import copy
from collections.abc import Iterable, Mapping
from typing import Any, get_args

from pydantic import TypeAdapter, ValidationError

from phlo.capabilities.model_providers import is_hosted
from phlo.capabilities.specs import ModelProviderSpec
from phlo.config_schema import AlertEventKind
from phlo.plugins.discovery.services import ServiceDefinition
from phlo.plugins.discovery.setting_card import (
    SWITCH,
    SettingCard,
    SettingChoice,
    has_value,
    same,
)

# Stands for whichever service runs the project's pipelines.
ORCHESTRATOR = "orchestrator"
_TRUE_OR_FALSE = TypeAdapter(bool)

_ALERT_TITLES: dict[AlertEventKind, tuple[str, str]] = {
    "run_failed": ("A run fails", "One message for each cause, not one for each table."),
    "check_failed": ("A check fails", ""),
    "problem_reported": ("Somebody reports a problem with a table", ""),
    "load_unusual": (
        "A load has far more or fewer rows than usual",
        "phlo watches a table for two weeks before it says so.",
    ),
    "approval_waiting": ("A change is waiting for approval", ""),
    "backup_failed": ("A backup fails", ""),
    "upkeep_failed": ("phlo cannot tidy the tables or delete old data", ""),
    "service_unhealthy": ("A service stops, and when it is back", ""),
    "computer_low": ("The computer runs out of memory or disk, and when it is fine again", ""),
}

_PROJECT = (
    SettingCard(
        key="timezone",
        title="Time zone of days and schedules",
        does=(
            "A day's data starts at midnight there, and a schedule for 06:00 runs at 06:00 there. "
            "Such as Europe/London."
        ),
        group="runs",
        default="UTC",
        choices=(),
        read_by=(ORCHESTRATOR, "phlo-api"),
    ),
    SettingCard(
        key="wap.enabled",
        title="Check new data before anyone sees it",
        does="Loads go to a private copy first, and go live when their checks pass.",
        group="runs",
        default=False,
        choices=SWITCH,
        read_by=(ORCHESTRATOR, "phlo-api"),
    ),
    SettingCard(
        key="wap.require_approval",
        title="Ask a person before new data goes live",
        does="Every load waits until someone approves it.",
        group="runs",
        default=False,
        choices=SWITCH,
        needs="wap.enabled",
        read_by=(ORCHESTRATOR, "phlo-api"),
    ),
    SettingCard(
        key="changes.review",
        title="Who can put a change live, and publish a table",
        group="changes",
        default="optional",
        choices=(
            SettingChoice("optional", "Whoever may do it, alone"),
            SettingChoice("required", "Once someone else approved it"),
        ),
    ),
    SettingCard(
        key="changes.commit",
        title="Keep each change in git",
        does="phlo commits the changed files when they go live.",
        group="changes",
        default=False,
        choices=SWITCH,
    ),
    *(
        SettingCard(
            key="alerts.events",
            member=event,
            title=_ALERT_TITLES[event][0],
            does=_ALERT_TITLES[event][1],
            group="alerts",
            default=True,
            choices=SWITCH,
            needs="alerts",
        )
        for event in get_args(AlertEventKind)
    ),
    SettingCard(
        key="infrastructure.logging",
        title="Keep the log of each service up to",
        does="The oldest lines go first.",
        group="machine",
        default=True,
        choices=(
            SettingChoice(True, "30 MB"),
            SettingChoice({"max_size": "80m"}, "240 MB"),
            SettingChoice({"max_size": "340m"}, "1 GB"),
            SettingChoice(False, "No limit from phlo"),
        ),
        containers=True,
    ),
    SettingCard(
        key="infrastructure.record_service_events",
        title="Notice when a service stops or restarts",
        does="This is how phlo can tell you why a run failed.",
        group="machine",
        default=True,
        choices=SWITCH,
        containers=True,
    ),
    SettingCard(
        key="api.audit",
        title="Record every refusal and every change",
        does="In a log that shows when someone changed it.",
        group="security",
        default=False,
        choices=SWITCH,
        read_by=("phlo-api",),
    ),
    SettingCard(
        key="api.second_factor",
        title="Ask for a second sign-in step before the most careful changes",
        does=(
            "Giving access, merging a branch, going back to an older table and loading one in "
            "full. It needs a sign-in service that asks for a code."
        ),
        group="security",
        default=False,
        choices=SWITCH,
        read_by=("phlo-api",),
    ),
    SettingCard(
        key="terminal.enabled",
        title="Let administrators open a terminal on this computer",
        does="A shell of the person who started phlo, on the Terminal page.",
        group="security",
        default=False,
        choices=SWITCH,
        from_here_only=True,
    ),
)

_TLS = SettingCard(
    key="tls.enabled",
    title="Encrypt traffic between services",
    does="phlo makes the certificates and renews them.",
    group="security",
    default=False,
    choices=SWITCH,
    containers=True,
)

_QUERY_AUTH = SettingCard(
    key="query_auth.enabled",
    title="Ask every program for a password before it reads tables",
    does="Each service gets a user and a password of its own.",
    group="security",
    default=False,
    choices=SWITCH,
    needs="tls.enabled",
    containers=True,
)


def _assistant(providers: Iterable[ModelProviderSpec]) -> tuple[SettingCard, ...]:
    """The model that helps in Observatory. ``phlo.yaml`` is read again for each question."""
    providers = list(providers)
    if not providers:
        return ()
    own = tuple(spec.name for spec in providers if not is_hosted(spec.provider))
    hosted = [spec for spec in providers if is_hosted(spec.provider)]

    def card(key: str, title: str, does: str, default: Any, **more: Any) -> SettingCard:
        more.setdefault("choices", SWITCH if isinstance(default, bool) else ())
        return SettingCard(
            key=f"assistant.{key}",
            title=title,
            does=does,
            group="assistant",
            default=default,
            **more,
        )

    return (
        card(
            "enabled",
            "Let people ask and draft",
            "Off until you turn it on. Off, none of its buttons show.",
            False,
        ),
        card(
            "provider",
            "Who writes SQL and drafts",
            "A model on this computer or another of yours, or a company's.",
            "own",
            choices=tuple(SettingChoice(spec.name, spec.provider.title) for spec in providers),
        ),
        card(
            "address",
            "Its address",
            "As the lakehouse's computer opens it, such as http://localhost:11434/v1 for Ollama.",
            "",
            only_when=("assistant.provider", own),
        ),
        card("model", "Which model", "A small one that was made for SQL will do.", ""),
        card(
            "chat_provider",
            "Who answers in the chat",
            (
                "Only a company's model: small ones often answer without looking anything up. "
                "What people type there goes to that company. Same as above means no chat when "
                "your own server is above."
            ),
            "",
            choices=(
                SettingChoice("", "Same as above"),
                *(SettingChoice(spec.name, spec.provider.title) for spec in hosted),
            ),
        ),
        card(
            "chat_model",
            "Which model for the chat",
            "Empty means the same model as above, when it is the same company's.",
            "",
            only_when=("assistant.chat_provider", tuple(spec.name for spec in hosted)),
        ),
        card(
            "show_rows",
            "Show it rows",
            (
                "Names, types, descriptions and SQL always go to it. Rows stay out until you "
                "turn this on, and hidden columns never go."
            ),
            False,
        ),
        card(
            "show_errors",
            "Show it errors",
            "For “Explain further” and “Fix it”. Errors can hold values from a row.",
            False,
        ),
        card(
            "show_logs",
            "Show it logs",
            "The last lines of a failed run. They can hold values too.",
            False,
        ),
        card(
            "show_files",
            "Show the chat files",
            "The project's code and settings, so that the chat can explain and change them. "
            "Never a file that can hold secrets.",
            True,
        ),
        card(
            "search_web",
            "Let the chat search the web",
            "With OpenAI's or Claude's own search, for example to read an API's documentation. "
            "Once it has seen rows, errors or logs, you approve each search.",
            True,
        ),
        card(
            "send_texts",
            "Send it texts for ai_ functions",
            (
                "For ai_classify and the others in SQL. Off, they only work with a model on this "
                "computer or its own network, and no text goes to a company or over the internet."
            ),
            False,
        ),
        card(
            "most_texts",
            "Most texts for one query",
            "An ai_ function asks about each new text once. A query with more is refused first.",
            1000,
            choices=tuple(
                SettingChoice(count, f"{count:,} new texts") for count in (100, 1000, 5000, 30_000)
            ),
        ),
        card(
            "monthly_limit",
            "Stop after",
            "It then says so, and starts again on the 1st. 1 million tokens is 750,000 words.",
            0,
            choices=(
                SettingChoice(0, "No limit"),
                *(
                    SettingChoice(millions * 1_000_000, f"{millions} million tokens a month")
                    for millions in (1, 5, 10, 50, 200)
                ),
            ),
        ),
        card(
            "keep_days",
            "Keep what people asked",
            "With who asked, which model answered and what it was shown. Chats go at the same time.",
            90,
            choices=(
                SettingChoice(30, "For 30 days"),
                SettingChoice(90, "For 90 days"),
                SettingChoice(365, "For a year"),
                SettingChoice(1825, "For 5 years"),
            ),
        ),
    )


def settings_of(
    services: Iterable[ServiceDefinition],
    *,
    containers: bool,
    branches: bool = True,
    model_providers: Iterable[ModelProviderSpec] = (),
) -> list[SettingCard]:
    """What someone can choose in a project that runs these services.

    Without ``branches`` in its catalogue, new data has no private copy to wait in.
    """
    services = list(services)
    found = [card for card in _PROJECT if branches or not card.key.startswith("wap.")]
    found.extend(_assistant(model_providers))
    if any(service.tls for service in services):
        found.append(_TLS)
    if any(service.query_auth for service in services):
        found.append(_QUERY_AUTH)
    named = {card.name for card in found}
    for service in services:
        for card in service.settings:
            # Two services can offer the same one, such as a daemon and its web page.
            if card.name not in named:
                named.add(card.name)
                found.append(card)
    return [card for card in found if containers or not card.containers]


def _at(config: Mapping[str, Any], key: str) -> Any:
    """What the file has at a dotted key, or None."""
    here: Any = config
    for part in key.split("."):
        here = here.get(part) if isinstance(here, Mapping) else None
    return here


def _members(config: Mapping[str, Any], card: SettingCard, known: Iterable[str]) -> list[str]:
    """The names in a list setting; a file without the list means every one."""
    listed = _at(config, card.key)
    return list(listed) if isinstance(listed, list) else list(known)


def value_of(config: Mapping[str, Any], card: SettingCard) -> Any:
    """What this setting is now, also when the file does not say."""
    if card.member:
        return card.member in _members(config, card, [card.member])
    here = _at(config, card.key)
    if here is None:
        return card.default
    return _is_true(here) if card.choices == SWITCH else here


def _is_true(value: Any) -> bool:
    """A switch as phlo.yaml's own reader takes it, where ``"false"`` in quotes is off too."""
    try:
        return _TRUE_OR_FALSE.validate_python(value)
    except ValidationError:
        return bool(value)


def is_on(config: Mapping[str, Any], key: str) -> bool:
    """Whether the setting that another one needs is on."""
    return _is_true(_at(config, key))


def with_values(
    config: Mapping[str, Any], cards: Mapping[str, SettingCard], values: Mapping[str, Any]
) -> dict[str, Any]:
    """The configuration with these settings changed. Raises ValueError for one that cannot be.

    A setting that goes back to what phlo does anyway leaves the file.
    """
    changed = copy.deepcopy(dict(config))
    for name, value in values.items():
        card = cards[name]
        if card.member:
            if card.needs and not is_on(changed, card.needs):
                raise ValueError(f"{name} needs {card.needs}, which is off")
            _put_member(changed, card, value, cards.values())
        else:
            wanted = card.default if value is None else value
            if card.key.startswith("env.") and type(wanted) is not type(card.default):
                raise ValueError(f"{name} cannot be {wanted!r}")
            if card.choices == SWITCH and not isinstance(wanted, bool):
                raise ValueError(f"{name} is true or false")
            if card.at_least is not None and wanted < card.at_least:
                raise ValueError(f"{name} is {card.at_least} or more")
            _put(changed, card.key, None if same(wanted, card.default) else wanted)
    for name, card in cards.items():
        if not card.needs or is_on(changed, card.needs):
            continue
        if name in values and not same(value_of(changed, card), card.default):
            raise ValueError(f"{name} needs {card.needs}, which is off")
        if card.member is None and not same(value_of(changed, card), card.default):
            raise ValueError(f"{card.needs} cannot go off while {name} is on")
    return changed


def _put_member(
    config: dict[str, Any], card: SettingCard, value: Any, cards: Iterable[SettingCard]
) -> None:
    if not isinstance(value, bool):
        raise ValueError(f"{card.name} is true or false")
    known = [other.member for other in cards if other.key == card.key and other.member]
    kept = set(_members(config, card, known))
    kept = kept | {card.member} if value else kept - {card.member}
    if not kept:
        raise ValueError(f"{card.key} needs at least one; turn {card.needs} off instead")
    parent = _at(config, card.key.rpartition(".")[0])
    if parent is not None and not isinstance(parent, Mapping):
        # ``alerts: <address>`` is short for ``alerts: {to: <address>}``.
        _put(config, card.key.rpartition(".")[0], {"to": parent})
    listed = [name for name in known if name in kept]
    _put(config, card.key, None if listed == known else listed)


def _put(config: dict[str, Any], key: str, value: Any) -> None:
    """Set a dotted key, or with None take it out with what is empty without it."""
    *parents, last = key.split(".")
    trail = [config]
    for part in parents:
        below = trail[-1].get(part)
        if not isinstance(below, dict):
            if value is None:
                return
            below = trail[-1][part] = {}
        trail.append(below)
    if value is not None:
        trail[-1][last] = copy.deepcopy(value)
        return
    trail[-1].pop(last, None)
    for holder, part in zip(reversed(trail[:-1]), reversed(parents), strict=True):
        if holder[part]:
            return
        del holder[part]


def answered(card: SettingCard, value: Any) -> bool:
    """Whether the value is one of the answers, and not something written by hand."""
    return not card.choices or has_value(card.choices, value)
