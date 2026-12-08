"""Provider-neutral transformation authoring decorators.

The sql() decorator registers a transform asset at import time: SQL is
captured eagerly by calling the function with no arguments, and
functions with required parameters yield no static SQL rather than
deferring evaluation. Assets accumulate in a module-level list owned by
the core provider; clear_transform_assets() exists for test isolation.

SQL declarations require a transformation provider named ``transform`` and
its asset-provider bridge, as supplied by ``phlo-transform``. Without them,
sql() fails rather than registering an unreachable asset. This provider-neutral
authoring API is not scheduled for removal.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable

from phlo._flow_authoring import (
    AssetDependency,
    append_asset,
    asset_key,
    build_run,
    contract_metadata,
    normalize_asset_deps,
)
from phlo.capabilities.specs import AssetSpec
from phlo.contracts import SLA, Consumer
from phlo.plugins.discovery._plugin_loading import discover_plugins
from phlo.wap_approval import approval_tags

_TRANSFORM_ASSETS: list[AssetSpec] = []


def sql(
    *,
    table: str,
    depends_on: list[AssetDependency] | None = None,
    materialized: str = "table",
    group: str = "transform",
    owner: str | None = None,
    consumers: list[Consumer | str] | None = None,
    sla: SLA | None = None,
    description: str | None = None,
    approve: bool = False,
) -> Callable[[Callable[..., str]], Callable[..., str]]:
    """Register a SQL transform asset.

    Requires the ``transform`` transformation and asset providers. Install
    ``phlo-transform`` or use dbt/provider-specific asset declarations instead.
    ``approve=True`` holds publication of the table until a person approves the
    run's audited WAP candidate.
    """

    approval = approval_tags(approve)
    from phlo.plugins.discovery._plugin_lifecycle import register_plugin_with_lifecycle
    from phlo.plugins.discovery.registry import get_global_registry

    registry = get_global_registry()
    for family in ("transformation_provider", "asset_provider"):
        if registry.get(family, "transform") is not None:
            continue
        for plugin in discover_plugins(plugin_type=family, auto_register=False)[family]:
            if plugin.metadata.name == "transform":
                register_plugin_with_lifecycle(family, plugin, replace=False)
    if (
        registry.get("transformation_provider", "transform") is None
        or registry.get("asset_provider", "transform") is None
    ):
        raise ModuleNotFoundError(
            "phlo.transform.sql requires the transform transformation and asset providers. "
            "Install phlo-transform when available, or define transformations in dbt "
            "or through an explicit asset-provider plugin instead."
        )

    def _decorator(fn: Callable[..., str]) -> Callable[..., str]:
        sql_text = _static_sql_text(fn)
        append_asset(
            _TRANSFORM_ASSETS,
            AssetSpec(
                key=asset_key("transform", table),
                group=group,
                description=description or fn.__doc__,
                kinds={"sql", "transform"},
                tags={
                    "provider": "core",
                    "asset_type": "transform",
                    "transform_type": "sql",
                    "materialized": materialized,
                    **approval,
                },
                metadata={
                    "table": table,
                    "sql": sql_text,
                    "materialized": materialized,
                    **contract_metadata(owner=owner, consumers=consumers, sla=sla),
                },
                deps=normalize_asset_deps(depends_on),
                run=build_run(fn),
            ),
        )
        return fn

    return _decorator


# SQL is captured eagerly at decoration time by calling fn() with no arguments.
# A function with required parameters cannot be called here, so its SQL is
# treated as unavailable (None) rather than deferring evaluation to run time.
def _static_sql_text(fn: Callable[..., str]) -> str | None:
    signature = inspect.signature(fn)
    required_parameters = [
        parameter
        for parameter in signature.parameters.values()
        if parameter.default is inspect.Parameter.empty
        and parameter.kind
        in {
            inspect.Parameter.POSITIONAL_ONLY,
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
            inspect.Parameter.KEYWORD_ONLY,
        }
    ]
    if required_parameters:
        return None
    return fn()


def get_transform_assets() -> list[AssetSpec]:
    """Return registered transform asset specs."""
    return list(_TRANSFORM_ASSETS)


def clear_transform_assets() -> None:
    """Clear registered transform asset specs."""
    _TRANSFORM_ASSETS.clear()


__all__ = ["clear_transform_assets", "get_transform_assets", "sql"]
