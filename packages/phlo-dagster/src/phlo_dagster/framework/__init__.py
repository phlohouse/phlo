"""Dagster framework helpers for phlo projects.

This module provides the main entry point for Dagster-based phlo projects.
It exports the core definitions building functionality that discovers and
loads user pipelines from the configured pipelines directory.

Exported Components:
    - build_definitions: Function to build merged Dagster definitions from
      user pipelines and framework resources
    - defs: Global Definitions instance for Dagster to load

Architecture:
    The framework module serves as the bridge between phlo's capability-based
    plugin system and Dagster's execution model. It handles:
    - Pipeline discovery from user project directories
    - Resource injection and configuration
    - WAP (write-audit-publish) sensor registration
    - Executor selection based on platform

Usage:
    In workspace.yaml::

        load_from:
          - python_module:
              module_name: phlo_dagster.framework.definitions

    Or programmatically::

        from phlo_dagster.framework import build_definitions

        defs = build_definitions(domains_path="custom_pipelines")

Placement: this module is the Dagster code location for phlo projects; it is
loaded by Dagster via workspace.yaml load_from rather than imported by other
phlo modules.
"""

__all__ = ["build_definitions", "defs"]


def __getattr__(name: str):
    """Load framework definitions only when the public facade is requested.

    Eagerly importing definitions here would start plugin discovery as a
    side effect of importing any framework submodule.
    """
    if name not in __all__:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

    from phlo_dagster.framework.definitions import build_definitions, defs

    return {"build_definitions": build_definitions, "defs": defs}[name]
