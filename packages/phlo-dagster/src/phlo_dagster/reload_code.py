"""Have Dagster load the project's files again: ``python -m phlo_dagster.reload_code``.

It asks the code servers that the workspace names, so it runs where the webserver
does. The webserver and the daemon notice the new code by themselves.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Iterator
from pathlib import Path

from dagster._grpc.client import DagsterGrpcClient
from phlo.yaml_reader import load_yaml

_SECONDS = 180


def _code_servers(workspace: Path) -> Iterator[tuple[str, int]]:
    for entry in (load_yaml(workspace.read_text("utf-8")) or {}).get("load_from") or []:
        server = entry.get("grpc_server")
        if server:
            yield str(server["host"]), int(server["port"])


def main() -> int:
    """Return 0 once every code server has the files as they are now."""
    workspace = Path(os.environ.get("DAGSTER_WORKSPACE", "/opt/dagster/workspace.yaml"))
    for host, port in _code_servers(workspace):
        client = DagsterGrpcClient(host=host, port=port)
        client.reload_code(timeout=_SECONDS)
        # The proxy answers before the new worker is up; this waits for it, and
        # raises what is wrong with the project's files.
        client.list_repositories()
    return 0


if __name__ == "__main__":
    sys.exit(main())
