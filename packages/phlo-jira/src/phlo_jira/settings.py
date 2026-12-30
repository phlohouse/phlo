"""Jira settings, from the project's environment.

The token is a secret and not a setting: ``phlo secrets set JIRA_API_TOKEN``.
"""

from __future__ import annotations

from pathlib import Path

from phlo.config.base import BaseConfig
from pydantic import Field


class JiraSettings(BaseConfig):
    """Which Jira issues go to, whose account makes them, and in which projects."""

    jira_url: str = Field(
        default="", description="Address of your Jira, such as https://acme.atlassian.net"
    )
    jira_email: str = Field(
        default="",
        description=(
            "Email address of the account that the token belongs to. "
            "Leave it out for Jira Data Center, whose tokens need none"
        ),
    )
    jira_projects: str = Field(
        default="",
        description=(
            "Keys of the projects that issues may go to, such as DATA, separated by commas. "
            "Every project that the account sees when it is empty"
        ),
    )
    jira_issue_type: str = Field(default="Task", description="Type of the issues that phlo makes")
    jira_timeout_seconds: int = Field(
        default=20, ge=1, description="Seconds to wait for an answer from Jira"
    )

    def projects(self) -> list[str]:
        """Return the project keys that the project names, in its order."""
        return [key for part in self.jira_projects.split(",") if (key := part.strip())]


def get_settings(project_root: Path) -> JiraSettings:
    """Read the settings anew, so a change in phlo.yaml counts without a restart."""
    return JiraSettings(_project_root=project_root)
