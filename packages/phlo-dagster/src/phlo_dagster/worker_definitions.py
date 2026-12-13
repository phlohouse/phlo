"""Imported last by the step-worker forkserver: phlo's definitions, ready to fork.

Every step worker used to load the project's definitions itself (a second or
more each, so most of a small step's time). When the run was forked from the
warm worker, which checked that loading the definitions in this environment
leaves no thread running once run telemetry is released,
``phlo_dagster.step_workers`` has the forkserver import this module after its
libraries: the definitions are loaded once, run telemetry's sender thread is
stopped, and every worker forks with the definitions already loaded. Each
worker sets run telemetry up again, with its own process, on first use.

The forkserver starts in the run's own environment, so the definitions it
loads are the ones each worker would have loaded.
"""

from __future__ import annotations

import phlo_dagster.framework.definitions  # noqa: F401  # reason: loading it is the point
from phlo import telemetry

telemetry.release_for_fork()
