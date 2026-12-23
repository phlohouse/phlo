"""What every command-line test needs."""

from __future__ import annotations

import pytest

from phlo.hostjobs.helper import JOB_ENV


@pytest.fixture(autouse=True)
def no_helper_on_this_computer(monkeypatch: pytest.MonkeyPatch) -> None:
    """Starting services starts the helper on the host, which would outlive the test."""
    monkeypatch.setenv(JOB_ENV, "a-test")
