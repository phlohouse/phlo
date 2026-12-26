"""Shared fixtures for the phlo-dlt tests."""

import pytest

from phlo_dlt.decorator import clear_ingestion_assets


@pytest.fixture(autouse=True)
def _isolated_ingestion_registry():
    """Start every test with an empty ingestion registry, whatever ran before it.

    The registry is process-global, so an earlier module on the same worker could
    otherwise leave assets that tests reading ``get_ingestion_assets()[0]`` see.
    """
    clear_ingestion_assets()
    yield
    clear_ingestion_assets()


@pytest.fixture(autouse=True)
def _no_airflow_secrets(monkeypatch):
    """Keep dlt from asking Airflow about every setting.

    This workspace installs Airflow, so dlt adds it as a secrets provider. Each
    lookup then fails and is logged, which is most of a load's time here.
    """
    monkeypatch.setenv("PROVIDERS__ENABLE_AIRFLOW_SECRETS", "false")
