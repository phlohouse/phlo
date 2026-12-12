"""Imported first by the step-worker forkserver: pauses garbage collection.

The forkserver imports this module before its other preloads, so it preloads
Dagster, dlt and pandas without repeated collections. Every step worker forks
from the forkserver with the collector still paused, loads phlo's
definitions, and ``phlo_dagster.framework.definitions`` then resumes it with
the loaded objects frozen (see :mod:`phlo_dagster.startup_gc`).

``phlo_dagster.step_workers`` preloads this module only for jobs loaded from
those definitions, so no worker runs its step with the collector paused.
"""

from __future__ import annotations

from phlo_dagster import startup_gc

startup_gc.pause()
