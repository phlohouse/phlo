"""What every command-line test needs."""

from __future__ import annotations

from copy import deepcopy
from subprocess import CompletedProcess
from types import SimpleNamespace

import pytest

from phlo import installed_packages
from phlo.cli.commands.services import running
from phlo.cli.templates import builtin
from phlo.hostjobs.helper import JOB_ENV
from phlo.orchestrators import selection
from phlo.plugins.discovery.service_manifest import ServiceManifestResolver


@pytest.fixture(autouse=True)
def no_helper_on_this_computer(monkeypatch: pytest.MonkeyPatch) -> None:
    """Starting services starts the helper on the host, which would outlive the test."""
    monkeypatch.setenv(JOB_ENV, "a-test")


@pytest.fixture(autouse=True)
def compose_calls(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """Adding and removing services asks the container engine; here none of them answers."""
    calls: list[list[str]] = []

    def no_engine(cmd: list[str], **_kwargs: object) -> CompletedProcess[str]:
        calls.append(list(cmd))
        return CompletedProcess(cmd, 1, "", "")

    monkeypatch.setattr(running, "run_compose", no_engine)
    return calls


@pytest.fixture(scope="session")
def installed_readings() -> dict[str, object]:
    return {}


@pytest.fixture
def installed_once(monkeypatch: pytest.MonkeyPatch, installed_readings: dict[str, object]) -> None:
    """Read the installed service plugins and distributions once per worker.

    A command reads both again after root conftest forgets them, which is where a file
    with many commands spends its time. What is installed does not change during a run,
    so opt in only where no test changes it, or where one that does replaces these readings.
    """
    resolve = ServiceManifestResolver.resolve_plugin_manifests
    scan = installed_packages.installed_packages
    every = builtin.distributions

    def manifests(resolver: ServiceManifestResolver):
        # The project's orchestrator decides which of its services run by default.
        found = f"manifests for {selection.active_orchestrator_name()}"
        if found not in installed_readings:
            installed_readings[found] = resolve(resolver)
        return deepcopy(installed_readings[found])

    def packages() -> dict[str, str]:
        if "packages" not in installed_readings:
            installed_readings["packages"] = scan()
        return dict(installed_readings["packages"])

    def distributions() -> list[SimpleNamespace]:
        # `phlo init` reads every distribution's metadata to choose a package name.
        if "names" not in installed_readings:
            installed_readings["names"] = [SimpleNamespace(name=found.name) for found in every()]
        return installed_readings["names"]

    monkeypatch.setattr(builtin, "distributions", distributions)
    monkeypatch.setattr(ServiceManifestResolver, "resolve_plugin_manifests", manifests)
    monkeypatch.setattr(installed_packages, "installed_packages", packages)
