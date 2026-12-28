"""Where a report learns when its tables were last loaded."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from phlo.capabilities.load_history import AssetLoad
from phlo.exceptions import PhloConfigError
from phlo.reports import builds

EARLY, LATE = datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 1, 2, tzinfo=UTC)


class _Lists:
    def list_loads(self):
        return [AssetLoad("orders", "a", LATE), AssetLoad("orders", "b", EARLY)]


class _Answers:
    def newest_loads(self, assets):
        return dict.fromkeys(assets, EARLY)


@pytest.fixture
def orchestrator(monkeypatch):
    def use(adapter):
        monkeypatch.setattr(builds, "_history", (0.0, {}))
        monkeypatch.setattr("phlo.orchestrators.selection.get_active_orchestrator", lambda: adapter)
        monkeypatch.setattr(
            "phlo.operations.run_history.load_history_of", lambda: ("fake", adapter)
        )

    return use


def test_the_newest_of_an_assets_loads_counts(orchestrator):
    orchestrator(_Lists())
    assert builds._newest_loads(["orders"]) == {"orders": LATE}


def test_an_orchestrator_that_answers_about_single_assets_is_asked_so(orchestrator):
    orchestrator(_Answers())
    assert builds._newest_loads(["orders"]) == {"orders": EARLY}


def test_a_project_that_never_ran_has_no_loads(orchestrator):
    class _Nothing(_Lists):
        def list_loads(self):
            raise PhloConfigError(message="nothing ran")

    orchestrator(_Nothing())
    assert builds._newest_loads(["orders"]) == {}
