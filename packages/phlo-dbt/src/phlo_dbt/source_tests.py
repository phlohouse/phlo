"""Run the dbt tests of sources as checks of the asset that loads the source.

dbt runs the tests of a model with the model. It does not build a source, so
its tests are checks that run after the asset that writes the table. When no
single asset writes it, they run with a dbt asset that reads it.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Any

from phlo.dbt_manifest import node_table

from phlo_dbt.asset_checks import dbt_source_checks, extract_dbt_asset_checks
from phlo_dbt.runtime_config import resolve_dbt_target_name
from phlo_dbt.transformer import DbtTransformer

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

    from phlo.capabilities import AssetCheckSpec, CheckResult, RuntimeContext

    from phlo_dbt.translator import DbtSpecTranslator


def source_test_checks(
    manifest: Mapping[str, Any],
    translator: DbtSpecTranslator,
    *,
    project_dir: Path,
    profiles_dir: Path,
) -> list[AssetCheckSpec]:
    """Return one check for each dbt test that reads only sources."""
    return [
        replace(
            check,
            fn=_test_runner(
                unique_id,
                str(manifest["nodes"][unique_id]["name"]),
                translator,
                project_dir=project_dir,
                profiles_dir=profiles_dir,
            ),
            table=node_table(manifest["sources"][source_id]),
            reader=_first_reader(source_id, manifest["nodes"], translator),
        )
        for unique_id, (source_id, check) in dbt_source_checks(
            manifest, translator=translator
        ).items()
    ]


def _first_reader(
    source_id: str, nodes: Mapping[str, Any], translator: DbtSpecTranslator
) -> str | None:
    for props in nodes.values():
        if props.get("resource_type") in {"model", "snapshot"} and source_id in (
            (props.get("depends_on") or {}).get("nodes") or ()
        ):
            return translator.get_asset_key(props)
    return None


def _test_runner(
    unique_id: str,
    name: str,
    translator: DbtSpecTranslator,
    *,
    project_dir: Path,
    profiles_dir: Path,
) -> Callable[[RuntimeContext], CheckResult]:
    def run(runtime: RuntimeContext) -> CheckResult:
        results, manifest = DbtTransformer(
            context=runtime,
            logger=runtime.logger,
            project_dir=project_dir,
            profiles_dir=profiles_dir,
            target=resolve_dbt_target_name(runtime),
            translator=translator,
        ).run_test(name)
        checks = extract_dbt_asset_checks(
            results, manifest, translator=translator, partition_key=runtime.partition_key
        )
        found = next((c for c in checks if c.metadata["test_unique_id"] == unique_id), None)
        if found is None:
            raise RuntimeError(f"dbt gave no result for the test {name}")
        return found

    return run
