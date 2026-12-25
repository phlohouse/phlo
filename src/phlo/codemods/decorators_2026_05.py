"""May 2026 codemod for migrating legacy Phlo decorators.

Rewrites imports of ``phlo_ingestion`` (from ``phlo_dlt``, ``phlo_dlt.decorator``,
``phlo`` or the removed ``phlo.ingestion`` module), ``get_ingestion_assets`` (from
``phlo`` or ``phlo.ingestion``) and ``phlo_quality`` (from ``phlo`` or
``phlo.quality``), plus their usages, into attribute references on the top-level
``phlo`` package (``phlo.ingest.dlt``, ``phlo.ingest.assets("dlt")`` and
``phlo.quality.pandera``). ``import phlo.ingestion`` becomes ``import phlo``, and
``import phlo`` is inserted when the module lacks one.

The rewrite runs on libcst so untouched code keeps its exact formatting.
Retain this migration through at least 0.20.0, one release after the aliases
and callable ingestion module shim are removed in 0.19.0. Its C901 exception
remains until the codemod itself is removed.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Decorators202605Migration:
    """Result of migrating one Python source string."""

    code: str
    changed: bool


def migrate_decorators_2026_05_source(source: str) -> Decorators202605Migration:
    """Migrate legacy Phlo decorators to the May 2026 API style."""
    cst = _load_libcst()
    try:
        module = cst.parse_module(source)
    except cst.ParserSyntaxError as exc:
        raise SyntaxError(f"line {exc.raw_line}: {exc.message}") from exc
    migrated = module.visit(_decorators_202605_transformer(cst))
    code = migrated.code
    return Decorators202605Migration(code=code, changed=code != source)


def _load_libcst() -> Any:
    # libcst is an optional dependency (the codemods extra). Every helper
    # imports it lazily through here so importing phlo.codemods itself never
    # requires it, and a missing install surfaces as an actionable error.
    try:
        import libcst as cst
    except ImportError as exc:
        raise RuntimeError(
            "Decorator codemods require the codemods extra: install phlo[codemods]."
        ) from exc
    return cst


def _decorators_202605_transformer(cst: Any) -> Any:  # noqa: C901
    class Decorators202605Transformer(cst.CSTTransformer):
        """Rewrite legacy Phlo decorator references.

        Works in two phases: visit_Import/visit_ImportFrom first record every
        local name bound to phlo_ingestion/phlo_quality, then leave_* rewrites
        decorators using those bindings. leave_Module runs last, so it can
        decide from the accumulated state whether ``import phlo`` is needed.
        """

        def __init__(self) -> None:
            self.has_import_phlo = False
            self.needs_import_phlo = False
            self.ingestion_names: set[str] = {"phlo_ingestion"}
            self.assets_names: set[str] = set()
            self.quality_names: set[str] = {"phlo_quality"}

        def visit_Import(self, node: Any) -> bool:
            """Record an existing ``import phlo`` binding."""
            for alias in node.names:
                if _local_name(alias) == "phlo":
                    self.has_import_phlo = True
            return True

        def leave_Import(self, original_node: Any, updated_node: Any) -> Any:
            """Rewrite ``import phlo.ingestion`` to the ``import phlo`` binding it provided."""
            if not any(_is_bare_import(alias, "phlo.ingestion") for alias in updated_node.names):
                return updated_node
            self.has_import_phlo = True
            aliases: list[Any] = []
            for alias in updated_node.names:
                if _is_bare_import(alias, "phlo") or _is_bare_import(alias, "phlo.ingestion"):
                    if any(_is_bare_import(kept, "phlo") for kept in aliases):
                        continue
                    alias = alias.with_changes(name=cst.Name("phlo"))
                aliases.append(alias)
            aliases[-1] = aliases[-1].with_changes(comma=cst.MaybeSentinel.DEFAULT)
            return updated_node.with_changes(names=aliases)

        def visit_ImportFrom(self, node: Any) -> bool:
            """Record import bindings for phlo, phlo_ingestion, and phlo_quality."""
            module_name = _module_name(node.module)
            if module_name == "phlo":
                for alias in _aliases(node.names):
                    if _local_name(alias) == "phlo":
                        self.has_import_phlo = True

            for alias in _aliases(node.names):
                removed = _REMOVED_IMPORTS.get(module_name or "", {}).get(_name_value(alias.name))
                if removed is not None:
                    getattr(self, removed).add(_local_name(alias))
                    self.needs_import_phlo = True

            return True

        def leave_ImportFrom(self, original_node: Any, updated_node: Any) -> Any:
            """Strip migrated ingestion and quality names from their original imports."""
            module_name = _module_name(original_node.module)
            names = updated_node.names
            if not isinstance(names, tuple):
                return updated_node

            removed = _REMOVED_IMPORTS.get(module_name or "")
            if removed is None:
                return updated_node
            filtered = [alias for alias in names if _name_value(alias.name) not in removed]
            if len(filtered) == len(names):
                return updated_node
            return _replace_import_aliases(updated_node, filtered)

        def leave_Call(self, original_node: Any, updated_node: Any) -> Any:
            """Rewrite ``get_ingestion_assets()`` calls to ``phlo.ingest.assets("dlt")``."""
            func = updated_node.func
            is_assets = (isinstance(func, cst.Name) and func.value in self.assets_names) or (
                _module_name(func) in _REMOVED_ASSETS_PATHS
            )
            if not is_assets or updated_node.args:
                return updated_node
            self.needs_import_phlo = True
            return cst.parse_expression('phlo.ingest.assets("dlt")')

        def leave_Decorator(self, original_node: Any, updated_node: Any) -> Any:
            """Rewrite decorator expressions that target migrated entry points."""
            return updated_node.with_changes(
                decorator=self._migrate_decorator_expression(updated_node.decorator)
            )

        def leave_Module(self, original_node: Any, updated_node: Any) -> Any:
            """Insert ``import phlo`` when the walk rewrote a decorator and no binding exists."""
            # Runs after the whole module is walked, so needs_import_phlo
            # already covers every rewritten decorator and has_import_phlo is
            # final. A visit-time check could not know either yet.
            if not self.needs_import_phlo or self.has_import_phlo:
                return updated_node

            import_phlo = cst.SimpleStatementLine(
                body=[cst.Import(names=[cst.ImportAlias(name=cst.Name("phlo"))])]
            )
            body = list(updated_node.body)
            insert_at = _import_insert_index(body)
            body.insert(insert_at, import_phlo)
            return updated_node.with_changes(body=body)

        def _migrate_decorator_expression(self, expression: Any) -> Any:
            if isinstance(expression, cst.Call):
                return expression.with_changes(func=self._migrate_decorator_target(expression.func))
            return self._migrate_decorator_target(expression)

        def _migrate_decorator_target(self, expression: Any) -> Any:
            # Match on the local bindings recorded during the visit pass, so
            # aliased imports migrate too. Flagging needs_import_phlo from a
            # leave hook is safe because leave_Module runs last.
            if isinstance(expression, cst.Name):
                if expression.value in self.ingestion_names:
                    self.needs_import_phlo = True
                    return cst.parse_expression("phlo.ingest.dlt")
                if expression.value in self.quality_names:
                    self.needs_import_phlo = True
                    return cst.parse_expression("phlo.quality.pandera")

            replacement = _REMOVED_DECORATOR_PATHS.get(_module_name(expression) or "")
            if replacement is not None:
                self.needs_import_phlo = True
                return cst.parse_expression(replacement)

            return expression

    return Decorators202605Transformer()


# Module -> imported name -> transformer binding set that records its local name.
_REMOVED_IMPORTS = {
    "phlo_dlt": {"phlo_ingestion": "ingestion_names"},
    "phlo_dlt.decorator": {"phlo_ingestion": "ingestion_names"},
    "phlo.ingestion": {
        "phlo_ingestion": "ingestion_names",
        "get_ingestion_assets": "assets_names",
    },
    "phlo": {
        "phlo_ingestion": "ingestion_names",
        "get_ingestion_assets": "assets_names",
        "phlo_quality": "quality_names",
    },
    "phlo.quality": {"phlo_quality": "quality_names"},
}
_REMOVED_DECORATOR_PATHS = {
    "phlo.ingestion": "phlo.ingest.dlt",
    "phlo.ingestion.phlo_ingestion": "phlo.ingest.dlt",
    "phlo.phlo_ingestion": "phlo.ingest.dlt",
    "phlo.phlo_quality": "phlo.quality.pandera",
    "phlo.quality.phlo_quality": "phlo.quality.pandera",
}
_REMOVED_ASSETS_PATHS = {"phlo.get_ingestion_assets", "phlo.ingestion.get_ingestion_assets"}


def _aliases(names: Any) -> tuple[Any, ...]:
    cst = _load_libcst()
    # A star import binds no explicit local names, so there is nothing to
    # record for the alias-matching phase.
    if isinstance(names, cst.ImportStar):
        return ()
    return names


def _local_name(alias: Any) -> str:
    if alias.asname is None:
        return _name_value(alias.name)
    return alias.asname.name.value


def _module_name(node: Any | None) -> str | None:
    cst = _load_libcst()
    if node is None:
        return None
    if isinstance(node, cst.Name):
        return node.value
    if isinstance(node, cst.Attribute):
        base = _module_name(node.value)
        if base is None:
            return node.attr.value
        return f"{base}.{node.attr.value}"
    return None


def _name_value(node: Any) -> str:
    cst = _load_libcst()
    if isinstance(node, cst.Name):
        return node.value
    if isinstance(node, cst.Attribute):
        return _module_name(node) or ""
    return ""


def _is_bare_import(alias: Any, name: str) -> bool:
    return alias.asname is None and _name_value(alias.name) == name


def _replace_import_aliases(
    import_from: Any,
    aliases: list[Any],
) -> Any:
    cst = _load_libcst()
    # Dropping the final alias removes the whole statement: an import with no
    # names would be invalid syntax.
    if not aliases:
        return cst.RemoveFromParent()
    # The kept alias that is now last must not keep the comma of a dropped successor.
    aliases[-1] = aliases[-1].with_changes(comma=cst.MaybeSentinel.DEFAULT)
    return import_from.with_changes(names=tuple(aliases))


def _import_insert_index(body: list[Any]) -> int:
    # Python fixes the position of the module docstring and __future__ imports;
    # the new import must land after both.
    index = 0
    if body and _is_module_docstring(body[0]):
        index = 1

    while index < len(body) and _is_future_import(body[index]):
        index += 1

    return index


def _is_module_docstring(node: Any) -> bool:
    cst = _load_libcst()
    if not isinstance(node, cst.SimpleStatementLine) or len(node.body) != 1:
        return False
    statement = node.body[0]
    return isinstance(statement, cst.Expr) and isinstance(statement.value, cst.SimpleString)


def _is_future_import(node: Any) -> bool:
    cst = _load_libcst()
    if not isinstance(node, cst.SimpleStatementLine) or len(node.body) != 1:
        return False
    statement = node.body[0]
    if not isinstance(statement, cst.ImportFrom):
        return False
    return _module_name(statement.module) == "__future__"
