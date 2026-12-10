"""phlo-fivetran plugs in through entry points; phlo names nothing Fivetran."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import phlo
from phlo.plugins.base import IngestionWorkflow

from phlo_fivetran.decorator import clear_fivetran_assets, fivetran, get_fivetran_assets
from phlo_fivetran.plugin import FivetranAssetProvider, FivetranIngestionProvider


def test_providers_wire_the_decorator_and_assets():
    provider = FivetranIngestionProvider()
    assert provider.get_decorator() is fivetran
    assert not provider.ingestion_support.can_apply_policies
    clear_fivetran_assets()

    @fivetran("sf_conn")
    def crm():
        pass

    assert [spec.key for spec in FivetranAssetProvider().get_assets()] == ["fivetran_crm"]
    assert provider.get_asset_retriever()() == get_fivetran_assets()
    FivetranAssetProvider().clear_registries()
    assert get_fivetran_assets() == []


def test_phlo_ingest_fivetran_resolves_from_the_installed_plugin():
    assert "fivetran" in phlo.ingest.providers()
    assert phlo.ingest.fivetran is not None


def test_workflow_check_warns_about_unset_secrets(tmp_path, monkeypatch):
    monkeypatch.delenv("FIVETRAN_API_KEY", raising=False)
    monkeypatch.setenv("FIVETRAN_API_SECRET", "set")
    clear_fivetran_assets()

    @fivetran("sf_conn")
    def crm():
        pass

    workflow = IngestionWorkflow(
        path=tmp_path / "workflows" / "ingestion" / "crm" / "crm.py",
        provider="fivetran",
        module=SimpleNamespace(crm=crm),
        assets=tuple(get_fivetran_assets()),
    )
    [finding] = FivetranIngestionProvider().check_workflow(workflow)
    assert finding.severity == "warning"
    assert "phlo secrets set FIVETRAN_API_KEY" in finding.message
    monkeypatch.setenv("FIVETRAN_API_KEY", "set")
    assert list(FivetranIngestionProvider().check_workflow(workflow)) == []
    clear_fivetran_assets()
    assert Path(tmp_path).exists()
