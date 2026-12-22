"""The service that runs a project's assets on DBOS inside its stack.

Only a project whose data is behind the stack's services needs it. The YAML
file shipped with this package defines it, registered through the
``phlo.plugins.services`` entry point.
"""

from __future__ import annotations

from phlo.plugins import service_plugin_class

DbosWorkerServicePlugin = service_plugin_class(
    "DbosWorkerServicePlugin",
    name="dbos-worker",
    version="0.1.0",
    plugin_api=">=1.0,<2",
    description="phlo worker: runs the project's assets and schedules on DBOS",
    author="Phlo Team",
    tags=["orchestration"],
)
