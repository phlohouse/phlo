"""Which assets a try runs: the models, and every transform their change reaches."""

from __future__ import annotations

import re
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter
from typing import TYPE_CHECKING

from phlo.capabilities.asset_roles import supports_private_run
from phlo.exceptions import PhloConfigError

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from phlo.capabilities.specs import AssetSpec


@dataclass(frozen=True, slots=True)
class TryPlan:
    """The assets to run, upstream first, and downstream ones left out."""

    models: tuple[str, ...]
    assets: tuple[AssetSpec, ...]
    not_run: tuple[str, ...] = ()

    @property
    def model(self) -> str:
        """The first model, which the try is named after."""
        return self.models[0]

    @property
    def keys(self) -> list[str]:
        return [asset.key for asset in self.assets]


def relation_of(asset: AssetSpec) -> tuple[str, str] | None:
    """Return the ``(schema, table)`` the asset builds, None when it builds none."""
    relation = asset.metadata.get("phlo/relation")
    parts = str(relation).split(".") if relation else []
    return (parts[-2], parts[-1]) if len(parts) >= 2 else None


def short_name(key: str) -> str:
    """Return an asset key without its namespace: ``orders`` for ``sales.orders``."""
    return re.split(r"[./]", key)[-1]


def find_asset(assets: Sequence[AssetSpec], name: str) -> AssetSpec:
    """Return the asset called ``name``: its key, or the key's last part.

    Some orchestrators write ``sales/orders`` for ``sales.orders``.
    """
    exact = [asset for asset in assets if asset.key == name] or [
        asset for asset in assets if asset.key.replace("/", ".") == name.replace("/", ".")
    ]
    if exact:
        return exact[0]
    matches = [asset for asset in assets if short_name(asset.key) == name]
    if len(matches) == 1:
        return matches[0]
    if matches:
        raise PhloConfigError(
            message=f"Several assets are called {name!r}",
            suggestions=["Use one of: " + ", ".join(sorted(asset.key for asset in matches))],
        )
    raise PhloConfigError(
        message=f"This project has no asset called {name!r}",
        suggestions=["Check the model's file name, and that `phlo doctor` finds no errors"],
    )


def plan_try(assets: Iterable[AssetSpec], *names: str) -> TryPlan:
    """Plan one try of all of ``names``.

    An asset is run only when it declares it keeps to its run's ref. The walk
    stops at one that does not (an export, a load from a source): it is
    reported, and nothing behind it runs because of this change.
    """
    known = list(assets)
    models = [find_asset(known, name) for name in names]
    for model in models:
        if not supports_private_run(model):
            raise PhloConfigError(
                message=f"{model.key} cannot run on a private copy of the lakehouse",
                suggestions=[
                    "Try a model that is built from tables already in the lakehouse",
                    "Nothing was run, and the live tables were not touched",
                ],
            )
    readers: dict[str, list[AssetSpec]] = {}
    for asset in known:
        for dep in asset.deps:
            readers.setdefault(dep, []).append(asset)
    chosen = {model.key: model for model in models}
    left_out: set[str] = set()
    pending = list(chosen)
    while pending:
        for reader in readers.get(pending.pop(), ()):
            if reader.key in chosen:
                continue
            if supports_private_run(reader):
                chosen[reader.key] = reader
                pending.append(reader.key)
            else:
                left_out.add(reader.key)
    graph = {key: {dep for dep in asset.deps if dep in chosen} for key, asset in chosen.items()}
    try:
        order = list(TopologicalSorter(graph).static_order())
    except CycleError as exc:
        raise PhloConfigError(
            message=f"These models depend on each other: {' > '.join(exc.args[1])}"
        ) from exc
    return TryPlan(
        tuple(dict.fromkeys(model.key for model in models)),
        tuple(chosen[key] for key in order),
        tuple(sorted(left_out)),
    )
