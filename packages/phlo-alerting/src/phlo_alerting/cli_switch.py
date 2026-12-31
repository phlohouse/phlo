"""``phlo alerts on`` and ``phlo alerts off``: the whole of turning alerting on, or back off.

``on`` sends a test first, so an address that does not work changes nothing. It
then keeps the address with the project's secrets, writes ``alerts:`` to phlo.yaml
and has the orchestrator load the project again. Whatever fails after the test is
put back as it was.

Observatory can be a place for alerts too, by itself or beside an address. It has no
address to keep, and the orchestrator looks at ``alerts:`` while it runs, so nothing
restarts and no load is cut off.
"""

from __future__ import annotations

import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

import click
from phlo.alerts import (
    ALERTS_REFERENCE,
    ALERTS_SECRET,
    OBSERVATORY,
    AlertDeliveryError,
    AlertsConfigError,
    alerts_by_hand,
    places_to_pick,
    send_test,
)
from phlo.cli import show
from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.commands.services.apply import apply_setting
from phlo.cli.contract import PhloCommand
from phlo.cli.output import echo_json, json_option, prompt_value, report, user_error
from phlo.cli.settings_files import write_settings
from phlo.config.project import clear_config_cache, load_project_model
from phlo.config.project_file import read_project_files
from phlo.config.project_secrets import read_project_secrets, update_project_secrets
from phlo.logging import get_logger

logger = get_logger(__name__)


def _places(root: Path) -> list[str]:
    """What ``alerts:`` holds now, when these commands wrote it."""
    current = load_project_model(root).alerts
    if current is None:
        return []
    if alerts_by_hand(current):
        raise user_error(
            "phlo.yaml already says where alerts go, in a way of its own",
            details=["Change `alerts:` there, or run `phlo alerts off` first."],
        )
    return list(current.to)


def _with(config: dict[str, Any], places: list[str]) -> dict[str, Any]:
    if places:
        config["alerts"] = places[0] if len(places) == 1 else places
    else:
        config.pop("alerts", None)
    return config


def _project() -> Path:
    root = Path.cwd()
    if not (root / "phlo.yaml").is_file():
        raise user_error("there is no phlo project here", missing="phlo.yaml", run="phlo init")
    return root


def _change(root: Path, places: list[str], secrets: dict[str, str | None]) -> list[str]:
    """Write the setting and its secret and apply them, or put everything back.

    Services have the project's secrets from when they started, so only a change of the
    address restarts them.
    """
    phlo_dir = root / ".phlo"
    before = read_project_files(root)
    after = before.holding(_with(before.document, places))
    kept = read_project_secrets(phlo_dir)
    was = {name: kept.get(name) for name in secrets}
    restart = bool(secrets)
    # First, because it refuses when someone edited the settings, and then nothing has changed.
    write_settings(root, before.changes_to(after))
    try:
        clear_config_cache()
        if secrets:
            update_project_secrets(phlo_dir, secrets)
        return apply_setting(root, after.document, setting="alerts", restart=restart)
    except BaseException:
        show.meanwhile("Putting everything back as it was")
        if secrets:
            update_project_secrets(phlo_dir, was)
        write_settings(root, after.changes_to(before))
        clear_config_cache()
        try:
            apply_setting(root, before.document, setting="alerts", restart=restart)
        except click.ClickException:
            logger.exception("alerts_switch_undo_failed")
            show.warning(
                "The services could not be put back. Run `phlo services start` to try again."
            )
        raise


def _filled_in(place: str, from_stdin: bool) -> str:
    """The address for a place that someone picked, from what they filled in for it."""
    places = places_to_pick()
    if place not in places:
        raise user_error(
            f"no installed package can send alerts to {place!r}",
            details=[f"There is: {', '.join(places) or 'none'}. See `phlo alerts places`."],
        )
    fields = places[place].place().fields
    if from_stdin:
        try:
            values = json.loads(sys.stdin.read())
        except ValueError:
            values = None
        if not isinstance(values, dict) or not all(isinstance(v, str) for v in values.values()):
            raise user_error("standard input has to be a JSON object of names and texts")
    else:
        values = {
            field.name: prompt_value(
                field.label,
                how="--stdin",
                action="turn alerts on",
                hide_input=field.kind in ("password", "link"),
                default=field.default or (None if field.required else ""),
            )
            for field in fields
        }
    known = {field.name for field in fields}
    if unknown := sorted(set(values) - known):
        raise user_error(f"{place} has no {', '.join(unknown)}")
    if missing := [f.label for f in fields if f.required and not values.get(f.name, "").strip()]:
        raise user_error(f"{place} needs: {', '.join(missing)}")
    try:
        return places[place].address(values)
    except ValueError as exc:
        raise user_error(f"that is not right yet: {exc}") from exc


def _address(from_stdin: bool) -> str:
    url = (
        sys.stdin.read().strip()
        if from_stdin
        else prompt_value(
            "Address (a Slack webhook, smtp://, pagerduty:// or https:// URL)",
            how="--observatory or --stdin",
            action="turn alerts on",
            hide_input=True,
        )
    )
    if not url:
        raise user_error("there is no address, so nothing changed")
    return url


@click.command("on", cls=PhloCommand)
@click.option("--observatory", is_flag=True, help="Show them in Observatory. Needs no address.")
@click.option("--place", help="Pick a place by name and fill in what it needs: phlo alerts places.")
@click.option(
    "--stdin",
    "from_stdin",
    is_flag=True,
    help="Read the address from standard input, or with --place a JSON object.",
)
@json_option
@require_mutation_authorization("alerts.configure")
@show.while_working(lambda **_: "Turning alerts on")
def alerts_on(observatory: bool, place: str | None, from_stdin: bool, output_json: bool) -> None:
    """Turn alerts on: where should they go?

    Sends a test there first, and changes nothing when it does not arrive. An
    address is kept with the project's secrets, and the services that watch over
    runs restart. With --observatory alerts show behind the bell in Observatory,
    and nothing restarts. The two can be on beside each other.

    Examples:
        phlo alerts on
        phlo alerts on --observatory
        phlo alerts on --place email
        phlo alerts on --stdin < address.txt
    """
    if observatory and (from_stdin or place):
        raise user_error("--observatory needs no address, so leave --stdin and --place out")
    observatory = observatory or place == OBSERVATORY
    root = _project()
    places = _places(root)
    if observatory and OBSERVATORY in places:
        report("Observatory shows alerts already.", output_json=output_json, restarted=[])
        return
    if observatory:
        url = OBSERVATORY
    else:
        url = _filled_in(place, from_stdin) if place else _address(from_stdin)
    show.meanwhile("Sending a test")
    try:
        sent = send_test(url, root)
    except (AlertDeliveryError, AlertsConfigError) as exc:
        raise user_error(f"the test did not arrive, so nothing changed: {exc}") from exc
    show.meanwhile("Turning alerts on")
    here = url == OBSERVATORY
    entry = OBSERVATORY if here else ALERTS_REFERENCE
    restarted = _change(
        root,
        [*places, *([] if entry in places else [entry])],
        {} if here else {ALERTS_SECRET: url},
    )
    report(
        f"Alerts go to {sent.label}.",
        output_json=output_json,
        destination=sent.destination_name,
        label=sent.label,
        restarted=restarted,
    )


@click.command("places", cls=PhloCommand)
@json_option
def alerts_places(output_json: bool) -> None:
    """List where alerts can go, and what each place needs.

    The installed packages add the places.

    Examples:
        phlo alerts places
    """
    found = [
        {"name": name, **asdict(provider.place())} for name, provider in places_to_pick().items()
    ]
    if output_json:
        echo_json({"places": found})
        return
    rows = []
    for name, provider in places_to_pick().items():
        place = provider.place()
        needs = ", ".join(field.label for field in place.fields)
        rows.append((name, place.label, needs or "nothing"))
    show.table(("Place", "Name", "Needs"), rows)
    show.what_next([("phlo alerts on --place PLACE", "send alerts there")])


@click.command("off", cls=PhloCommand)
@click.option("--observatory", is_flag=True, help="Only stop showing them in Observatory.")
@click.option("--address", is_flag=True, help="Only stop sending them to the address.")
@json_option
@require_mutation_authorization("alerts.configure")
@show.while_working(lambda **_: "Turning alerts off")
def alerts_off(observatory: bool, address: bool, output_json: bool) -> None:
    """Turn alerts off again and forget the address.

    Turns them off everywhere, unless you name the one place to leave out.

    Examples:
        phlo alerts off
        phlo alerts off --observatory
    """
    root = _project()
    current = load_project_model(root).alerts
    if current is None:
        report("Alerts are off already.", output_json=output_json, restarted=[])
        return
    leaves = {
        place
        for place, chosen in ((OBSERVATORY, observatory), (ALERTS_REFERENCE, address))
        if chosen
    }
    places = [place for place in _places(root) if place not in leaves] if leaves else []
    # Only an address in use is one that something running has to forget.
    forgets = (
        any(ALERTS_REFERENCE in place for place in current.to)
        and ALERTS_REFERENCE not in places
        and read_project_secrets(root / ".phlo").get(ALERTS_SECRET)
    )
    restarted = _change(root, places, {ALERTS_SECRET: None} if forgets else {})
    report(
        "Alerts are off." if not places else "Alerts no longer go there.",
        output_json=output_json,
        restarted=restarted,
    )
