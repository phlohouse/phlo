"""What a dbt model must not do in a run on a private copy (``phlo try``).

The run points dbt at the copy's catalog, and everything that follows the
profile goes there. A model that sets ``database`` itself, or a hook that
names the live catalog in its SQL, does not follow the profile: it would write
the live tables. Such a build is refused before dbt starts.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

from phlo.capabilities import RuntimeContext
from phlo.capabilities.refs import is_try_ref
from phlo.capabilities.runtime import routing_from_context
from phlo.exceptions import PhloConfigError

from phlo_dbt.runtime_config import resolve_dbt_runtime_config
from phlo_dbt.settings import get_settings

_WRITTEN = ("model", "seed", "snapshot")


def _hook_sql(config: Mapping[str, Any]) -> list[str]:
    hooks: list[Any] = []
    for name in ("pre-hook", "post-hook"):
        value = config.get(name)
        hooks.extend(value if isinstance(value, (list, tuple)) else [value])
    return [str(hook.get("sql") if isinstance(hook, Mapping) else hook) for hook in hooks if hook]


def live_writes(
    nodes: Iterable[Mapping[str, Any]], *, live_catalog: str, run_catalog: str
) -> list[str]:
    """Describe everything in ``nodes`` that would write outside ``run_catalog``."""
    if run_catalog == live_catalog:
        # The copy is served under the live catalog's name and nothing else is
        # attached, so a fixed name reaches the copy too.
        names_live = None
    else:
        names_live = re.compile(rf"(?<![\w.-])\"?{re.escape(live_catalog)}\"?\s*\.", re.IGNORECASE)
    found: list[str] = []
    for node in nodes:
        name = f"{node.get('resource_type')} {node.get('name')}"
        config = node.get("config")
        config = config if isinstance(config, Mapping) else {}
        if node.get("resource_type") in _WRITTEN:
            database = config.get("database")
            if database and str(database).lower() != run_catalog.lower():
                found.append(f"{name} sets database: {database}")
        statements = _hook_sql(config)
        if node.get("resource_type") == "operation":
            statements.append(str(node.get("raw_code") or ""))
        if names_live and any(names_live.search(sql) for sql in statements):
            found.append(f"a hook of {name} names the live catalog {live_catalog}")
    return found


def refuse_live_writes(
    runtime: RuntimeContext, manifest: Mapping[str, Any], selected: Iterable[str]
) -> None:
    """Stop a run on a private copy whose dbt nodes would write the live tables."""
    if not is_try_ref(routing_from_context(runtime).ref):
        return
    nodes = manifest.get("nodes") or {}
    wanted = [nodes[uid] for uid in selected if uid in nodes]
    # Hooks of the whole project (on-run-start, on-run-end) run in every build.
    wanted += [node for node in nodes.values() if node.get("resource_type") == "operation"]
    config = resolve_dbt_runtime_config(runtime)
    found = live_writes(
        wanted,
        live_catalog=get_settings().dbt_query_catalog,
        run_catalog=str(config.engine_output.get("database") or config.catalog),
    )
    if found:
        raise PhloConfigError(
            message="This would write live tables from a private copy: " + "; ".join(found),
            suggestions=[
                "Drop the fixed database, or use {{ target.database }} in the hook",
                "Nothing was built, and the live tables were not touched",
            ],
        )


def model_unique_key(
    unique_id: str, props: Mapping[str, Any], nodes: Mapping[str, Any]
) -> list[str]:
    """Return the columns that identify a row: the model's ``unique_key``, else a unique test's."""
    config = props.get("config")
    declared = config.get("unique_key") if isinstance(config, Mapping) else None
    if isinstance(declared, str) and declared.strip():
        return [part.strip() for part in declared.split(",")]
    if isinstance(declared, (list, tuple)) and declared:
        return [str(part) for part in declared]
    for test in nodes.values():
        if not isinstance(test, Mapping) or test.get("attached_node") != unique_id:
            continue
        metadata = test.get("test_metadata")
        metadata = metadata if isinstance(metadata, Mapping) else {}
        config = test.get("config")
        if isinstance(config, Mapping) and config.get("where"):
            # Unique among some rows only.
            continue
        arguments = metadata.get("kwargs")
        arguments = arguments if isinstance(arguments, Mapping) else {}
        if metadata.get("name") == "unique" and arguments.get("column_name"):
            return [str(arguments["column_name"])]
        columns = arguments.get("combination_of_columns")
        if metadata.get("name") == "unique_combination_of_columns" and isinstance(columns, list):
            return [str(column) for column in columns]
    return []
