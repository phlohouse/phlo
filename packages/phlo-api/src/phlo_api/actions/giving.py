"""What a person has to give before a step can be done, and how the step gets it.

Most of it is a password that the action takes under one name. What a place for alerts
needs is for its package to say, and only the lakehouse's computer surely has that package.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from fastapi import Request

from phlo_api.actions.catalogue import Action, the_action
from phlo_api.actions.doing import look
from phlo_api.actions.kept import Difference, Gives
from phlo_api.errors import UnprocessableInputError

_ALERTS, _PLACES, _VALUES = "alerts.on", "alerts.look", "values"


async def what_it_needs(
    request: Request, action: Action, given: Mapping[str, Any]
) -> tuple[list[Gives], list[Difference]]:
    """What the person fills in, and what the card says about where it goes."""
    if action.name != _ALERTS:
        return list(action.secrets), []
    seen = await look(request, the_action(request.app, _PLACES), {})
    if not seen.done:
        raise UnprocessableInputError(f"phlo could not see where alerts can go. {seen.said or ''}")
    places = {one["name"]: one for one in seen.result["places"]}
    if (place := places.get(given["place"])) is None:
        raise UnprocessableInputError(
            f"Alerts cannot go to {given['place']}. There is: {', '.join(places) or 'nothing'}."
        )
    needs = [
        Gives.model_validate({**one, "name": f"{_VALUES}.{one['name']}"}) for one in place["fields"]
    ]
    return needs, [Difference(label="Alerts go to", before=None, after=place["label"])]


def what_is_missing(needs: Sequence[Gives], typed: Mapping[str, str]) -> list[str]:
    """What still has to be filled in, as the card calls it."""
    return [one.label for one in needs if one.required and not _value(one, typed)]


def as_arguments(needs: Sequence[Gives], typed: Mapping[str, str]) -> dict[str, str]:
    """What was filled in, as the action takes it. Several things for one argument go as JSON."""
    whole: dict[str, str] = {}
    parts: dict[str, dict[str, str]] = {}
    for one in needs:
        argument, _, part = one.name.partition(".")
        value = _value(one, typed)
        if part:
            parts.setdefault(argument, {})[part] = value
        elif value:
            whole[argument] = value
    return whole | {argument: json.dumps(values) for argument, values in parts.items()}


def _value(one: Gives, typed: Mapping[str, str]) -> str:
    value = typed.get(one.name) or one.default
    return value if one.kind == "password" else value.strip()


__all__ = ["as_arguments", "what_is_missing", "what_it_needs"]
