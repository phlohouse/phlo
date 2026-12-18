"""``@phlo.ingest.fivetran`` declares, syncs and records a connection."""

from __future__ import annotations

import pytest
from phlo.exceptions import PhloConfigError
from phlo.helpers.testing import FakeRuntimeContext

from phlo_fivetran.client import FivetranError, SyncFailedError
from phlo_fivetran.decorator import clear_fivetran_assets, fivetran, get_fivetran_assets


@pytest.fixture(autouse=True)
def _clean_registry():
    clear_fivetran_assets()
    yield
    clear_fivetran_assets()


def _declare(**kwargs):
    @fivetran("sf_conn", **kwargs)
    def salesforce():
        """CRM accounts and opportunities."""

    return get_fivetran_assets()[-1]


def _run(spec, **tags):
    return list(spec.run.fn(FakeRuntimeContext(tags=tags)))


def test_declares_one_ingestion_asset_named_after_the_function():
    spec = _declare(tables=["salesforce.account"])
    assert spec.key == "fivetran_salesforce"
    assert spec.description == "CRM accounts and opportunities."
    assert spec.tags["asset_type"] == "ingestion"
    assert spec.metadata["output_tables"] == ["salesforce.account"]
    assert spec.metadata["fivetran_connection_id"] == "sf_conn"
    assert spec.run.watch is None


def test_redeclaring_replaces_rather_than_duplicates():
    _declare()
    _declare()
    assert len(get_fivetran_assets()) == 1


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({"name": "Bad-Name"}, "lower case"),
        ({"tables": ["account"]}, "schema.table"),
        ({"schedule": "hourly"}, "schedule must be"),
        ({"schedule": "fivetran", "cron": "0 * * * *"}, "cron="),
        ({"api_key": "plain-text-key"}, "secret reference"),
        ({"pii": {"email": "hash"}}, "pii"),
        ({"on_schema_change": "fail"}, "on_schema_change"),
        ({"change_tracking": True}, "change_tracking"),
        ({"retention": {"column": "_fivetran_synced", "keep": "30d"}}, "tables="),
        ({"watch_interval_seconds": 5}, "at least 30"),
        ({"max_runtime_seconds": 0}, "positive"),
    ],
)
def test_refuses_bad_declarations(kwargs, match):
    with pytest.raises(PhloConfigError, match=match):
        _declare(**kwargs)


def test_connection_id_is_required():
    with pytest.raises(PhloConfigError, match="connection_id"):

        @fivetran("  ")
        def source():
            pass


def test_retention_names_the_declared_tables():
    spec = _declare(
        tables=["salesforce.account"], retention={"column": "_fivetran_synced", "keep": "30d"}
    )
    assert spec.metadata["phlo/retention"]["tables"] == ["salesforce.account"]


def test_run_syncs_and_records_the_landed_tables(fake_fivetran):
    spec = _declare(tables=["salesforce.account"])
    [result] = _run(spec)
    assert fake_fivetran.posted("/sync") == [{"force": False}]
    assert result.metadata["output_tables"] == ["salesforce.account"]
    assert result.metadata["fivetran_undeclared_tables"] == ["salesforce.opportunity"]
    assert result.metadata["fivetran_triggered_by_phlo"] is True


def test_run_without_declared_tables_records_what_fivetran_lands(fake_fivetran):
    [result] = _run(_declare())
    assert result.metadata["output_tables"] == ["salesforce.account", "salesforce.opportunity"]
    assert result.metadata["fivetran_undeclared_tables"] == []


def test_a_declared_table_fivetran_does_not_land_fails_before_syncing(fake_fivetran):
    spec = _declare(tables=["salesforce.task"])
    with pytest.raises(FivetranError, match="does not land salesforce.task"):
        _run(spec)
    assert fake_fivetran.posted("/sync") == []


def test_a_failed_sync_fails_the_run(fake_fivetran):
    fake_fivetran.next_outcome = "failure"
    with pytest.raises(SyncFailedError):
        _run(_declare())


def test_missing_secrets_fail_naming_phlo_secrets_set(fake_fivetran, monkeypatch):
    monkeypatch.delenv("FIVETRAN_API_SECRET")
    with pytest.raises(PhloConfigError, match="FIVETRAN_API_SECRET is not set"):
        _run(_declare())


def test_a_source_can_name_its_own_secrets(fake_fivetran, monkeypatch):
    monkeypatch.setenv("SALES_FIVETRAN_KEY", "fake-key")
    monkeypatch.setenv("SALES_FIVETRAN_SECRET", "fake-secret")
    monkeypatch.delenv("FIVETRAN_API_KEY")
    spec = _declare(api_key="${SALES_FIVETRAN_KEY}", api_secret="${SALES_FIVETRAN_SECRET}")
    assert _run(spec)[0].metadata["fivetran_triggered_by_phlo"] is True


def test_fivetran_schedule_watches_and_records_without_syncing(fake_fivetran):
    spec = _declare(schedule="fivetran")
    watch = spec.run.watch
    assert watch is not None and watch.interval_seconds == 300
    first = watch.fn()
    assert first is not None
    assert watch.fn() == first
    fake_fivetran.finish_scheduled_sync("sf_conn")
    assert watch.fn() != first

    [result] = _run(spec, **{"phlo/trigger": "watch"})
    assert fake_fivetran.posted("/sync") == []
    assert result.metadata["fivetran_triggered_by_phlo"] is False


def test_fivetran_schedule_records_a_failed_scheduled_sync_as_a_failure(fake_fivetran):
    spec = _declare(schedule="fivetran")
    fake_fivetran.finish_scheduled_sync("sf_conn", failed=True)
    with pytest.raises(SyncFailedError):
        _run(spec, **{"phlo/trigger": "watch"})


def test_fivetran_schedule_still_syncs_when_run_by_hand(fake_fivetran):
    spec = _declare(schedule="fivetran")
    _run(spec)
    assert fake_fivetran.posted("/sync") == [{"force": False}]


def test_watch_waits_for_the_first_sync(fake_fivetran):
    @fivetran("pg_conn", schedule="fivetran")
    def app():
        pass

    assert get_fivetran_assets()[-1].run.watch.fn() is None


def test_phlo_schedule_warns_when_fivetran_also_schedules(fake_fivetran):
    fake_fivetran.connection("sf_conn")["schedule_type"] = "auto"
    events = []

    class Logger:
        def __getattr__(self, level):
            return lambda message, *args, **kwargs: events.append((level, message, kwargs))

    spec = _declare()
    list(spec.run.fn(FakeRuntimeContext(logger_value=Logger())))
    assert any("fivetran_schedule_also_on" in str(event) for event in events)
