"""A command on the host finds check results that only PostgreSQL has."""

from __future__ import annotations

import psycopg2
import pytest
from phlo.config.settings import _get_config
from phlo.data_product_projection import EVIDENCE_KIND_QUALITY

from phlo_postgres import data_product_evidence
from phlo_postgres.plugin import PostgresResourceProvider


class _Settings:
    def get_postgres_connection_string(self) -> str:
        return "postgresql://phlo@localhost/phlo"


class _Store:
    def latest_run_of_table(self, project_id: str, names: tuple[str, ...]) -> tuple[str, int]:
        assert (project_id, names) == ("shop", ("dlt_events",))
        return "run-1", 1

    def list_quality_results(self, project_id: str, run_id: str, *, attempt: int) -> list[dict]:
        del project_id, run_id, attempt
        return [
            {
                "asset": "dlt_events",
                "passed": True,
                "severity": None,
                "blocking": False,
                "metadata": {},
            }
        ]


@pytest.fixture(autouse=True)
def _project(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("PHLO_PROJECT", "shop")
    monkeypatch.delenv("PHLO_RUN_EVIDENCE_DB_URL", raising=False)
    monkeypatch.setattr(data_product_evidence, "get_postgres_settings", _Settings)
    monkeypatch.setattr(data_product_evidence, "_store", lambda dsn: _Store())
    monkeypatch.setattr(data_product_evidence, "_keeps_run_evidence", lambda dsn: True)
    _get_config.cache_clear()
    yield
    _get_config.cache_clear()


def _evidence() -> tuple:
    (spec,) = PostgresResourceProvider().get_data_product_evidence_sources()
    return spec.provider.evidence("dlt_events", [EVIDENCE_KIND_QUALITY])


def test_the_latest_run_in_postgres_is_evidence() -> None:
    (record,) = _evidence()

    assert record.payload["passed"] is True
    assert record.payload["run_id"] == "run-1"


def test_phlo_that_already_reads_this_database_gets_it_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PHLO_RUN_EVIDENCE_DB_URL", "postgresql://phlo@postgres/phlo")

    assert _evidence() == ()


def test_a_database_without_run_records_gives_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(data_product_evidence, "_keeps_run_evidence", lambda dsn: False)

    assert _evidence() == ()


def test_a_database_that_cannot_be_reached_gives_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    def unreachable(dsn: str) -> bool:
        raise psycopg2.OperationalError("connection refused")

    monkeypatch.setattr(data_product_evidence, "_keeps_run_evidence", unreachable)

    assert _evidence() == ()
