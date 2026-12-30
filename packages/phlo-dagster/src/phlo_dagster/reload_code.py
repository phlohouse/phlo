"""Have Dagster load the project's files again: ``python -m phlo_dagster.reload_code``.

It asks the code servers that the workspace names, so it runs where the webserver
does. The webserver and the daemon notice the new code by themselves.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import click
from phlo.config.source_files import project_files
from phlo.orchestrators.pipelines import domains_folder
from phlo.yaml_reader import load_yaml

if TYPE_CHECKING:
    from collections.abc import Iterator

_SECONDS = 180


def _code_servers(workspace: Path) -> Iterator[tuple[str, int]]:
    for entry in (load_yaml(workspace.read_text("utf-8")) or {}).get("load_from") or []:
        server = entry.get("grpc_server")
        if server:
            yield str(server["host"]), int(server["port"])


def _workspace() -> Path:
    return Path(os.environ.get("DAGSTER_WORKSPACE", "/opt/dagster/workspace.yaml"))


def load_changed_code(root: Path) -> bool:
    """Have the code servers load the project again if its files changed since the last time.

    A run that Dagster starts uses the code that the servers imported, so without
    this it would silently build with the files as they were. Outside the stack
    there is no workspace that names the servers, and nothing happens.
    """
    if not _workspace().is_file():
        return False
    marker = root / ".phlo" / "dagster" / "storage" / "loaded-files.json"
    now = {path: list(stamp) for path, stamp in project_files(root, domains_folder(root)).items()}
    try:
        if json.loads(marker.read_text("utf-8")) == now:
            return False
    except (OSError, ValueError):
        pass
    click.echo("Loading the project's files", err=True)
    try:
        main()
    except Exception as exc:  # reason: Dagster raises many types for a project that does not load
        raise click.ClickException(f"Dagster could not load the project's files: {exc}") from exc
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(json.dumps(now), encoding="utf-8")
    return True


def main() -> int:
    """Return 0 once every code server has the files as they are now."""
    # Imported here: the command line loads this module, and Dagster is slow to import.
    from dagster._grpc.client import DagsterGrpcClient

    for host, port in _code_servers(_workspace()):
        client = DagsterGrpcClient(host=host, port=port)
        client.reload_code(timeout=_SECONDS)
        # The proxy answers before the new worker is up; this waits for it, and
        # raises what is wrong with the project's files.
        client.list_repositories()
    return 0


if __name__ == "__main__":
    sys.exit(main())
