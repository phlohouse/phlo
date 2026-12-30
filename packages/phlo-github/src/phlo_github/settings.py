"""GitHub Issues settings, from the project's environment.

The token is a secret and not a setting: ``phlo secrets set GITHUB_ISSUES_TOKEN``.
"""

from __future__ import annotations

from pathlib import Path

from phlo.config.base import BaseConfig
from pydantic import Field


class GitHubSettings(BaseConfig):
    """Which repositories issues go to, and where GitHub is."""

    github_issues_repositories: str = Field(
        default="",
        description=(
            "Repositories that issues may go to, such as acme/shop-data, separated by commas. "
            "Every repository that the token reaches when it is empty"
        ),
    )
    github_issues_api_url: str = Field(
        default="https://api.github.com",
        description="Address of GitHub's API. GitHub Enterprise has its own, such as https://github.example.com/api/v3",
    )
    github_issues_timeout_seconds: int = Field(
        default=20, ge=1, description="Seconds to wait for an answer from GitHub"
    )

    def repositories(self) -> list[str]:
        """Return the repositories that the project names, in its order."""
        return [
            name for part in self.github_issues_repositories.split(",") if (name := part.strip())
        ]


def get_settings(project_root: Path) -> GitHubSettings:
    """Read the settings anew, so a change in phlo.yaml counts without a restart."""
    return GitHubSettings(_project_root=project_root)
