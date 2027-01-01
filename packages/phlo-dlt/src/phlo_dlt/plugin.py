"""Plugin interface for phlo DLT integration.

This module provides the plugin classes that integrate phlo-dlt with the
phlo plugin system. It exposes DLT-based ingestion capabilities through
standardized plugin interfaces.

Plugin Classes:
    - :class:`DltAssetProvider`: Provides DLT-defined assets to phlo
    - :class:`DLTIngestionProvider`: Provides ingestion decorator interface

Plugin Registration:
    These plugins are discovered via entry points defined in pyproject.toml:
    - ``phlo.asset_providers``: DltAssetProvider
    - ``phlo.ingestion_providers``: DLTIngestionProvider

Capabilities Exposed:
    - Ingestion asset definitions from @phlo_ingestion decorators
    - Asset check specifications for Pandera validation
    - The phlo_ingestion decorator for users

See Also:
    - :mod:`phlo.plugins.base`: Base plugin interfaces
    - :mod:`phlo.plugins.discovery`: Plugin discovery system
    - :mod:`phlo_dlt.decorator`: Asset registration source

Example:
    The plugins are auto-discovered by phlo. Users interact with them
    via the public API:
    ```python
    import phlo

    # Uses DLTIngestionProvider internally
    @phlo.ingest.dlt(table_name="users", ...)
    def load_users(): ...

    # Uses DltAssetProvider internally
    assets = phlo.ingest.assets("dlt")
    ```


    dlt plugin module; its asset and ingestion providers register via phlo plugin entry points.
    Builds on phlo.capabilities.specs and the phlo.plugins.base plugin interfaces.
"""

from __future__ import annotations

import importlib
import os
import sys
from collections.abc import Callable, Iterable, Mapping
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType
from typing import Any
from urllib.parse import urlsplit

from phlo.capabilities import (
    EvidenceProfileContributionSpec,
    NamespaceResolverSpec,
    PipelineContributionMode,
    PipelineWizardContribution,
    PipelineWizardField,
)
from phlo.capabilities.specs import AssetCheckSpec, AssetSpec, PipelineAuthoringSpec
from phlo.capabilities.support import IngestionSupport
from phlo.plugins.base import (
    AssetProviderPlugin,
    IngestionPipeline,
    IngestionProviderPlugin,
    PipelineFinding,
    PluginMetadata,
    RowAssetRequest,
)


def get_pipeline_wizard_contributions() -> list[PipelineWizardContribution]:
    """Return provider-neutral pipeline wizard contributions for DLT."""

    return [
        PipelineWizardContribution(
            id="dlt.rest-api-source",
            package="phlo-dlt",
            stage="source",
            label="REST API source",
            description="Load records from a web API into a table.",
            required_capabilities=["table_store"],
            optional_capabilities=["quality_backend"],
            fields=[
                PipelineWizardField(
                    name="domain",
                    label="Domain",
                    required=True,
                    description="Pipeline domain, such as customers or billing.",
                ),
                PipelineWizardField(
                    name="table_name",
                    label="Table name",
                    required=True,
                    description="Destination table and generated asset name.",
                ),
                PipelineWizardField(
                    name="unique_key",
                    label="Unique key",
                    required=True,
                    default="id",
                    description="Column used for merge/deduplication.",
                ),
                PipelineWizardField(
                    name="api_base_url",
                    label="API base URL",
                    required=False,
                    secret=True,
                    description="Optional base URL; omit to leave a runtime placeholder.",
                ),
                PipelineWizardField(
                    name="response_path",
                    label="Response path",
                    default="",
                    description="Optional JSON list path, such as recipes or data.items.",
                ),
                PipelineWizardField(
                    name="pagination",
                    label="Pagination",
                    field_type="select",
                    default="none",
                    options=["none", "offset-limit", "page-number"],
                    description="Pagination strategy for list endpoints.",
                ),
                PipelineWizardField(
                    name="auth",
                    label="Auth",
                    field_type="select",
                    default="none",
                    options=["none", "bearer-token", "api-key-header"],
                    description="Authentication shape to leave as a runtime placeholder.",
                ),
                PipelineWizardField(
                    name="cron",
                    label="Schedule",
                    default="0 */1 * * *",
                    description="Cron schedule stored in the generated asset.",
                ),
                PipelineWizardField(
                    name="fields",
                    label="Schema fields",
                    field_type="fields",
                    description="Additional fields as name:type entries.",
                ),
            ],
            modes={PipelineContributionMode.PROPOSAL, PipelineContributionMode.APPLY},
            metadata={"generator": "phlo_dlt.scaffold.create_ingestion_pipeline"},
        ),
        PipelineWizardContribution(
            id="dlt.csv-table",
            package="phlo-dlt",
            stage="source",
            label="Upload a CSV file",
            description="A CSV file from your computer becomes a table. Up to 10 MB.",
            required_capabilities=["table_store"],
            modes={PipelineContributionMode.APPLY},
            # Observatory works out the columns from the file instead of showing a form.
            metadata={"browser_flow": "csv-table"},
        ),
        PipelineWizardContribution(
            id="dlt.reviewed-csv-upload",
            package="phlo-dlt",
            stage="source",
            label="CSV file on a branch of its own",
            description="Load a CSV file where only you see it, for someone to review and merge.",
            required_capabilities=["table_store"],
            modes={PipelineContributionMode.APPLY},
            # Observatory runs its upload and review flow instead of a field form.
            metadata={"browser_flow": "file-upload", "needs_branches": True},
        ),
    ]


def _loaded_decorator() -> ModuleType | None:
    """The module that holds the registered assets, or None when no project file loaded it.

    Loading it loads dlt, which takes seconds. A project that has not loaded it has
    registered nothing with it. While another thread loads it, this waits for the whole
    module, which ``sys.modules`` alone holds from its first line on.
    """
    name = "phlo_dlt.decorator"
    return importlib.import_module(name) if name in sys.modules else None


class DltAssetProvider(AssetProviderPlugin):
    """Provide DLT-defined ingestion assets and checks to phlo.

    Asset provider plugin that exposes all ingestion assets registered
    via the ``@phlo_ingestion`` decorator. Discovered by phlo's plugin
    system and used during asset loading.

    Example:
        This class is auto-discovered by phlo. Users don't instantiate it:
        ```python
        # In phlo internals, this happens:
        from phlo_dlt.plugin import DltAssetProvider
        provider = DltAssetProvider()
        assets = list(provider.get_assets())
        ```

    """

    @property
    def metadata(self) -> PluginMetadata:
        """Return static plugin metadata for discovery and registration."""
        return PluginMetadata(
            name="dlt",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="DLT-based ingestion engine for phlo",
        )

    def get_assets(self) -> Iterable[AssetSpec]:
        """Return all assets registered through the ``@phlo_ingestion`` decorator."""
        decorator = _loaded_decorator()
        return decorator.get_ingestion_assets() if decorator else []

    def get_checks(self) -> Iterable[AssetCheckSpec]:
        """Return no checks; asset checks attach to individual assets, not providers."""
        return []

    def clear_registries(self) -> None:
        """Clear in-memory DLT ingestion asset registrations.

        Removes all registered assets from the internal registry.
        Called during plugin reload or testing scenarios.

        """
        if decorator := _loaded_decorator():
            decorator.clear_ingestion_assets()


class DLTIngestionProvider(IngestionProviderPlugin):
    def get_evidence_profile_contributions(self) -> list[EvidenceProfileContributionSpec]:
        """Declare this provider's blessed run-evidence contribution."""
        from phlo.run_evidence.profiles import EvidenceProfileContribution
        from phlo.run_evidence.reconciliation import RequiredEvidenceRecord, RequiredEvidenceStage

        from phlo_dlt.evidence import EVIDENCE_PROVIDER

        contribution = EvidenceProfileContribution(
            contribution_id="dlt.ingest",
            provider=EVIDENCE_PROVIDER,
            profile_id="wap",
            profile_version="1",
            stages=(RequiredEvidenceStage(stage_type="ingest", provider=EVIDENCE_PROVIDER),),
            required_records=(RequiredEvidenceRecord(family="resource", minimum=1),),
        )
        return [EvidenceProfileContributionSpec(name="dlt.ingest", provider=contribution)]

    """DLT-based ingestion provider for phlo.

    Ingestion provider plugin that exposes DLT-based ingestion
    capabilities through the standardized ingestion provider interface.

    Example:
        This class is auto-discovered by phlo:
        ```python
        from phlo_dlt.plugin import DLTIngestionProvider
        provider = DLTIngestionProvider()
        decorator = provider.get_decorator()
        ```

    """

    @property
    def metadata(self) -> PluginMetadata:
        """Return static plugin metadata for the DLT ingestion provider."""
        return PluginMetadata(
            name="dlt",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="DLT-based ingestion provider with pipeline orchestration",
        )

    @property
    def ingestion_support(self) -> IngestionSupport:
        """DLT runs in-process, so phlo applies row policies while it extracts."""
        from phlo_dlt.registry import DLT_INGESTION_SUPPORT

        return DLT_INGESTION_SUPPORT

    def get_decorator(self) -> Callable:
        """Return the ``@phlo_ingestion`` decorator."""
        from phlo_dlt.decorator import phlo_ingestion

        return phlo_ingestion

    def check_pipeline(self, pipeline: IngestionPipeline) -> Iterable[PipelineFinding]:
        """Check the DLT functions a pipeline file defines."""
        from phlo_dlt.pipeline_checks import check_dlt_pipeline

        return check_dlt_pipeline(pipeline)

    def get_asset_retriever(self) -> Callable[[], list[Any]]:
        """Return the callable that lists registered ingestion assets."""
        from phlo_dlt.decorator import get_ingestion_assets

        return get_ingestion_assets

    def build_row_asset(self, request: RowAssetRequest) -> AssetSpec:
        """Build a DLT asset that loads a Python function's rows, for another package."""
        from phlo_dlt.decorator import build_ingestion_asset

        def source(partition_date: str = "") -> Any:
            return request.fn()

        source.__name__ = request.asset_key
        source.__doc__ = request.description
        return build_ingestion_asset(
            source,
            table_name=request.table_name,
            unique_key=request.unique_key,
            table_schema=with_load_columns(request.table_schema),
            asset_key=request.asset_key,
            group=request.group,
            partitioned=False,
            allow_empty=True,  # The function says so itself, by returning None.
            merge_strategy="replace" if request.replace else "merge",
            validate=False,
            **dict(request.options),
        )

    def get_pipeline_wizard_contributions(self) -> list[PipelineWizardContribution]:
        """Return pipeline wizard contributions exposed by DLT."""
        return get_pipeline_wizard_contributions()

    def get_pipeline_authoring_providers(self) -> list[PipelineAuthoringSpec]:
        """Return pipeline authoring capabilities exposed by DLT."""
        return [
            PipelineAuthoringSpec(
                name="dlt",
                provider=DltPipelineAuthoringProvider(),
                metadata={
                    "contribution_id": "dlt.rest-api-source",
                    "contribution_ids": [
                        "dlt.rest-api-source",
                        "dlt.csv-table",
                        "dlt.reviewed-csv-upload",
                    ],
                },
            )
        ]

    def get_namespace_resolvers(self) -> list[NamespaceResolverSpec]:
        """Expose DLT's default namespace through the neutral CLI capability."""
        return [NamespaceResolverSpec(name="dlt", provider=DltNamespaceResolver())]


def with_load_columns(schema: Any) -> Any:
    """Add the columns DLT and phlo-dlt write on every row to a requested pyarrow schema."""
    from phlo_dlt.dlt_helpers import with_load_columns as add_load_columns

    return add_load_columns(schema)


class DltPipelineAuthoringProvider:
    """Create DLT-backed ingestion pipeline files."""

    def create_pipeline(self, *, project_root: Path, request: Mapping[str, Any]) -> dict[str, Any]:
        """Create a DLT ingestion pipeline from an authoring request and return its files."""
        from phlo_dlt.scaffold import create_ingestion_pipeline

        values = dict(request.get("values") or {})
        pipeline_type = str(request.get("pipeline_type") or "ingestion")
        if pipeline_type != "ingestion":
            raise ValueError(f"Unsupported DLT pipeline type: {pipeline_type}")

        contribution_id = request.get("contribution_id")
        if contribution_id == "dlt.reviewed-csv-upload":
            from phlo_dlt.csv_upload import author_csv_upload

            return author_csv_upload(project_root, values)
        if contribution_id == "dlt.csv-table":
            from phlo_dlt.csv_table import author_csv_table

            return author_csv_table(project_root, values)
        if contribution_id not in {None, "", "dlt.rest-api-source"}:
            raise ValueError(f"DLT cannot author contribution {contribution_id!r}")

        domain = str(values.get("domain") or request.get("domain") or "")
        table = str(values.get("table_name") or values.get("table") or request.get("table") or "")
        unique_key = str(
            values.get("unique_key") or values.get("primary_key") or request.get("unique_key") or ""
        )
        cron = str(
            values.get("cron") or values.get("schedule") or request.get("cron") or "0 */1 * * *"
        )
        api_base_url = values.get("api_base_url", request.get("api_base_url"))
        fields = values.get("fields", request.get("fields") or [])
        source_kind = str(values.get("source_kind") or request.get("source_kind") or "rest-api")

        if not domain or not table or not unique_key:
            raise ValueError("DLT pipeline creation requires domain, table, and unique_key.")
        if api_base_url:
            _require_plain_http_url(str(api_base_url))

        project_root.mkdir(parents=True, exist_ok=True)
        unmet: list[str] = []
        with _cwd(project_root):
            files = create_ingestion_pipeline(
                domain=domain,
                table_name=table,
                unique_key=unique_key,
                cron=cron,
                api_base_url=str(api_base_url) if api_base_url else None,
                fields=list(fields or []),
                source_kind=source_kind,
                unmet_dependencies=unmet,
            )

        next_steps = _ingestion_next_steps(files, table=table)
        if unmet:
            next_steps.insert(
                0,
                f"Add {', '.join(unmet)} to the project's pyproject.toml dependencies "
                "(the project is read-only here).",
            )
        return {
            "pipeline_type": pipeline_type,
            "provider": "dlt",
            "domain": domain,
            "table": table,
            "files": files,
            "next_steps": next_steps,
            # The files a schema/pipeline validator understands; callers check
            # only these rather than guessing from paths.
            "metadata": {"validate": {"schemas": files[:1], "pipelines": files[1:2]}},
        }


class DltNamespaceResolver:
    """Resolve DLT table names against its configured default namespace."""

    def resolve_namespace(self, table_name: str) -> str:
        """Prefix the table name with DLT's configured default namespace."""
        from phlo_dlt.settings import get_settings

        return f"{get_settings().dlt_default_namespace}.{table_name}"


def _require_plain_http_url(value: str) -> None:
    """Refuse URLs that would write credentials or request state into project files."""
    parsed = urlsplit(value)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError(
            "API base URL must be an http(s) URL without credentials, query parameters or fragments."
        )


@contextmanager
def _cwd(path: Path):
    previous = Path.cwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(previous)


def _ingestion_next_steps(files: list[str], *, table: str) -> list[str]:
    if len(files) < 2:
        raise ValueError(
            "create_ingestion_pipeline returned fewer than two files; cannot build next steps"
        )
    schema_file = files[0]
    pipeline_file = files[1]
    test_file = files[2] if len(files) > 2 else None
    steps = [f"Review schema: {schema_file}", f"Review pipeline: {pipeline_file}"]
    if test_file:
        steps.append(f"Run generated tests: uv run pytest {test_file} -q")
    steps.extend(
        [
            "Restart active services if needed: phlo services restart",
            f"Run: phlo run dlt_{table}",
            "Inspect status: phlo status",
        ]
    )
    return steps
