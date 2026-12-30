"""The plugin that offers GitHub Issues as an issue tracker."""

from __future__ import annotations

from phlo.capabilities import IssueTrackerSpec
from phlo.plugins import PluginMetadata, ResourceProviderPlugin

from phlo_github.tracker import GitHubIssues


class GitHubProvider(ResourceProviderPlugin):
    """Registers the ``issue_tracker`` that makes issues in a GitHub repository."""

    @property
    def metadata(self) -> PluginMetadata:
        """Return static plugin metadata."""
        return PluginMetadata(
            name="github",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="GitHub Issues for phlo: make an issue from a problem or a request",
        )

    def get_resources(self) -> list:
        """Return no resources: making an issue needs nothing that runs."""
        return []

    def get_issue_trackers(self) -> list[IssueTrackerSpec]:
        """Return the tracker that Observatory, the API and MCP make issues with."""
        return [IssueTrackerSpec(name="github", provider=GitHubIssues())]
