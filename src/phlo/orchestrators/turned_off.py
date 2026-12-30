"""Assets that someone turned off: nothing runs them, and their tables stay as they are.

``turned_off: true`` in ``descriptions/<table>.yml`` says so. The capability registry
takes the schedule, the watch and the limit away from such an asset, so every
orchestrator leaves it out by itself. What a person starts asks here which assets
stay out, and an asset asks once more right before it writes.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Any

from phlo.config.env import resolve_project_root
from phlo.descriptions import described, project_descriptions
from phlo.exceptions import PhloConfigError
from phlo.orchestrators.asset_selection import SelectionError, resolve_selection

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Sequence

    from phlo.capabilities.specs import AssetSpec

TURNED_OFF_TAG = "phlo/turned_off"
# The schedule that the asset has once it is turned on again.
CRON_WHEN_ON = "phlo/cron_when_on"
WATCHED_WHEN_ON = "phlo/watched_when_on"


def bind_turned_off(assets: Sequence[AssetSpec]) -> list[AssetSpec]:
    """Take away what starts or judges the assets that are turned off, and tag them."""
    off = off_now(assets)
    if not off:
        return list(assets)

    def bound(spec: AssetSpec) -> AssetSpec:
        run = spec.run
        if run is None:
            return spec
        if spec.key in off:
            when_on: dict[str, Any] = {CRON_WHEN_ON: run.cron} if run.cron else {}
            if run.watch:
                when_on[WATCHED_WHEN_ON] = True
            return replace(
                spec,
                tags={**spec.tags, TURNED_OFF_TAG: "true"},
                metadata={**spec.metadata, **when_on},
                run=replace(run, cron=None, watch=None, freshness_hours=None),
            )
        if run.watch and off.intersection(run.watch.with_assets):
            others = tuple(key for key in run.watch.with_assets if key not in off)
            return replace(spec, run=replace(run, watch=replace(run.watch, with_assets=others)))
        return spec

    return [bound(spec) for spec in assets]


def starts_by_itself(spec: AssetSpec) -> bool:
    """Whether a schedule or a watch starts the asset, or would if it were on."""
    run = spec.run
    return run is not None and bool(
        run.cron or run.watch or spec.metadata.keys() & {CRON_WHEN_ON, WATCHED_WHEN_ON}
    )


def is_turned_off(spec: AssetSpec) -> bool:
    """Whether the asset was turned off when the project was loaded."""
    return TURNED_OFF_TAG in spec.tags


def off_now(assets: Iterable[AssetSpec]) -> set[str]:
    """The keys of the assets that the project's files turn off at this moment."""
    root = resolve_project_root()
    if not any(said.turned_off for said in project_descriptions(root).values()):
        return set()
    return {
        spec.key
        for spec in assets
        if spec.run is not None
        and (said := described(root, spec.metadata.get("phlo/relation"), spec.key)) is not None
        and said.turned_off
    }


def says_off(key: str, relation: str | None) -> bool:
    """Whether the project's files turn this one asset off at this moment."""
    said = described(resolve_project_root(), relation, key)
    return said is not None and said.turned_off


def still_on(members: Sequence[AssetSpec]) -> list[AssetSpec]:
    """The assets of one step that may still run, right before they do.

    Someone may have turned one off after the run was started, or started the run on
    the orchestrator's own page. Raises :class:`PhloConfigError` when none is left.
    """
    off = off_now(members)
    left = [spec for spec in members if spec.key not in off]
    if not left:
        raise PhloConfigError(message=refusal(off))
    return left


def refusal(keys: Collection[str]) -> str:
    """Why ``keys`` do not run, and what to do about it."""
    names = sorted(keys)
    return (
        f"{', '.join(names)} {'is' if len(names) == 1 else 'are'} turned off, so nothing runs "
        f"{'it' if len(names) == 1 else 'them'}. To turn {'it' if len(names) == 1 else 'them'} "
        f"on: phlo assets on {' '.join(names)}"
    )


def left_out_words(keys: Collection[str]) -> str:
    """One line about what a wide selection leaves out."""
    return f"Left out, because turned off: {', '.join(sorted(keys))}"


def leave_out(
    selection: str, keys: Sequence[str], off: Collection[str]
) -> tuple[list[str], list[str]]:
    """Split what ``selection`` resolved to, ``keys``, into what runs and what is turned off.

    ``group:sales`` or ``orders+`` leave out what is off. An asset that is named itself is
    refused with :class:`SelectionError`, and so is a selection with nothing left in it.
    """
    named = {
        term.strip("+*").replace("/", ".")
        for term in selection.replace(",", " ").split()
        if ":" not in term
    }
    out = [key for key in keys if key in off]
    if refused := [key for key in out if key.replace("/", ".") in named]:
        raise SelectionError(refusal(refused))
    left = [key for key in keys if key not in off]
    if not left:
        raise SelectionError(refusal(out))
    return left, out


def resolve_launch(selection: str, assets: Sequence[AssetSpec]) -> tuple[list[str], list[str]]:
    """What a person's ``selection`` runs, upstream first, and what stays out as turned off."""
    keys = resolve_selection(selection, assets)
    return leave_out(selection, keys, {spec.key for spec in assets if is_turned_off(spec)})
