"""The pages of Observatory that are there only when something installed can fill them.

Observatory has one page for each capability, whichever package provides it. This is the one
place that says which of these pages a project has, who fills each, and what that package can
do. The menu, addresses, links, shortcuts and Ask phlo all go by it. A page that only one
package could ever fill comes from that package instead, as an extension.
"""

from __future__ import annotations

from collections.abc import Iterator

from phlo.application.discovery import discover_capabilities
from phlo.capabilities import get_capability_registry
from phlo.capabilities.model_promotion import active_model_promotion
from phlo.capabilities.read_only_query import ReadOnlyQueryUnavailable
from phlo.capabilities.resolver import list_capabilities, resolve_read_only_query
from phlo.changes import records
from phlo.changes.model_files import model_editors
from phlo.config.project import load_wap_config
from phlo.config.transformation import active_transformation_provider

from phlo_api.api.operation_controls import project_root
from phlo_api.settings import get_deployment_settings
from phlo_api.table_branches import project_branches
from phlo_api.v1_contract import CapabilityPage


def capability_pages(*, promotes: bool = False) -> list[CapabilityPage]:
    """The pages this project has. ``promotes`` says that one environment feeds another."""
    return [
        *_of_branches(promotes),
        *_of_queries(),
        *_of_notebooks(),
        *_of_reports(),
        *_of_models(),
    ]


def has_capability_page(page: str) -> bool:
    return any(one.page == page for one in capability_pages())


def _of_branches(promotes: bool) -> Iterator[CapabilityPage]:
    branches = project_branches()
    if branches is not None:
        actions: list[str] = sorted(branches.actions)
        yield CapabilityPage(page="branches", provider=branches.title, actions=actions)
        if promotes:
            yield CapabilityPage(page="staging", provider=branches.title, actions=actions)
    if load_wap_config().enabled:
        yield CapabilityPage(page="checked_first")


def _of_queries() -> Iterator[CapabilityPage]:
    if not get_capability_registry().list("read_only_query"):
        discover_capabilities()
    try:
        yield CapabilityPage(page="query", provider=resolve_read_only_query()[1].display_name)
    except ReadOnlyQueryUnavailable:
        return


def _of_notebooks() -> Iterator[CapabilityPage]:
    """SQL cells run in a kernel too, so an engine alone would run nothing there."""
    try:
        kernels = get_deployment_settings().notebook_kernels
    except ValueError:
        # The page is there to say that its settings are wrong.
        kernels = True
    if kernels:
        yield CapabilityPage(page="notebooks")


def _of_reports() -> Iterator[CapabilityPage]:
    # With two of them the page is there, and says that a project takes one.
    if list_capabilities("report_renderer"):
        yield CapabilityPage(page="reports")


def _of_models() -> Iterator[CapabilityPage]:
    root = project_root()
    editors = model_editors(root)
    selected = active_transformation_provider(root)
    named = [editor for editor in editors if editor.name == selected] or editors
    provider = " and ".join(sorted(editor.title for editor in named)) or None
    if editors:
        creates = ["create"] if active_model_promotion(root) is not None else []
        yield CapabilityPage(page="models", provider=provider, actions=creates)
    # Words and metrics change the same way as models, in a project without models too.
    if editors or records.there_are_any(root):
        yield CapabilityPage(page="changes", provider=provider)
