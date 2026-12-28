"""The plugins that offer stencils to Observatory: reading workbooks, and making a source."""

from __future__ import annotations

from phlo.capabilities import WorkbookReaderSpec, WorkflowWizardContribution
from phlo.capabilities.specs import WorkflowAuthoringSpec
from phlo.plugins import PluginMetadata, ResourceProviderPlugin

from phlo_stencil import authoring
from phlo_stencil.reader import StencilWorkbookReader


class StencilProvider(ResourceProviderPlugin):
    """Registers the ``workbook_reader`` that keeps its layouts in ``stencils/``."""

    @property
    def metadata(self) -> PluginMetadata:
        """Return static plugin metadata."""
        return PluginMetadata(
            name="stencil",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="Excel workbooks, loaded into typed tables",
        )

    def get_resources(self) -> list:
        """Return no resources: loading workbooks needs nothing that runs."""
        return []

    def get_workbook_readers(self) -> list[WorkbookReaderSpec]:
        """Return the reader that Observatory shows workbooks with."""
        return [WorkbookReaderSpec(name="stencil", provider=StencilWorkbookReader())]

    def get_workflow_wizard_contributions(self) -> list[WorkflowWizardContribution]:
        """Return the Excel choice of the Sources page."""
        return authoring.get_workflow_wizard_contributions()

    def get_workflow_authoring_providers(self) -> list[WorkflowAuthoringSpec]:
        """Return the provider that writes the source."""
        return authoring.get_workflow_authoring_providers()
