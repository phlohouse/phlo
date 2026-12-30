"""Resolve an asset selection for one write-audit-publish launch.

A WAP launch stages a whole selection on one staging ref and publishes it as
one commit, so the selection must name concrete asset keys before the branch
is created and the launch manifest is sealed. Selections use the same syntax
as ``phlo run --select`` without WAP (``group:``, ``tag:``,
``+asset``, ``asset+``, comma-separated lists) and are resolved against the
asset graph of the Dagster endpoint that will run the launch, so what is
sealed is exactly what that code location can execute.
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from phlo.capabilities.asset_roles import FULL_REFRESH_TAG, SUPPORTED, tag_list_declares
from phlo.orchestrators.asset_selection import SelectionError
from phlo.orchestrators.turned_off import TURNED_OFF_TAG, leave_out

from phlo_dagster.operations import _graphql
from phlo_dagster.selection import selection_terms, unmatched_term

if TYPE_CHECKING:
    from collections.abc import Sequence

ASSET_NODES_QUERY = """
query PhloWapAssetNodes {
    assetNodes {
        assetKey { path }
        dependencyKeys { path }
        groupName
        tags { key value }
        kinds
        owners {
            __typename
            ... on UserAssetOwner { email }
            ... on TeamAssetOwner { team }
        }
        jobNames
        isMaterializable
        isPartitioned
        partitionDefinition { description }
        repository { name location { name } }
    }
}
"""


class WapSelectionError(ValueError):
    """The selection cannot be launched as one WAP run."""


@dataclass(frozen=True)
class WapSelection:
    """The concrete asset keys of one WAP launch, in Dagster's ``a/b`` form.

    ``partitioned_keys`` are the selected assets that are partitioned; they
    share one partitioning, so one partition key applies to all of them. The
    other selected assets are unpartitioned and are rebuilt whole in the same
    run, as Dagster does without WAP. ``refreshable_keys`` declare that they can
    rebuild their whole table on request. ``left_out`` are those that the selection
    names in passing and that are turned off.
    """

    keys: tuple[str, ...]
    partitioned_keys: tuple[str, ...] = ()
    refreshable_keys: tuple[str, ...] = ()
    left_out: tuple[str, ...] = ()

    @property
    def partitioned(self) -> bool:
        """Whether the run builds a partition (any selected asset is partitioned)."""
        return bool(self.partitioned_keys)


def _key(node_key: dict[str, Any]) -> str:
    return "/".join(node_key["path"])


def _owner(owner: dict[str, Any]) -> str | None:
    if owner.get("email"):
        return str(owner["email"])
    if owner.get("team"):
        return f"team:{owner['team']}"
    return None


def resolve_selection_from_nodes(
    nodes: Sequence[dict[str, Any]],
    selection: str,
    *,
    job_name: str,
    location: str | None,
    repository: str | None = None,
) -> WapSelection:
    """Resolve ``selection`` against the asset nodes one Dagster endpoint serves.

    Only materializable assets of the WAP job in the launch's code location
    count; a term that matches none of them is refused rather than dropped.
    """
    # Dagster is imported here, not at module level: the CLI loads this module
    # and must start without importing Dagster.
    import dagster as dg

    eligible = [
        node
        for node in nodes
        if node.get("isMaterializable")
        and job_name in (node.get("jobNames") or [])
        and (location is None or node["repository"]["location"]["name"] == location)
        and (repository is None or node["repository"]["name"] == repository)
    ]
    if not eligible:
        raise WapSelectionError(
            f"Dagster serves no materializable asset in job {job_name!r}"
            + (f" at code location {location!r}" if location else "")
        )
    by_key = {_key(node["assetKey"]): node for node in eligible}
    specs = [
        dg.AssetSpec(
            key=dg.AssetKey(node["assetKey"]["path"]),
            deps=[
                dg.AssetKey(dep["path"])
                for dep in node.get("dependencyKeys") or []
                if _key(dep) in by_key
            ],
            group_name=node.get("groupName") or None,
            tags={tag["key"]: tag["value"] for tag in node.get("tags") or []},
            kinds=set(node.get("kinds") or []),
            owners=[owner for item in node.get("owners") or [] if (owner := _owner(item))],
            skippable=True,
        )
        for node in eligible
    ]

    # Materializable stand-ins, so selection functions treat them as the
    # assets they describe rather than as external sources.
    @dg.multi_asset(specs=specs, can_subset=True, name="phlo_wap_selection_graph")
    def _graph():
        return None

    graph = dg.Definitions(assets=[_graph]).resolve_asset_graph()
    terms = selection_terms(selection)
    if not terms:
        raise WapSelectionError("The asset selection is empty")
    try:
        with warnings.catch_warnings():
            # group:/tag: parsing passes a beta parameter internally.
            warnings.simplefilter("ignore", dg.BetaWarning)
            resolved = dg.AssetSelection.from_coercible(terms).resolve(graph)
            unmatched = unmatched_term(terms, graph)
    except Exception as exc:
        raise WapSelectionError(f"Invalid asset selection {selection!r}: {exc}") from exc
    keys = tuple(sorted(key.to_user_string() for key in resolved))
    if unmatched is not None:
        raise WapSelectionError(f"{unmatched!r} selects no assets")
    off = {
        key for key in keys if tag_list_declares(by_key[key].get("tags"), TURNED_OFF_TAG, "true")
    }
    try:
        left, left_out = leave_out(selection, keys, off)
    except SelectionError as refused:
        raise WapSelectionError(str(refused)) from refused
    keys = tuple(left)
    partitioned = {
        key: str((by_key[key].get("partitionDefinition") or {}).get("description") or "")
        for key in keys
        if by_key[key].get("isPartitioned")
    }
    definitions = sorted(set(partitioned.values()))
    if len(definitions) > 1:
        # Unpartitioned assets join any run; partitioned ones must agree on
        # what a partition key means, as Dagster requires within one run.
        raise WapSelectionError(
            f"{selection!r} mixes assets with different partitionings "
            f"({'; '.join(item or 'unnamed' for item in definitions)}): one partition key "
            "cannot apply to all of them. Launch each partitioning separately."
        )
    return WapSelection(
        keys=keys,
        partitioned_keys=tuple(sorted(partitioned)),
        refreshable_keys=tuple(
            key
            for key in keys
            if tag_list_declares(by_key[key].get("tags"), FULL_REFRESH_TAG, SUPPORTED)
        ),
        left_out=tuple(left_out),
    )


async def resolve_wap_selection(
    *,
    dagster_url: str,
    selection: str,
    job_name: str,
    location: str | None,
    repository: str | None = None,
    access_token: str | None = None,
) -> WapSelection:
    """Resolve ``selection`` against the asset graph ``dagster_url`` serves."""
    response = await _graphql(dagster_url, ASSET_NODES_QUERY, {}, access_token=access_token)
    if response.get("errors"):
        raise RuntimeError(f"Dagster could not list assets: {response['errors']}")
    nodes = (response.get("data") or {}).get("assetNodes")
    if not isinstance(nodes, list):
        raise RuntimeError("Dagster returned no asset nodes")
    return resolve_selection_from_nodes(
        nodes, selection, job_name=job_name, location=location, repository=repository
    )
