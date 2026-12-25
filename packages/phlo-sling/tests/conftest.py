"""Keep phlo-sling unit tests from downloading the Sling binary.

The ``sling`` package locates or downloads its Go binary from GitHub when it is
first imported, unless ``SLING_BINARY`` names one. Unit tests replace ``Sling``
with fakes and never run the binary, so they point ``SLING_BINARY`` at a path
that does not exist; running it fails loudly instead of reaching the network.
Live tests run the real binary in their own processes and keep the real setting.
"""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _no_sling_binary_download(
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    if request.node.get_closest_marker("live") is not None:
        return
    missing = tmp_path_factory.getbasetemp() / "sling-binary-not-available-in-unit-tests"
    monkeypatch.setenv("SLING_BINARY", str(missing))
    # The fakes have a run() that answers with a row count, where Phlo runs Sling's command.
    monkeypatch.setattr("phlo_sling.runtime.run_sling", lambda sling: sling.run())
