"""The pages of Observatory that are there only when something installed can fill them.

Observatory has one page for each capability, whichever package provides it. This is the one
place that says which of these pages a project has, who fills each, and what that package can
do. The menu, addresses, links, shortcuts and Ask phlo all go by it. A page that only one
package could ever fill comes from that package instead, as an extension.
"""

from __future__ import annotations

from phlo.config.project import load_wap_config

from phlo_api.table_branches import project_branches
from phlo_api.v1_contract import CapabilityPage


def capability_pages(*, promotes: bool = False) -> list[CapabilityPage]:
    """The pages this project has. ``promotes`` says that one environment feeds another."""
    pages = []
    branches = project_branches()
    if branches is not None:
        actions: list[str] = sorted(branches.actions)
        pages.append(CapabilityPage(page="branches", provider=branches.title, actions=actions))
        if promotes:
            pages.append(CapabilityPage(page="staging", provider=branches.title, actions=actions))
    if load_wap_config().enabled:
        pages.append(CapabilityPage(page="checked_first"))
    return pages


def has_capability_page(page: str) -> bool:
    return any(one.page == page for one in capability_pages())
