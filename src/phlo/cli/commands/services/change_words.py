"""Say what a change would do, for someone who reads it in a terminal."""

from __future__ import annotations

from phlo.cli import show
from phlo.cli.commands.services.change_plan import Part, ServiceChange
from phlo.config.project_file import changed_names


def describe(change: ServiceChange) -> None:
    """Print what would change."""

    def names(parts: list[Part]) -> str:
        return ", ".join(part.name for part in parts)

    lines = [
        ("Installs", ", ".join(change.packages)),
        ("Changes the version of", ", ".join(change.moves_packages)),
        ("Takes out", ", ".join(change.removes_packages)),
        ("Prepares with", names(change.prepares)),
        ("Starts", names(change.starts)),
        ("Stops", names(change.stops)),
        ("Restarts", names(change.restarts)),
        ("Makes passwords", ", ".join(change.passwords)),
        ("Changes", changed_names(change.settings) if change.settings else ""),
    ]
    show.heading("What would change" if any(text for _, text in lines) else "Nothing would change")
    show.facts([(label, text) for label, text in lines if text])
    if not change.complete:
        show.note("The rest is known once the package is installed.")
    for need in change.needs:
        show.warning(f"{need.service} waits for {need.setting}: {need.description}")
    for taken in change.taken_ports:
        show.warning(f"{taken.service} needs port {taken.port}, which another program uses.")
    if change.no_containers:
        show.warning(f"It needs Docker or Podman on this computer. {change.no_containers}")
    show.note("\nNothing was changed: this only looked.")
