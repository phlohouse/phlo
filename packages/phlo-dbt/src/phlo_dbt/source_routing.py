"""Read dbt sources from the run's branch, not the published lakehouse.

A WAP run writes its ingestion tables on an audit branch and runs dbt against
that branch's query catalogue (``iceberg_pipeline-run-...``), so ``ref()``
reads the run's own models. A source declared with ``database: iceberg``, as
many projects write it, names the published catalogue instead: models built in
the run would read last publication's rows and be audited and published as if
they were this run's. Nothing fails; the data is just wrong.

phlo keeps one macro in the project that overrides dbt's ``source()``: a
source on the lakehouse catalogue resolves to the catalogue the run builds in.
Lineage is unchanged (dbt still records the dependency on the source), and
outside a phlo run (the ``phlo_lakehouse_catalog`` var unset) it does nothing.
A project that defines its own ``source`` macro keeps it and routes sources
itself.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml
from phlo.exceptions import PhloConfigError
from phlo.logging import get_logger
from phlo.yaml_reader import load_yaml

logger = get_logger(__name__)

#: dbt var naming the lakehouse catalog sources may be pinned to.
LAKEHOUSE_CATALOG_VAR = "phlo_lakehouse_catalog"
MACRO_FILE = Path("phlo") / "route_sources.sql"
MACRO = """\
{#- Managed by phlo; rewritten when it changes, so edits here are lost.
    In a phlo run on a branch (a write-audit-publish run), a source declared on
    the lakehouse catalogue (database: iceberg) reads the run's branch, like ref()
    does, instead of the live tables. Outside phlo it changes nothing.
    To route sources yourself, define your own `source` macro and delete this file. -#}
{% macro source(source_name, table_name) %}
  {%- set relation = builtins.source(source_name, table_name) -%}
  {%- set lakehouse = var('phlo_lakehouse_catalog', none) -%}
  {%- if lakehouse and relation.database == lakehouse and target.database != lakehouse -%}
    {%- do return(relation.replace_path(database=target.database)) -%}
  {%- endif -%}
  {%- do return(relation) -%}
{% endmacro %}
"""
_OWN_SOURCE_MACRO = re.compile(r"{%-?\s*macro\s+source\s*\(")


def _macro_dirs(project_dir: Path) -> list[Path]:
    try:
        config = load_yaml((project_dir / "dbt_project.yml").read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        config = None
    paths = (config or {}).get("macro-paths") if isinstance(config, dict) else None
    if not isinstance(paths, list) or not paths:
        paths = ["macros"]
    return [project_dir / str(path) for path in paths]


def _user_source_macro(project_dir: Path, managed: Path) -> Path | None:
    for directory in _macro_dirs(project_dir):
        if not directory.is_dir():
            continue
        for path in directory.rglob("*.sql"):
            if path == managed:
                continue
            try:
                if _OWN_SOURCE_MACRO.search(path.read_text(encoding="utf-8")):
                    return path
            except OSError:
                continue
    return None


def ensure_source_routing(project_dir: Path, *, required: bool = False) -> bool:
    """Keep the source-routing macro in the project; return whether sources are routed.

    ``required`` (a run on a branch) turns a project the macro cannot be
    written to into an error, since its sources would read the published
    tables. A project with its own ``source`` macro routes sources itself.
    """
    managed = _macro_dirs(project_dir)[0] / MACRO_FILE
    own = _user_source_macro(project_dir, managed)
    if own is not None:
        if managed.exists():
            # Two `source` macros fail dbt's parse; the project's own wins.
            managed.unlink(missing_ok=True)
        logger.debug("dbt_source_routing_user_macro", path=str(own))
        return True
    try:
        if not managed.is_file() or managed.read_text(encoding="utf-8") != MACRO:
            managed.parent.mkdir(parents=True, exist_ok=True)
            managed.write_text(MACRO, encoding="utf-8")
    except OSError as exc:
        if required:
            raise PhloConfigError(
                message=(
                    f"Cannot write {managed}, which makes dbt sources read this run's branch; "
                    "without it a source declared on the lakehouse catalogue reads the "
                    "live tables"
                ),
                suggestions=[
                    "Make the dbt project's macro directory writable",
                    f"Or commit {MACRO_FILE} (see phlo_dbt.source_routing) to the project",
                ],
            ) from exc
        logger.warning("dbt_source_routing_unwritable", path=str(managed), error=str(exc))
        return False
    return True
