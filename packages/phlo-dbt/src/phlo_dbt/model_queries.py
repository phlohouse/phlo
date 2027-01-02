"""The SQL that dbt would run for each model, worked out without dbt and a database.

phlo follows columns through it, so it is needed before a model is built for the first
time. The manifest of ``dbt parse`` has only the SQL as it was written, with the macros
that it uses beside it, and those are filled in here. A model that asks the database
something while it is rendered cannot be filled in like that. It is then reported
without its SQL, and why.
"""

from __future__ import annotations

import datetime
import json
import os
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jinja2 import Undefined
from jinja2.exceptions import TemplateError
from jinja2.sandbox import SandboxedEnvironment
from phlo.column_origins import ModelQuery
from phlo.dbt_manifest import node_table, tables_read
from phlo.yaml_reader import load_yaml
from phlo.yaml_writer import dump_yaml

_BUILT = frozenset({"model", "snapshot"})
# dbt's own macros are written for each adapter, or else for all.
_ADAPTER_FAMILY = {"redshift": ("postgres",), "databricks": ("spark",)}
_ASKS = "its SQL depends on what is in the database"


class _CannotRender(Exception):
    """A model whose SQL cannot be told from the manifest."""


class _Returned(Exception):
    """What a macro gives back with ``return``."""

    def __init__(self, value: Any) -> None:
        self.value = value


def project_variables(path: Path) -> dict[str, Any]:
    """The ``vars`` of the project, each also under the name of its package."""
    file = path / "dbt_project.yml"
    document = load_yaml(file.read_text(encoding="utf-8")) if file.is_file() else None
    found = (document or {}).get("vars") if isinstance(document, Mapping) else None
    return dict(found) if isinstance(found, Mapping) else {}


def queries_in(
    manifest: Mapping[str, Any], variables: Mapping[str, Any] | None = None
) -> tuple[ModelQuery, ...]:
    """The SQL of every model and snapshot in ``manifest``."""
    rendering = _Rendering(manifest, variables or {})
    found = []
    for unique_id, node in (manifest.get("nodes") or {}).items():
        if node.get("resource_type") not in _BUILT:
            continue
        table = node_table(node)
        sql: tuple[str, ...] = ()
        why = None
        if str(node.get("language") or "sql") != "sql":
            why = f"it is written in {str(node['language']).capitalize()}"
        else:
            try:
                sql = rendering.sql_of(node)
            except _CannotRender as exc:
                why = str(exc)
        found.append(
            ModelQuery(
                table=(table or _own_name(unique_id)).lower(),
                sql=sql,
                dialect=rendering.dialect,
                reads=tuple(one.lower() for one in tables_read(manifest, unique_id)),
                why=why,
                built=table is not None,
            )
        )
    return tuple(found)


def _own_name(unique_id: str) -> str:
    """What an ephemeral model is called in the SQL of the models that read it."""
    return f"__dbt_ephemeral.{re.sub(r'[^A-Za-z0-9_]', '_', unique_id)}"


@dataclass(frozen=True)
class _Relation:
    """A table as the macros of dbt see it."""

    database: str | None
    schema: str | None
    identifier: str

    name = property(lambda self: self.identifier)
    table = property(lambda self: self.identifier)

    def include(self, **_parts: bool) -> _Relation:
        return self

    quote = include

    def __str__(self) -> str:
        parts = [part for part in (self.schema, self.identifier) if part]
        return ".".join('"' + part.replace('"', '""') + '"' for part in parts)


class _Asks:
    """Stands for what only the database can answer, and says so when it is used."""

    def _refuse(self, *_args: Any, **_kwargs: Any) -> Any:
        raise _CannotRender(_ASKS)

    __call__ = __getattr__ = __getitem__ = __iter__ = __str__ = __bool__ = __len__ = _refuse


class _Adapter:
    def __init__(self, rendering: _Rendering) -> None:
        self._rendering = rendering

    def dispatch(self, macro_name: str, macro_namespace: str | None = None) -> Callable[..., Any]:
        return self._rendering.dispatched(macro_name, macro_namespace)

    def quote(self, name: str) -> str:
        return f'"{name}"'

    def type(self) -> str:
        return self._rendering.dialect

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):
            raise AttributeError(name)
        return _Asks()


class _Config:
    """``config(...)`` in a model says nothing of its SQL; ``config.get`` reads it."""

    def __init__(self, values: Mapping[str, Any]) -> None:
        self._values = values

    def __call__(self, *_args: Any, **_kwargs: Any) -> str:
        return ""

    def get(self, name: str, default: Any = None, **_checks: Any) -> Any:
        value = self._values.get(name)
        return default if value is None else value

    require = get


class _Unknown(Undefined):
    """A name that dbt knows and this module does not."""

    def _refuse(self, *_args: Any, **_kwargs: Any) -> Any:
        raise _CannotRender(f"its SQL uses {self._undefined_name}, which phlo cannot fill in")

    __call__ = __getattr__ = __getitem__ = __iter__ = __str__ = _refuse


class _Rendering:
    def __init__(self, manifest: Mapping[str, Any], variables: Mapping[str, Any]) -> None:
        metadata = manifest.get("metadata") or {}
        self.dialect = str(metadata.get("adapter_type") or "")
        self._project = str(metadata.get("project_name") or "")
        self._variables = variables
        self._entries = {**(manifest.get("sources") or {}), **(manifest.get("nodes") or {})}
        self._macros: dict[tuple[str, str], str] = {
            (str(macro.get("package_name")), str(macro.get("name"))): str(macro["macro_sql"])
            for macro in (manifest.get("macros") or {}).values()
            if macro.get("macro_sql")
        }
        self._packages = {package for package, _ in self._macros}
        self._node: Mapping[str, Any] = {}
        self._incremental = False
        self._environment = SandboxedEnvironment(
            extensions=["jinja2.ext.do", "jinja2.ext.loopcontrols"], undefined=_Unknown
        )
        self._environment.globals.update(self._names())
        self._callables: dict[tuple[str, str], Callable[..., Any]] = {}

    def sql_of(self, node: Mapping[str, Any]) -> tuple[str, ...]:
        """The SQL of ``node``, twice where it is another for a table that is there already."""
        written = str(node.get("raw_code") or "")
        if not written.strip():
            raise _CannotRender("dbt's manifest has no SQL for it")
        self._node = node
        found = []
        for incremental in (False, True) if "is_incremental" in written else (False,):
            self._incremental = incremental
            found.append(self._render(written))
        return tuple(dict.fromkeys(found))

    def _render(self, written: str) -> str:
        package = str(self._node.get("package_name") or self._project)
        known = {
            "config": _Config(self._node.get("config") or {}),
            "this": self._relation(self._node),
            "model": self._node,
            **self._macros_for(package),
        }
        try:
            return self._environment.from_string(written).render(known)
        except _CannotRender:
            raise
        except (TemplateError, _Returned, TypeError, ValueError, LookupError) as exc:
            raise _CannotRender("phlo cannot fill in the macros in its SQL") from exc

    # -- the macros ----------------------------------------------------------------------------

    def _macros_for(self, package: str) -> dict[str, Any]:
        """The macros as a template of ``package`` calls them: its own win over the others."""
        by_name: dict[str, Any] = {}
        for owner in ("dbt", f"dbt_{self.dialect}", self._project, package):
            by_name |= {
                name: self._macro(owner, name) for where, name in self._macros if where == owner
            }
        # dbt has these as macros too, which ask the database.
        own = {"is_incremental": lambda: self._incremental}
        for asks in ("run_query", "statement", "load_result", "load_relation"):
            own[asks] = _Asks()
        packages = {name: _Package(self, name) for name in self._packages}
        return {**packages, **by_name, **own}

    def _macro(self, package: str, name: str) -> Callable[..., Any]:
        key = (package, name)
        if key not in self._callables:

            def call(*args: Any, **kwargs: Any) -> Any:
                template = self._environment.from_string(self._macros[key])
                context = template.new_context(self._macros_for(package))
                # Running the text around a macro defines it, also one that begins with `_`.
                for _ in template.root_render_func(context):
                    pass
                macro = context.vars.get(name)
                if macro is None:
                    raise _CannotRender(f"its SQL uses {name}, which phlo cannot fill in")
                try:
                    return macro(*args, **kwargs)
                except _Returned as returned:
                    return returned.value

            self._callables[key] = call
        return self._callables[key]

    def macro_of(self, package: str, name: str) -> Callable[..., Any]:
        """A macro that is called with the name of its package."""
        if (package, name) == ("dbt_utils", "star"):
            return _star
        if (package, name) not in self._macros:
            raise _CannotRender(f"its SQL uses {package}.{name}, which phlo cannot fill in")
        return self._macro(package, name)

    def dispatched(self, name: str, package: str | None) -> Callable[..., Any]:
        """The macro that dbt picks for the adapter in use."""
        name = name.rpartition(".")[2]
        prefixes = (self.dialect, *_ADAPTER_FAMILY.get(self.dialect, ()), "default")
        owners = dict.fromkeys(
            [self._project, package or self._project, f"dbt_{self.dialect}", "dbt"]
        )
        for prefix in prefixes:
            for owner in owners:
                if (owner, f"{prefix}__{name}") in self._macros:
                    return self._macro(owner, f"{prefix}__{name}")
        raise _CannotRender(f"its SQL uses {name}, which phlo cannot fill in")

    # -- what else a template can use ----------------------------------------------------------

    def _names(self) -> dict[str, Any]:
        def give_back(value: Any = None) -> None:
            raise _Returned(value)

        def refuse(*_args: Any, **_kwargs: Any) -> None:
            raise _CannotRender("its SQL has an error that one of its macros reports")

        now = datetime.datetime.now(datetime.UTC)
        return {
            "ref": self._ref,
            "source": self._source,
            "var": _Var(self),
            "env_var": self._env_var,
            "target": {
                "name": "",
                "type": self.dialect,
                "schema": "",
                "database": "",
                "profile_name": "",
                "threads": 1,
            },
            "adapter": _Adapter(self),
            "api": {"Column": _Column(), "Relation": _Asks()},
            "graph": _Asks(),
            "builtins": {"ref": self._ref, "source": self._source, "config": _Config({})},
            "exceptions": {
                "raise_compiler_error": refuse,
                "raise_not_implemented": refuse,
                "warn": lambda *_args: "",
            },
            "return": give_back,
            "execute": True,
            "flags": {"FULL_REFRESH": False, "WHICH": "run"},
            "log": lambda *_args, **_kwargs: "",
            "print": lambda *_args, **_kwargs: "",
            "tojson": lambda value, default=None: json.dumps(value),
            "fromjson": lambda text, default=None: json.loads(text),
            "toyaml": lambda value, default=None: dump_yaml(value),
            "fromyaml": lambda text, default=None: load_yaml(text),
            "set": lambda value, default=None: set(value),
            "zip": lambda *lists, default=None: list(zip(*lists, strict=False)),
            "modules": {"datetime": datetime, "re": _Patterns()},
            "run_started_at": now,
            "invocation_id": "phlo",
            "dbt_version": "",
            "project_name": self._project,
        }

    def _env_var(self, name: str, default: str | None = None) -> str:
        value = os.environ.get(name, default)
        if value is None:
            raise _CannotRender(f"the environment variable {name} that its SQL uses is not set")
        return value

    def variable(self, name: str, default: Any = None) -> Any:
        package = str(self._node.get("package_name") or self._project)
        own = self._variables.get(package)
        for values in (own if isinstance(own, Mapping) else {}, self._variables):
            if name in values:
                return values[name]
        # The run gives some, such as the day of a partition. Which value is no matter here.
        return name if default is None else default

    def has_variable(self, name: str) -> bool:
        return self.variable(name, _MISSING) is not _MISSING

    def _ref(self, *names: str, **_version: Any) -> _Relation:
        package, name = (names[0], names[1]) if len(names) > 1 else (None, names[0])
        version = _version.get("v", _version.get("version"))
        fitting = [
            entry
            for entry in self._read_by_node()
            if entry.get("resource_type") != "source"
            and entry.get("name") == name
            and package in (None, entry.get("package_name"))
        ]
        exact = [one for one in fitting if str(one.get("version")) == str(version)]
        if not (found := (exact if version is not None else fitting) or fitting):
            raise _CannotRender(f"phlo cannot tell which table {name} in its SQL is")
        return self._relation(found[0])

    def _source(self, source: str, table: str) -> _Relation:
        for entry in self._read_by_node():
            if (entry.get("source_name"), entry.get("name")) == (source, table):
                return self._relation(entry)
        raise _CannotRender(f"phlo cannot tell which table {source}.{table} in its SQL is")

    def _read_by_node(self) -> Iterable[Mapping[str, Any]]:
        listed = (self._node.get("depends_on") or {}).get("nodes") or ()
        return [self._entries[one] for one in listed if one in self._entries]

    def _relation(self, entry: Mapping[str, Any]) -> _Relation:
        if (table := node_table(entry)) is None:
            schema, _, name = _own_name(str(entry.get("unique_id"))).partition(".")
            return _Relation(None, schema, name)
        schema, _, name = table.partition(".")
        return _Relation(entry.get("database"), schema, name)


_MISSING = object()


class _Var:
    """``var('day')`` and ``var.has_var('day')``."""

    def __init__(self, rendering: _Rendering) -> None:
        self._rendering = rendering

    def __call__(self, name: str, default: Any = None) -> Any:
        return self._rendering.variable(name, default)

    def has_var(self, name: str) -> bool:
        return self._rendering.has_variable(name)


class _Package:
    """A package of macros, such as ``dbt_utils``."""

    def __init__(self, rendering: _Rendering, name: str) -> None:
        self._rendering = rendering
        self._name = name

    def __getattr__(self, name: str) -> Callable[..., Any]:
        if name.startswith("__"):
            raise AttributeError(name)
        return self._rendering.macro_of(self._name, name)


class _Column:
    """``api.Column``, as far as macros use it to name types."""

    def translate_type(self, name: str) -> str:
        return name

    def string_type(self, size: int | None = None) -> str:
        return f"varchar({size})" if size else "varchar"

    def numeric_type(self, name: str, precision: Any = None, scale: Any = None) -> str:
        return f"{name}({precision}, {scale})" if precision else name


def _star(
    relation: _Relation | None = None,
    relation_alias: str | bool = False,
    prefix: str = "",
    suffix: str = "",
    **given: Any,
) -> str:
    """``dbt_utils.star`` as a star: dbt asks the database for the columns, this needs not."""
    if prefix or suffix or not (relation or given.get("from")):
        raise _CannotRender(_ASKS)
    left_out = ", ".join(f'"{name}"' for name in given.get("except") or ())
    star = f"{relation_alias}.*" if relation_alias else "*"
    return f"{star} except ({left_out})" if left_out else star


class _Patterns:
    """The part of ``re`` that macros use."""

    match = staticmethod(re.match)
    search = staticmethod(re.search)
    sub = staticmethod(re.sub)
    findall = staticmethod(re.findall)
    IGNORECASE = re.IGNORECASE


__all__ = ["project_variables", "queries_in"]
