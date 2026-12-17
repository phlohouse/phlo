"""Orchestrator adapter selection.

Re-exports get_active_orchestrator as the single entry point for
resolving which orchestrator backend the project uses.
"""

from phlo.orchestrators.selection import active_orchestrator_name, get_active_orchestrator

__all__ = ["active_orchestrator_name", "get_active_orchestrator"]
