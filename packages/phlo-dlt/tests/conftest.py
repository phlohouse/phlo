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
