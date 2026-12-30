"""Publish the semantic layer to BI tools through ``semantic_sink`` capabilities.

A package that brings a BI tool registers a :class:`SemanticSink`. Core names
no tool: ``phlo semantic publish`` hands the layer to every installed sink,
and each one writes datasets (or the tool's equivalent) built by
:func:`phlo.semantic.compiler.build_dataset`, so a metric computes the same in
the tool as it does through the phlo API.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

from phlo.semantic.errors import SemanticError

if TYPE_CHECKING:
    from phlo.semantic.definitions import SemanticLayer


class SemanticSinkUnavailable(SemanticError):
    """The BI tool cannot be reached or refused the publication."""


@dataclass
class SemanticPublishReport:
    """What one sink did with the layer."""

    sink: str
    target: str | None = None
    created: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    skipped_metrics: list[dict[str, str]] = field(default_factory=list)
    dry_run: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "sink": self.sink,
            "target": self.target,
            "created": self.created,
            "updated": self.updated,
            "removed": self.removed,
            "skipped_metrics": self.skipped_metrics,
            "dry_run": self.dry_run,
        }


@runtime_checkable
class SemanticSink(Protocol):
    """A BI tool that takes semantic models as its own datasets.

    ``publish`` makes the tool match ``layer``: it creates or updates one
    dataset per semantic model and removes datasets it published earlier for
    models that no longer exist. With ``dry_run`` it only reports what it would
    do. It raises :class:`SemanticSinkUnavailable` when the tool cannot be used.
    """

    display_name: str

    def publish(self, layer: SemanticLayer, *, dry_run: bool = False) -> SemanticPublishReport:
        """Publish ``layer`` and report what changed."""
        ...


def semantic_sinks() -> dict[str, SemanticSink]:
    """Every installed semantic sink, by capability name."""
    from phlo.application.discovery import discover_capabilities
    from phlo.capabilities.registry import get_capability_registry

    discover_capabilities()
    sinks: dict[str, SemanticSink] = {}
    for spec in get_capability_registry().list("semantic_sink"):
        if isinstance(spec.provider, SemanticSink):
            sinks[spec.name] = spec.provider
    return sinks
