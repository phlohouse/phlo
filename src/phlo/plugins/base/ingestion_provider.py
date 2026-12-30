"""Ingestion provider plugin classes.

IngestionProviderPlugin is the abstract contract for packages that
supply ingestion primitives. Implementations must expose plugin
metadata, an ingestion decorator factory (get_decorator), and an
asset-retriever callable; imports of concrete backends are deferred to
method call time so the base class stays import-light.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

from phlo.capabilities.support import IngestionSupport
from phlo.plugins.base.plugin import Plugin, PluginMetadata

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping
    from pathlib import Path

    from phlo.capabilities.specs import AssetSpec


@dataclass(frozen=True)
class RowAssetRequest:
    """An unpartitioned asset that loads the rows a Python function returns.

    Packages that produce rows themselves (``phlo-files`` parses files) hand
    this to an ingestion engine instead of importing one, so the rows get the
    engine's policies, WAP and evidence. ``table_schema`` is a pyarrow schema
    and every row is a mapping of its columns (``fn`` returns None when
    there is nothing to load); the table is upserted on
    ``unique_key``. With ``replace``, the rows are the whole table: each load
    takes the place of every row before it, and no rows (an empty iterable,
    not None) leaves an empty table. ``options`` takes the scheduling and policy arguments the
    ``phlo.ingest`` decorators share: ``cron``, ``pii``, ``retention``,
    ``approve``, ``owner``, ``consumers``, ``sla``, ``freshness_hours``,
    ``layer``, ``namespace``, ``capabilities``, ``max_runtime_seconds``,
    ``max_retries`` and ``retry_delay_seconds``.
    """

    fn: Callable[[], Iterable[Mapping[str, Any]] | None]
    table_name: str
    unique_key: str
    table_schema: Any
    asset_key: str
    group: str
    description: str | None = None
    replace: bool = False
    options: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class PipelineFinding:
    """One problem or suggestion from checking an ingestion pipeline file.

    ``error`` makes the pipeline invalid; ``warning`` is worth a look but does
    not block it.
    """

    severity: Literal["error", "warning"]
    message: str
    asset_key: str | None = None

    def text(self) -> str:
        """Render the finding as one line."""
        return f"{self.asset_key}: {self.message}" if self.asset_key else self.message


@dataclass(frozen=True)
class IngestionPipeline:
    """The assets one pipeline file defined with one ingestion provider.

    Shared validation imports the file once and hands each provider only the
    assets it registered, so a provider can check its own pipelines without
    importing the file again.
    """

    path: Path
    provider: str
    module: Any
    assets: tuple[AssetSpec, ...]


ROW_ASSET_OPTIONS = frozenset(
    {
        "cron",
        "pii",
        "retention",
        "approve",
        "owner",
        "consumers",
        "sla",
        "freshness_hours",
        "layer",
        "namespace",
        "capabilities",
        "max_runtime_seconds",
        "max_retries",
        "retry_delay_seconds",
    }
)


class IngestionProviderPlugin(Plugin, ABC):
    """Base class for ingestion provider plugins.

    Ingestion provider plugins supply the core ingestion primitives:
    - The @phlo_ingestion decorator
    - Asset registration and retrieval
    - Source connectors and pipeline configurations

    Example:
        ```python
        from phlo.plugins.base import IngestionProviderPlugin, PluginMetadata

        class DLTIngestionProvider(IngestionProviderPlugin):
            @property
            def metadata(self) -> PluginMetadata:
                return PluginMetadata(
                    name="dlt",
                    version="0.1.0",
                    description="DLT-based ingestion provider",
                )

            def get_decorator(self) -> Callable:
                from phlo_dlt import phlo_ingestion
                return phlo_ingestion

            def get_asset_retriever(self) -> Callable:
                from phlo_dlt import get_ingestion_assets
                return get_ingestion_assets
        ```

    """

    @property
    @abstractmethod
    def metadata(self) -> PluginMetadata:
        """Return plugin metadata."""

    @abstractmethod
    def get_decorator(self) -> Callable:
        """Return the ingestion decorator function.

        Example:
            ```python
            def get_decorator(self) -> Callable:
                from phlo_dlt import phlo_ingestion
                return phlo_ingestion
            ```

        """

    @property
    def ingestion_support(self) -> IngestionSupport:
        """Declare whether phlo can apply row policies (``pii``, ``on_schema_change``).

        The default is ``none``: an engine opts in by declaring ``in_flight`` or
        ``staged``. Shared code decides from this declaration, never from the
        engine's name.
        """
        return IngestionSupport()

    def build_row_asset(self, request: RowAssetRequest) -> AssetSpec:
        """Build, without registering, an asset that loads rows from Python.

        Optional. An engine that can load the rows a Python function returns
        overrides it; :func:`loads_python_rows` tells shared code whether it did.
        """
        raise NotImplementedError(f"{self.metadata.name} cannot load rows from Python")

    def check_pipeline(self, pipeline: IngestionPipeline) -> Iterable[PipelineFinding]:
        """Check the assets a pipeline file defined with this provider.

        Optional. Shared validation has already imported the file, found these
        assets and checked what every provider has in common (cron
        expressions); a provider adds checks only it can make, such as whether
        its source configuration is complete. Return no findings when there is
        nothing to report.
        """
        return ()

    @abstractmethod
    def get_asset_retriever(self) -> Callable[[], list[Any]]:
        """Return a function to retrieve registered ingestion assets.

        Example:
            ```python
            def get_asset_retriever(self) -> Callable[[], list[Any]]:
                from phlo_dlt import get_ingestion_assets
                return get_ingestion_assets
            ```

        """


def loads_python_rows(plugin: IngestionProviderPlugin) -> bool:
    """Return whether an ingestion provider declares it can build row assets."""
    return type(plugin).build_row_asset is not IngestionProviderPlugin.build_row_asset
