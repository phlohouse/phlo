"""Test-module import path for API-local helpers.

Also forces every test onto the non-durable memory observatory settings store
and resets it around each test.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

TEST_DIR = str(Path(__file__).parent)
if TEST_DIR not in sys.path:
    sys.path.insert(0, TEST_DIR)


@pytest.fixture(autouse=True)
def fail_on_fork_from_multithreaded_process(monkeypatch) -> None:
    """Error any phlo-api test that forks a child process.

    Equivalent to ``-W error::DeprecationWarning:multiprocessing.popen_fork``
    plus the "no fork context anywhere in phlo-api" acceptance criterion; the
    CPython warning cannot be raised as an error (it is emitted through a C
    path that ignores the ``error`` action), so this guards ``os.fork``
    directly. Spawn/forkserver workers use ``_posixsubprocess``/posix_spawn and
    are unaffected.
    """

    def guarded_fork() -> int:
        raise RuntimeError(
            "os.fork() called during a phlo-api test; spawn a clean interpreter instead"
        )

    if hasattr(os, "fork"):
        monkeypatch.setattr(os, "fork", guarded_fork)
    yield


@pytest.fixture(autouse=True)
def read_definitions_every_time(monkeypatch) -> None:
    """A test changes what the orchestrator answers and expects the next request to see it."""
    from phlo_api.api import v1_assets
    from phlo_api.kept import Kept

    monkeypatch.setattr(v1_assets, "_nodes", Kept(fresh=0, kept=0))


@pytest.fixture(autouse=True)
def use_memory_observatory_settings_store(monkeypatch, tmp_path) -> None:
    """API unit tests explicitly use the non-durable development backends."""
    monkeypatch.setenv("PHLO_OBSERVATORY_SETTINGS_BACKEND", "memory")
    monkeypatch.setenv("PHLO_DATASET_STATE_STORE", "memory")
    # The default run-evidence path is repo-relative. Without this, durable rows
    # written by earlier tests starve manifest rows out of the read-model window.
    monkeypatch.setenv("PHLO_RUN_EVIDENCE_SQLITE_PATH", str(tmp_path / "run-evidence.sqlite"))
    from phlo.capabilities.registry import get_capability_registry

    registry = get_capability_registry()
    registry.clear("dataset_state_store")
    registry.clear("dataset_evidence")
    from phlo.plugins.observatory_settings import _reset_memory_service

    _reset_memory_service()
    from phlo.dataset_state import reset_memory_store

    reset_memory_store()
    yield
    reset_memory_store()
    # Importing the API app runs capability discovery, which registers
    # provider-owned dataset capabilities into the global registry. Clear
    # them so the leak cannot reach cross-suite registry assertions.
    from phlo.capabilities.registry import get_capability_registry

    registry = get_capability_registry()
    registry.clear("dataset_state_store")
    registry.clear("dataset_evidence")


@pytest.fixture
def data_access() -> Callable[..., object]:
    """Make a ``DataAccess`` from rules of (role, action, resource id pattern).

    Without rules, whoever asks may do everything.
    """
    from phlo.capabilities import DecisionContext, Principal
    from phlo.capabilities.authorization import DefaultAuthorizationPolicyBackend

    from phlo_api.sql_access import DataAccess

    def make(
        *rules: tuple[str, str, str], env: str = "prod", roles: tuple[str, ...] = ("analyst",)
    ) -> DataAccess:
        policies = [
            {
                "policy_id": f"rule-{number}",
                "effect": "deny" if action.startswith("!") else "allow",
                "principal": {"roles": [role] if role != "*" else []},
                "action": action.lstrip("!"),
                "resource": {"type": "*", "id_pattern": pattern},
            }
            for number, (role, action, pattern) in enumerate(rules or (("*", "*", "*"),))
        ]
        return DataAccess(
            principal=Principal(subject="alice", principal_type="user", roles=roles),
            env=env,
            backend=DefaultAuthorizationPolicyBackend(policies=policies),
            context=DecisionContext(environment=env),
            held=roles,
        )

    return make


_OBSERVATORY_LOADER_SEAMS: tuple[str, ...] = (
    "capability_registry",
    "capability_registry_uncached",
    "capabilities",
    "extensions",
    "lakehouse_manifest",
    "logs",
    "operation_detail",
    "operations",
    "project_log_events",
    "services",
    "settings",
    "table_preview",
    "tables",
    "tables_without_catalog",
    "wap_report_operations",
)


def _as_loader(value: object) -> Callable[..., object]:
    """Turn a fixture-supplied value into a drop-in observatory loader."""
    if callable(value):
        return value
    if isinstance(value, list):
        return lambda *_args, **_kwargs: list(value)
    return lambda *_args, **_kwargs: value


@pytest.fixture
def observatory_loaders(monkeypatch: pytest.MonkeyPatch) -> Callable[..., dict[str, object]]:
    """Patch observatory read-model loaders at a single seam.

    Usage::

        observatory_loaders(assets=[asset], quality=[], logs=[], operations=[])

    Keyword names mirror the ``_load_*`` functions on
    ``phlo_api.observatory_api.observatory`` minus the ``_load_`` prefix.
    Every known seam is validated up front, so a loader rename or removal
    fails here instead of in individual tests. List constants return a fresh
    ``list`` copy per call, other constants are returned as-is, and callables
    are installed verbatim (handy for loaders that record invocations).
    Loaders left unsupplied keep their real implementation.
    """
    from phlo_api.observatory_api import observatory

    missing = [
        name for name in _OBSERVATORY_LOADER_SEAMS if not hasattr(observatory, f"_load_{name}")
    ]
    if missing:
        raise AssertionError(f"observatory loaders renamed or removed: {missing}")
    patched: dict[str, object] = {}

    def factory(**loaders: object) -> dict[str, object]:
        for key, value in loaders.items():
            if key not in _OBSERVATORY_LOADER_SEAMS:
                raise AssertionError(f"unknown observatory loader seam: {key}")
            monkeypatch.setattr(observatory, f"_load_{key}", _as_loader(value))
            patched[key] = value
        return dict(patched)

    return factory
