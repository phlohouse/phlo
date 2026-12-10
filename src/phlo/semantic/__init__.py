"""phlo's semantic layer: metrics and dimensions defined once, in ``semantic/*.yml``.

Definitions compile to whichever query engine the project selected, so the
phlo API, semantic SQL in the Query page and notebooks, the CLI and BI tools
(through ``semantic_sink`` capabilities) all compute a metric the same way.
The layer is opt-in: a project without a ``semantic/`` folder has none.
"""

from __future__ import annotations

from phlo.semantic.compiler import (
    CompiledQuery,
    OutputColumn,
    SemanticCompiler,
    SemanticQuery,
    available_dimensions,
    resolve_dimension,
)
from phlo.semantic.definitions import (
    SEMANTIC_DIRECTORY,
    Dimension,
    Entity,
    Measure,
    Metric,
    SemanticLayer,
    SemanticModel,
    load_semantic_layer,
    project_semantic_layer,
    semantic_directory,
)
from phlo.semantic.errors import SemanticDefinitionError, SemanticError, SemanticQueryError
from phlo.semantic.sql import parse_semantic_sql, rewrite_semantic_sql

__all__ = [
    "SEMANTIC_DIRECTORY",
    "CompiledQuery",
    "Dimension",
    "Entity",
    "Measure",
    "Metric",
    "OutputColumn",
    "SemanticCompiler",
    "SemanticDefinitionError",
    "SemanticError",
    "SemanticLayer",
    "SemanticModel",
    "SemanticQuery",
    "SemanticQueryError",
    "available_dimensions",
    "load_semantic_layer",
    "parse_semantic_sql",
    "project_semantic_layer",
    "resolve_dimension",
    "rewrite_semantic_sql",
    "semantic_directory",
]
