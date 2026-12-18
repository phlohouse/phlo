"""Move an existing dbt project into a phlo lakehouse.

``phlo dbt adopt PATH`` copies a dbt project written for another warehouse
(Snowflake, BigQuery, Databricks, Postgres, DuckDB) into the project's
``workflows/transforms/dbt`` and makes it run on the lakehouse's query engine:

- the copy leaves out build output, installed packages and credentials
  (``target/``, ``dbt_packages/``, ``logs/``, ``profiles.yml``, ``.env``);
- sources, models, seeds and snapshots stop naming a warehouse database, so
  they resolve to the lakehouse catalogue the profile phlo writes points at
  (and to a run's branch in write-audit-publish runs); ``source_schema``
  re-points every source at one lakehouse schema;
- every model, snapshot, test and analysis is checked against the target
  engine's SQL dialect and rewritten where that can be done safely (see
  ``phlo.sql_portability``); the rest is listed with the target form to use.

The original project is never changed. Nothing here names a phlo engine: the
source dialect comes from the project's own dbt profile (or ``--from``), the
target from the engine phlo runs dbt on.
"""

from __future__ import annotations

import ast
import os
import re
import shutil
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from phlo.sql_portability import (
    PortabilityIssue,
    check_sql,
    config_calls,
    display_name,
    port_sql,
    replace_config_calls,
    sql_files,
    validate_dialect,
)

_SKIP_DIRS = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "__pycache__",
        "dbt_packages",
        "dbt_modules",
        "logs",
        "node_modules",
        "target",
    }
)
_SKIP_FILES = frozenset({"profiles.yml", ".user.yml", ".env"})
_DATABASE_KEYS = frozenset({"database", "+database", "target_database", "+target_database"})
_DATABASE_ARGS = frozenset({"database", "target_database"})
_HOOK_ARGS = frozenset({"pre_hook", "post_hook"})
# Model configs only one warehouse's dbt adapter reads; other adapters ignore them.
_WAREHOUSE_CONFIGS = {
    "automatic_clustering": "Snowflake",
    "cluster_by": "Snowflake/BigQuery",
    "copy_grants": "Snowflake",
    "grant_access_to": "BigQuery",
    "hours_to_expiration": "BigQuery",
    "kms_key_name": "BigQuery",
    "labels": "BigQuery",
    "liquid_clustered_by": "Databricks",
    "partition_by": "BigQuery/Databricks",
    "partition_expiration_days": "BigQuery",
    "policy_tags": "BigQuery",
    "query_tag": "Snowflake",
    "require_partition_filter": "BigQuery",
    "secure": "Snowflake",
    "snowflake_warehouse": "Snowflake",
    "target_lag": "Snowflake",
    "tblproperties": "Databricks",
    "transient": "Snowflake",
    "zorder": "Databricks",
}
_HOOK_KEYS = frozenset(
    {
        "on-run-start",
        "on-run-end",
        *(f"{plus}{name}" for plus in ("", "+") for name in ("pre-hook", "post-hook")),
        *(f"{plus}{name}" for plus in ("", "+") for name in ("pre_hook", "post_hook")),
    }
)


class AdoptError(Exception):
    """The project cannot be adopted as asked; the message says what to do."""


@dataclass(slots=True)
class AdoptReport:
    """What adopting a dbt project did, or would do (``dry_run``)."""

    source: Path
    destination: Path
    read: str
    write: str
    dry_run: bool = False
    files: int = 0
    ported: list[str] = field(default_factory=list)
    portable: int = 0
    hand_port: list[PortabilityIssue] = field(default_factory=list)
    edits: list[str] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """JSON-ready form of the report."""
        return {
            "source": str(self.source),
            "destination": str(self.destination),
            "from": self.read,
            "to": self.write,
            "dry_run": self.dry_run,
            "files_copied": self.files,
            "sql_ported": self.ported,
            "sql_unchanged": self.portable,
            "sql_to_port_by_hand": [
                {
                    "source": issue.source,
                    "statement": issue.statement,
                    "reason": issue.reason,
                    "target_reading": issue.target_reading,
                }
                for issue in self.hand_port
            ],
            "edits": self.edits,
            "sources": self.sources,
            "notes": self.notes,
        }


# --- reading the project -------------------------------------------------------


def _load_yaml(path: Path) -> Any:
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise AdoptError(f"Cannot read {path}: {exc}") from exc


def read_project_config(project: Path) -> dict[str, Any]:
    """The project's ``dbt_project.yml``; ``AdoptError`` when it is not a dbt project."""
    path = project / "dbt_project.yml"
    if not path.is_file():
        raise AdoptError(f"{project} is not a dbt project: it has no dbt_project.yml")
    config = _load_yaml(path)
    if not isinstance(config, dict):
        raise AdoptError(f"{path} is not a dbt project file")
    return config


def _profile_files(project: Path, env: Mapping[str, str]) -> list[Path]:
    candidates = [project / "profiles.yml"]
    if env.get("DBT_PROFILES_DIR"):
        candidates.append(Path(env["DBT_PROFILES_DIR"]).expanduser() / "profiles.yml")
    candidates.append(Path.home() / ".dbt" / "profiles.yml")
    return [path for path in candidates if path.is_file()]


@dataclass(frozen=True, slots=True)
class SourceProfile:
    """What the project's own dbt profile says about the warehouse it ran on."""

    adapter: str
    schema: str | None
    path: Path


def detect_source_dialect(
    project: Path, config: Mapping[str, Any], env: Mapping[str, str] | None = None
) -> SourceProfile | None:
    """The warehouse the project was written for, from its own dbt profile.

    Only the adapter ``type`` and ``schema`` of the profile's default target
    are read; no credential is copied or kept.
    """
    profile = config.get("profile")
    if not isinstance(profile, str) or not profile:
        return None
    for path in _profile_files(project, os.environ if env is None else env):
        try:
            profiles = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            continue
        entry = profiles.get(profile) if isinstance(profiles, dict) else None
        if not isinstance(entry, dict):
            continue
        outputs = entry.get("outputs") if isinstance(entry.get("outputs"), dict) else {}
        target = entry.get("target")
        output = outputs.get(target) if isinstance(target, str) else None
        if output is None and len(outputs) == 1:
            output = next(iter(outputs.values()))
        if not isinstance(output, dict):
            continue
        adapter = output.get("type")
        if isinstance(adapter, str) and adapter and "{{" not in adapter:
            schema = output.get("schema") or output.get("dataset")
            usable = isinstance(schema, str) and schema and "{{" not in schema
            return SourceProfile(adapter, schema.lower() if usable else None, path)
    return None


def _config_paths(config: Mapping[str, Any], key: str, default: str) -> list[str]:
    value = config.get(key)
    if isinstance(value, list) and value:
        return [str(item) for item in value]
    return [default]


def sql_paths(project: Path, config: Mapping[str, Any]) -> list[Path]:
    """Directories holding the project's own SQL: models, snapshots, tests, analyses."""
    paths: list[Path] = []
    for key, default in (
        ("model-paths", "models"),
        ("snapshot-paths", "snapshots"),
        ("test-paths", "tests"),
        ("analysis-paths", "analyses"),
    ):
        paths.extend(project / item for item in _config_paths(config, key, default))
    return [path for path in dict.fromkeys(paths) if path.is_dir()]


def _yaml_paths(project: Path, config: Mapping[str, Any]) -> list[Path]:
    roots = [
        project / item
        for key, default in (
            ("model-paths", "models"),
            ("seed-paths", "seeds"),
            ("snapshot-paths", "snapshots"),
            ("analysis-paths", "analyses"),
            ("macro-paths", "macros"),
        )
        for item in _config_paths(config, key, default)
    ]
    files: list[Path] = []
    for root in dict.fromkeys(roots):
        if root.is_dir():
            files.extend(sorted([*root.rglob("*.yml"), *root.rglob("*.yaml")]))
    return files


# --- copying -------------------------------------------------------------------


def _copy_project(source: Path, destination: Path) -> int:
    copied = 0
    for root, dirs, files in os.walk(source):
        dirs[:] = sorted(d for d in dirs if d not in _SKIP_DIRS)
        relative = Path(root).relative_to(source)
        for name in sorted(files):
            if name in _SKIP_FILES:
                continue
            target = destination / relative / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(Path(root) / name, target)
            copied += 1
    return copied


# --- YAML edits that keep comments ------------------------------------------------


@dataclass(slots=True)
class _YamlEdit:
    key: yaml.Node
    value: yaml.Node
    replacement: str | None = None  # None deletes the key


def _scalar(node: yaml.Node) -> bool:
    return isinstance(node, yaml.ScalarNode)


def _mapping_items(node: yaml.Node | None) -> list[tuple[yaml.Node, yaml.Node]]:
    return list(node.value) if isinstance(node, yaml.MappingNode) else []


def _sequence_items(node: yaml.Node | None) -> list[yaml.Node]:
    return list(node.value) if isinstance(node, yaml.SequenceNode) else []


def _get(node: yaml.Node | None, key: str) -> tuple[yaml.Node, yaml.Node] | None:
    for key_node, value_node in _mapping_items(node):
        if _scalar(key_node) and key_node.value == key:
            return key_node, value_node
    return None


def _database_edits_in_config(node: yaml.Node | None) -> list[_YamlEdit]:
    """Database keys anywhere in a config tree (dbt_project.yml models/seeds/snapshots)."""
    edits: list[_YamlEdit] = []
    for key_node, value_node in _mapping_items(node):
        if _scalar(key_node) and key_node.value in _DATABASE_KEYS and _scalar(value_node):
            edits.append(_YamlEdit(key_node, value_node))
        elif isinstance(value_node, yaml.MappingNode):
            edits.extend(_database_edits_in_config(value_node))
    return edits


def _resource_edits(
    root: yaml.Node, source_schema: str | None
) -> tuple[list[_YamlEdit], list[tuple[yaml.Node, str]]]:
    """Edits for a properties file: source databases (and schemas), resource config databases."""
    edits: list[_YamlEdit] = []
    inserts: list[tuple[yaml.Node, str]] = []
    sources = _get(root, "sources")
    for entry in _sequence_items(sources[1] if sources else None):
        database = _get(entry, "database")
        if database and _scalar(database[1]):
            edits.append(_YamlEdit(*database))
        if source_schema is None:
            continue
        schema = _get(entry, "schema")
        if schema and _scalar(schema[1]):
            if schema[1].value != source_schema:
                edits.append(_YamlEdit(*schema, replacement=source_schema))
        else:
            name = _get(entry, "name")
            if name:
                inserts.append((name[0], f"schema: {source_schema}"))
    for kind in ("models", "seeds", "snapshots"):
        found = _get(root, kind)
        for entry in _sequence_items(found[1] if found else None):
            config = _get(entry, "config")
            if config:
                edits.extend(_database_edits_in_config(config[1]))
    return edits, inserts


def _apply_edits(text: str, edits: list[_YamlEdit], inserts: list[tuple[yaml.Node, str]]) -> str:
    lines = text.splitlines(keepends=True)
    operations: list[tuple[int, Callable[[list[str]], None]]] = []
    for edit in edits:
        start = edit.key.start_mark.line
        end_mark = edit.value.end_mark
        end = end_mark.line if end_mark.column > 0 or end_mark.line == start else end_mark.line - 1
        column = edit.key.start_mark.column

        def apply(
            lines: list[str],
            start: int = start,
            end: int = end,
            column: int = column,
            edit: _YamlEdit = edit,
        ) -> None:
            line = lines[start]
            if edit.replacement is not None:
                # Keep whatever follows the old value (a trailing comment, the newline).
                prefix = line[: edit.value.start_mark.column]
                last = edit.value.end_mark.line
                rest = lines[last][edit.value.end_mark.column :] if last < len(lines) else "\n"
                lines[start] = prefix + yaml.safe_dump(edit.replacement).splitlines()[0] + rest
                del lines[start + 1 : last + 1]
                return
            dash = line[:column].rstrip().endswith("-")
            del lines[start : end + 1]
            if dash and start < len(lines):
                following = lines[start]
                if following[:column].strip() == "" and len(following) > column:
                    lines[start] = line[:column] + following[column:]

        operations.append((start, apply))
    for name_key, entry in inserts:
        line_number = name_key.start_mark.line
        column = name_key.start_mark.column

        def insert(
            lines: list[str], at: int = line_number, column: int = column, entry: str = entry
        ) -> None:
            lines.insert(at + 1, " " * column + entry + "\n")

        operations.append((line_number, insert))
    # Bottom-up, so earlier line numbers stay valid.
    for _, operation in sorted(operations, key=lambda item: item[0], reverse=True):
        operation(lines)
    return "".join(lines)


def _strip_config_databases(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: _strip_config_databases(item)
            for key, item in value.items()
            if not (key in _DATABASE_KEYS and not isinstance(item, (dict, list)))
        }
    return value


def _expected_resources(value: Any, source_schema: str | None) -> Any:
    if not isinstance(value, dict):
        return value
    result = dict(value)
    if isinstance(result.get("sources"), list):
        sources = []
        for entry in result["sources"]:
            if isinstance(entry, dict):
                entry = {
                    k: v
                    for k, v in entry.items()
                    if not (k == "database" and not isinstance(v, (dict, list)))
                }
                if source_schema is not None and not isinstance(entry.get("schema"), (dict, list)):
                    if "schema" in entry:
                        entry["schema"] = source_schema
                    else:
                        # Inserted right after name.
                        rebuilt: dict[str, Any] = {}
                        for k, v in entry.items():
                            rebuilt[k] = v
                            if k == "name":
                                rebuilt["schema"] = source_schema
                        entry = rebuilt
            sources.append(entry)
        result["sources"] = sources
    for kind in ("models", "seeds", "snapshots"):
        if isinstance(result.get(kind), list):
            result[kind] = [
                {**entry, "config": _strip_config_databases(entry["config"])}
                if isinstance(entry, dict) and isinstance(entry.get("config"), dict)
                else entry
                for entry in result[kind]
            ]
    return result


def _edit_yaml_file(
    path: Path,
    *,
    project_file: bool,
    source_schema: str | None,
) -> tuple[int, bool]:
    """Apply the edits to one YAML file; return (edits, whether comments were kept)."""
    text = path.read_text(encoding="utf-8")
    try:
        root = yaml.compose(text)
        original = yaml.safe_load(text)
    except yaml.YAMLError:
        return 0, True
    if root is None:
        return 0, True
    if project_file:
        edits = [
            edit
            for kind in ("models", "seeds", "snapshots")
            for edit in _database_edits_in_config((_get(root, kind) or (None, None))[1])
        ]
        inserts: list[tuple[yaml.Node, str]] = []
        expected = (
            {
                key: (
                    _strip_config_databases(value)
                    if key in {"models", "seeds", "snapshots"}
                    else value
                )
                for key, value in original.items()
            }
            if isinstance(original, dict)
            else original
        )
    else:
        edits, inserts = _resource_edits(root, source_schema)
        expected = _expected_resources(original, source_schema)
    if not edits and not inserts:
        return 0, True
    updated = _apply_edits(text, edits, inserts)
    kept = True
    try:
        if yaml.safe_load(updated) != expected:
            raise ValueError("edit changed more than asked")
    except (yaml.YAMLError, ValueError):
        updated = yaml.safe_dump(expected, sort_keys=False)
        kept = False
    path.write_text(updated, encoding="utf-8")
    return len(edits) + len(inserts), kept


# --- notes ---------------------------------------------------------------------------


def _walk(value: Any, path: str = "") -> Iterable[tuple[str, str, Any]]:
    if isinstance(value, dict):
        for key, item in value.items():
            yield path, str(key), item
            yield from _walk(item, f"{path}.{key}" if path else str(key))
    elif isinstance(value, list):
        for item in value:
            yield from _walk(item, path)


def _hook_statements(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [item for item in value if isinstance(item, str)]
    if isinstance(value, dict) and isinstance(value.get("sql"), str):
        return [value["sql"]]
    return []


def _config_arguments(call: str) -> tuple[int, list[tuple[int, int, str, str]]]:
    """Keyword arguments of a ``config(...)`` call as (start, end, key, value) spans.

    Spans index into ``call``; commas inside quotes, brackets or nested calls
    (``env_var('X')``) do not split an argument. Returns the index just past
    the opening parenthesis too, or -1 when the call has none.
    """
    opening = call.find("(")
    if opening < 0:
        return -1, []
    spans: list[tuple[int, int]] = []
    depth, quote, start = 0, "", opening + 1
    for index in range(opening + 1, len(call)):
        char = call[index]
        if quote:
            quote = "" if char == quote and call[index - 1] != "\\" else quote
        elif char in "'\"":
            quote = char
        elif char in "([{":
            depth += 1
        elif char in ")]}" and depth:
            depth -= 1
        elif char == ")" or (char == "," and not depth):
            spans.append((start, index))
            start = index + 1
            if char == ")":
                break
    arguments = []
    for first, last in spans:
        text = call[first:last]
        key, equals, value = text.partition("=")
        if not equals or not key.strip().isidentifier():
            continue
        lead = len(text) - len(text.lstrip())
        trail = len(text.rstrip())
        arguments.append((first + lead, first + trail, key.strip(), value.strip()))
    return opening + 1, arguments


def _drop_database_arguments(call: str) -> str:
    """Remove ``database=`` and ``target_database=`` (any value) from a ``config()`` call."""
    while True:
        opening, arguments = _config_arguments(call)
        index = next(
            (i for i, argument in enumerate(arguments) if argument[2] in _DATABASE_ARGS), None
        )
        if index is None:
            return call
        start, end = arguments[index][0], arguments[index][1]
        if index > 0:
            start = arguments[index - 1][1]  # take the comma before it
        elif index + 1 < len(arguments):
            end = arguments[index + 1][0]  # first argument: take the comma after it
        else:
            start = opening
            end = call.index(")", end)
        call = call[:start] + call[end:]


def _hook_values(value: str) -> list[str]:
    """SQL strings written as a literal hook value; Jinja expressions are left out."""
    try:
        parsed = ast.literal_eval(value)
    except (ValueError, SyntaxError):
        return []
    return _hook_statements(parsed)


def _hook_issues(document: Any, *, read: str, write: str, source: str) -> list[PortabilityIssue]:
    issues: list[PortabilityIssue] = []
    for _, key, value in _walk(document):
        if key in _HOOK_KEYS:
            for statement in _hook_statements(value):
                issues.extend(
                    check_sql(statement, read=read, write=write, source=f"{source} ({key})")
                )
    return issues


def _sql_hook_issues(sql: str, *, read: str, write: str, source: str) -> list[PortabilityIssue]:
    issues: list[PortabilityIssue] = []
    for call in config_calls(sql):
        for _, _, key, value in _config_arguments(call)[1]:
            if key in _HOOK_ARGS:
                for statement in _hook_values(value):
                    issues.extend(
                        check_sql(statement, read=read, write=write, source=f"{source} ({key})")
                    )
    return issues


def _project_notes(
    config: Mapping[str, Any], *, read: str, write: str, source: str
) -> tuple[list[str], list[PortabilityIssue]]:
    notes: list[str] = []
    issues: list[PortabilityIssue] = []
    seen: set[str] = set()
    for _, key, value in _walk(dict(config)):
        bare = key.lstrip("+")
        if bare in _WAREHOUSE_CONFIGS and bare not in seen:
            seen.add(bare)
            notes.append(
                f"{source}: `{bare}` is a {_WAREHOUSE_CONFIGS[bare]} setting that "
                f"{display_name(write)} ignores"
            )
    issues.extend(_hook_issues(dict(config), read=read, write=write, source=source))
    return notes, issues


def _sql_config_notes(sql: str, source: str, write: str) -> list[str]:
    notes = []
    for call in config_calls(sql):
        for name, where in _WAREHOUSE_CONFIGS.items():
            if re.search(rf"\b{name}\s*=", call):
                notes.append(
                    f"{source}: `{name}` is a {where} setting that {display_name(write)} ignores"
                )
    return notes


def _yaml_config_notes(document: Any, source: str, write: str) -> list[str]:
    notes: list[str] = []
    for _, key, value in _walk(document):
        if key != "config" or not isinstance(value, dict):
            continue
        for name in value:
            bare = str(name).lstrip("+")
            if bare in _WAREHOUSE_CONFIGS:
                notes.append(
                    f"{source}: `{bare}` is a {_WAREHOUSE_CONFIGS[bare]} setting that "
                    f"{display_name(write)} ignores"
                )
    return notes


def _source_tables(project: Path, config: Mapping[str, Any]) -> list[str]:
    tables: list[str] = []
    for path in _yaml_paths(project, config):
        try:
            document = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            continue
        sources = document.get("sources") if isinstance(document, dict) else None
        for entry in sources if isinstance(sources, list) else []:
            if not isinstance(entry, dict) or not entry.get("name"):
                continue
            schema = entry.get("schema") or entry["name"]
            for table in entry.get("tables") or []:
                if isinstance(table, dict) and table.get("name"):
                    tables.append(f"{schema}.{table.get('identifier') or table['name']}")
    return sorted(dict.fromkeys(tables))


def _check_dbt_version(config: Mapping[str, Any]) -> str | None:
    required = config.get("require-dbt-version")
    if not required:
        return None
    from importlib.metadata import PackageNotFoundError, version

    from packaging.specifiers import SpecifierSet
    from packaging.version import Version

    try:
        installed = version("dbt-core")
    except PackageNotFoundError:
        return None
    specs = required if isinstance(required, list) else [required]
    try:
        allowed = SpecifierSet(",".join(str(spec).replace(" ", "") for spec in specs))
        if Version(installed) in allowed:
            return None
    except ValueError:
        return f"require-dbt-version {required!r} could not be read; phlo runs dbt {installed}"
    return f"require-dbt-version {required!r} excludes the dbt {installed} phlo runs; widen it"


# --- keeping models apart from the tables they read --------------------------------

_ALIAS = re.compile(r"\balias\s*=\s*(['\"])([^'\"]+)\1")
_SCHEMA_ARG = re.compile(r"\bschema\s*=\s*(['\"])([^'\"]+)\1")
_SEED_PROPERTIES = "_phlo_adopt_seeds.yml"


@dataclass(frozen=True)
class _Resource:
    """A model or seed file, with the relation name it builds and any schema it sets."""

    kind: str
    name: str
    relation: str
    path: Path
    parts: tuple[str, ...]
    schema: str | None
    inherited: dict[str, Any] = field(default_factory=dict)


def _config_value(config: Mapping[str, Any], key: str) -> Any:
    return config.get(f"+{key}", config.get(key))


_SETTING_KEYS = ("schema", "alias", "materialized", "unique_key", "incremental_strategy")


def _settings(block: Mapping[str, Any]) -> dict[str, Any]:
    """The settings phlo reads from one config block, as ``incremental_settings`` names them."""
    found: dict[str, Any] = {}
    for key in _SETTING_KEYS:
        value = _config_value(block, key)
        if value is None or value == "":
            continue
        found[key] = True if key == "unique_key" else str(value)
    return found


def _folder_settings(
    config: Mapping[str, Any], kind: str, project_name: str, parts: Iterable[str]
) -> dict[str, Any]:
    """Settings dbt_project.yml gives a resource; a deeper folder wins over a shallower one."""
    block = config.get(kind)
    node = block.get(project_name) if isinstance(block, dict) else None
    found: dict[str, Any] = {}
    for part in ["", *parts]:
        if part:
            node = node.get(part) if isinstance(node, dict) else None
        if not isinstance(node, dict):
            break
        found.update(_settings(node))
    return found


def _property_settings(
    project: Path, config: Mapping[str, Any]
) -> dict[str, dict[str, dict[str, Any]]]:
    """Resources named in properties files, by kind, with the settings their ``config`` has."""
    found: dict[str, dict[str, dict[str, Any]]] = {"models": {}, "seeds": {}}
    for path in _yaml_paths(project, config):
        try:
            document = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            continue
        for kind in found:
            entries = document.get(kind) if isinstance(document, dict) else None
            for entry in entries if isinstance(entries, list) else []:
                if not isinstance(entry, dict) or not entry.get("name"):
                    continue
                block = entry.get("config")
                found[kind][str(entry["name"])] = (
                    _settings(block) if isinstance(block, dict) else {}
                )
    return found


def _resources(project: Path, config: Mapping[str, Any]) -> list[_Resource]:
    """Every model and seed, with the schema and settings the project already gives it."""
    project_name = str(config.get("name") or project.name)
    properties = _property_settings(project, config)
    resources: list[_Resource] = []
    for kind, key, default, suffix in (
        ("models", "model-paths", "models", ".sql"),
        ("seeds", "seed-paths", "seeds", ".csv"),
    ):
        for root in (project / item for item in _config_paths(config, key, default)):
            if not root.is_dir():
                continue
            for file in sorted(root.rglob(f"*{suffix}")):
                parts = file.relative_to(root).with_suffix("").parts
                inherited = {
                    **_folder_settings(config, kind, project_name, parts),
                    **properties[kind].get(file.stem, {}),
                }
                relation = str(inherited.get("alias") or file.stem)
                schema = inherited.get("schema")
                if kind == "models":
                    for call in config_calls(file.read_text(encoding="utf-8")):
                        alias, named = _ALIAS.search(call), _SCHEMA_ARG.search(call)
                        relation = alias.group(2) if alias else relation
                        schema = named.group(2) if named else schema
                resources.append(
                    _Resource(kind, file.stem, relation.lower(), file, parts, schema, inherited)
                )
    return resources


def model_settings(project: Path, config: Mapping[str, Any]) -> dict[Path, dict[str, Any]]:
    """Each model file's dbt settings from outside the file (dbt_project.yml, properties)."""
    return {
        resource.path: resource.inherited
        for resource in _resources(project, config)
        if resource.kind == "models"
    }


def _source_tables_by_schema(project: Path, config: Mapping[str, Any]) -> dict[str, set[str]]:
    sources: dict[str, set[str]] = {}
    for path in _yaml_paths(project, config):
        try:
            document = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            continue
        entries = document.get("sources") if isinstance(document, dict) else None
        for entry in entries if isinstance(entries, list) else []:
            if not isinstance(entry, dict) or not entry.get("name"):
                continue
            schema = str(entry.get("schema") or entry["name"]).lower()
            sources.setdefault(schema, set())
            for table in entry.get("tables") or []:
                if isinstance(table, dict) and table.get("name"):
                    sources.setdefault(schema, set()).add(
                        str(table.get("identifier") or table["name"]).lower()
                    )
    return sources


def _give_model_schema(path: Path, schema: str) -> None:
    """Add a ``config(schema=...)`` call to the model; dbt merges it with any other config."""
    text = path.read_text(encoding="utf-8")
    path.write_text("{{ config(schema='" + schema + "') }}\n" + text, encoding="utf-8")


def _give_seed_schemas(project: Path, seeds: list[_Resource], schema: str) -> Path:
    """Write a properties file that gives each seed ``schema``."""
    path = seeds[0].path.parents[len(seeds[0].parts) - 1] / _SEED_PROPERTIES
    document = {
        "version": 2,
        "seeds": [{"name": seed.name, "config": {"schema": schema}} for seed in seeds],
    }
    path.write_text(
        "# Written by phlo dbt adopt: these seeds share a name with a source table.\n"
        + yaml.safe_dump(document, sort_keys=False),
        encoding="utf-8",
    )
    return path


def _give_listed_seed_schema(
    project: Path, config: Mapping[str, Any], name: str, schema: str
) -> Path | None:
    """Add ``config: schema`` to the seed's existing properties entry, keeping comments.

    Returns the file changed, or None when the entry's layout could not be
    edited safely (the caller then stops rather than leave the clash).
    """
    for path in _yaml_paths(project, config):
        text = path.read_text(encoding="utf-8")
        try:
            root = yaml.compose(text)
            expected = yaml.safe_load(text)
        except yaml.YAMLError:
            continue
        seeds = _get(root, "seeds")
        for entry in _sequence_items(seeds[1] if seeds else None):
            name_item = _get(entry, "name")
            if not name_item or name_item[1].value != name:
                continue
            if getattr(entry, "flow_style", False):
                return None
            lines = text.splitlines(keepends=True)
            settings = _get(entry, "config")
            if settings is None:
                column = name_item[0].start_mark.column
                at = name_item[1].end_mark.line + 1
                added = [" " * column + "config:\n", " " * (column + 2) + f"schema: {schema}\n"]
            else:
                children = _mapping_items(settings[1])
                if not children or getattr(settings[1], "flow_style", False):
                    return None
                at = settings[0].start_mark.line + 1
                added = [" " * children[0][0].start_mark.column + f"schema: {schema}\n"]
            if at > len(lines) or (lines and not lines[-1].endswith("\n")):
                return None
            updated = "".join([*lines[:at], *added, *lines[at:]])
            for item in expected["seeds"]:
                if isinstance(item, dict) and item.get("name") == name:
                    item["config"] = {**(item.get("config") or {}), "schema": schema}
            try:
                if yaml.safe_load(updated) != expected:
                    return None
            except yaml.YAMLError:
                return None
            path.write_text(updated, encoding="utf-8")
            return path
    return None


def _custom_schema_as_written(project: Path, config: Mapping[str, Any]) -> bool:
    """Whether the project overrides generate_schema_name (most overrides use it as written)."""
    for root in (project / item for item in _config_paths(config, "macro-paths", "macros")):
        for file in sql_files([root]) if root.is_dir() else []:
            if re.search(r"macro\s+generate_schema_name\b", file.read_text(encoding="utf-8")):
                return True
    return False


def _separate_models(
    project: Path,
    config: Mapping[str, Any],
    report: AdoptReport,
    *,
    model_schema: str,
    preferred: str | None,
) -> None:
    """Give a model or seed its own schema when it would replace a source table.

    In the warehouse, sources and models often lived in different databases;
    in the lakehouse they share one catalogue, so a model named like the raw
    table it reads would write over it. A resource clashes when the schema it
    builds in (after any schema it already sets in dbt_project.yml folders,
    its properties or its own ``config()``) holds a source table of the same
    name (or alias); only those resources change, so no other model moves.
    """
    sources = _source_tables_by_schema(project, config)
    as_written = _custom_schema_as_written(project, config)
    default = model_schema.lower()

    def built(custom: str | None) -> str:
        # dbt's own generate_schema_name appends a custom schema to the target's.
        if custom is None:
            return default
        return custom.lower() if as_written else f"{default}_{custom.lower()}"

    clashes = [
        resource
        for resource in _resources(project, config)
        if resource.relation in sources.get(built(resource.schema), set())
    ]
    if not clashes:
        return
    taken = set(sources) | {default}
    candidates = [preferred, "analytics", *(f"analytics_{n}" for n in range(2, 100))]
    choice = next(
        candidate
        for candidate in candidates
        if candidate and built(candidate) not in taken and candidate.lower() not in taken
    )
    properties = _property_settings(project, config)
    seeds: list[_Resource] = []
    for resource in clashes:
        relative = resource.path.relative_to(project).as_posix()
        if resource.kind == "models":
            _give_model_schema(resource.path, choice)
            report.edits.append(
                f"{relative}: builds in schema {choice}, because it would otherwise write over "
                f"the source table {resource.relation} in {model_schema}"
            )
        elif resource.name in properties["seeds"]:
            path = _give_listed_seed_schema(project, config, resource.name, choice)
            if path is None:
                raise AdoptError(
                    f"{relative} would write over the source table {resource.relation} in "
                    f"{model_schema}, and its properties entry could not be given a schema; "
                    "add `config: {schema: ...}` to it and adopt again"
                )
            report.edits.append(
                f"{path.relative_to(project).as_posix()}: seed {resource.name} builds in schema "
                f"{choice}, because it would otherwise write over the source table "
                f"{resource.relation} in {model_schema}"
            )
        else:
            seeds.append(resource)
    if seeds:
        path = _give_seed_schemas(project, seeds, choice)
        report.edits.append(
            f"{path.relative_to(project).as_posix()}: seeds "
            f"{', '.join(seed.name for seed in seeds)} build in schema {choice}, because they "
            f"would otherwise write over the source tables in {model_schema}"
        )


# --- adopting --------------------------------------------------------------------------


def adopt_project(
    source: Path,
    destination: Path,
    *,
    read: str,
    write: str,
    source_schema: str | None = None,
    port: bool = True,
    dry_run: bool = False,
    model_schema: str | None = None,
    profile_schema: str | None = None,
    known_functions: Collection[str] = (),
) -> AdoptReport:
    """Copy ``source`` to ``destination`` and make it run on ``write``.

    Raises ``AdoptError`` when ``source`` is not a dbt project or
    ``destination`` already holds files. ``model_schema`` is the schema phlo
    builds models in; a model or seed that would write over a source table
    there is given its own schema (``profile_schema``, the warehouse's, when
    it is free).
    """
    source = source.resolve()
    destination = destination.resolve()
    read, write = validate_dialect(read), validate_dialect(write)
    config = read_project_config(source)
    if destination == source or source in destination.parents:
        raise AdoptError("Copy the project somewhere outside itself")
    if destination.exists() and any(destination.iterdir()):
        raise AdoptError(
            f"{destination} already has files; choose another place with --into "
            "or move the existing project first"
        )
    report = AdoptReport(source, destination, read, write, dry_run=dry_run)
    # A dry run works on a scratch copy, so the report is the one a real run gives.
    if dry_run:
        import tempfile

        scratch = Path(tempfile.mkdtemp(prefix="phlo-dbt-adopt-"))
        working = scratch / "project"
    else:
        scratch = None
        working = destination
    try:
        report.files = _copy_project(source, working)
        _adapt(
            working,
            config,
            report,
            source_schema=source_schema,
            port=port,
            known=known_functions,
        )
        if model_schema:
            _separate_models(
                working, config, report, model_schema=model_schema, preferred=profile_schema
            )
    finally:
        if scratch is not None:
            shutil.rmtree(scratch, ignore_errors=True)
    return report


def _relative(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def _adapt(
    project: Path,
    config: Mapping[str, Any],
    report: AdoptReport,
    *,
    source_schema: str | None,
    port: bool,
    known: Collection[str] = (),
) -> None:
    read, write = report.read, report.write
    project_file = project / "dbt_project.yml"
    changed, kept = _edit_yaml_file(project_file, project_file=True, source_schema=None)
    if changed:
        report.edits.append(f"dbt_project.yml: removed {changed} warehouse database setting(s)")
        if not kept:
            report.notes.append("dbt_project.yml was rewritten without its comments")
    for path in _yaml_paths(project, config):
        try:
            document = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            document = None
        report.notes.extend(_yaml_config_notes(document, _relative(path, project), write))
        report.hand_port.extend(
            _hook_issues(document, read=read, write=write, source=_relative(path, project))
        )
        changed, kept = _edit_yaml_file(path, project_file=False, source_schema=source_schema)
        if changed:
            report.edits.append(
                f"{_relative(path, project)}: re-pointed {changed} database/schema setting(s) "
                "at the lakehouse"
            )
            if not kept:
                report.notes.append(
                    f"{_relative(path, project)} was rewritten without its comments"
                )
    notes, hook_issues = _project_notes(config, read=read, write=write, source="dbt_project.yml")
    report.notes.extend(notes)
    report.hand_port.extend(hook_issues)
    version_note = _check_dbt_version(config)
    if version_note:
        report.notes.append(version_note)
    settings = model_settings(project, config)
    for file in sql_files(sql_paths(project, config)):
        relative = _relative(file, project)
        inherited = settings.get(file)
        text = file.read_text(encoding="utf-8")
        cleaned = replace_config_calls(text, _drop_database_arguments)
        if cleaned != text:
            report.edits.append(f"{relative}: removed the warehouse database from config()")
        report.notes.extend(_sql_config_notes(cleaned, relative, write))
        report.hand_port.extend(_sql_hook_issues(cleaned, read=read, write=write, source=relative))
        if port:
            result = port_sql(
                cleaned, read=read, write=write, source=relative, known=known, inherited=inherited
            )
            final = result.sql if result.sql is not None else cleaned
            if result.changed:
                report.ported.append(relative)
            elif not result.issues:
                report.portable += 1
            report.hand_port.extend(result.issues)
        else:
            final = cleaned
            issues = check_sql(
                cleaned, read=read, write=write, source=relative, known=known, inherited=inherited
            )
            report.hand_port.extend(issues)
            if not issues:
                report.portable += 1
        if final != text:
            file.write_text(final, encoding="utf-8")
    report.sources = _source_tables(project, config)
