"""The Fivetran client against a fake of Fivetran's REST API, over real HTTP."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from phlo_fivetran.client import (
    AmbiguousSyncStateError,
    Connection,
    FivetranAuthError,
    FivetranError,
    SyncFailedError,
    enabled_tables,
)


def test_sends_basic_auth_and_the_version_2_accept_header(fake_fivetran, fast_client):
    client = fast_client()
    connection = client.get_connection("sf_conn")
    [headers] = fake_fivetran.headers
    assert headers["Accept"] == "application/json;version=2"
    assert headers["Authorization"] == "Basic ZmFrZS1rZXk6ZmFrZS1zZWNyZXQ="
    assert connection.service == "salesforce"
    assert connection.setup_state == "connected"
    assert connection.last_sync_succeeded


def test_wrong_credentials_fail_naming_the_secrets(fast_client):
    with pytest.raises(FivetranAuthError, match="FIVETRAN_API_KEY"):
        fast_client(secret="wrong").get_connection("sf_conn")


def test_credentials_are_required():
    from phlo_fivetran.client import FivetranClient

    with pytest.raises(FivetranAuthError):
        FivetranClient("", "secret")


def test_rate_limits_and_server_errors_are_retried(fake_fivetran, fast_client):
    fake_fivetran.rate_limit_next = 2
    fake_fivetran.server_errors_next = 1
    assert fast_client().get_connection("sf_conn").id == "sf_conn"


def test_gives_up_after_the_configured_retries(fake_fivetran, fast_client):
    fake_fivetran.server_errors_next = 10
    with pytest.raises(FivetranError, match="503"):
        fast_client().get_connection("sf_conn")


def test_unknown_connection_reports_fivetrans_message(fast_client):
    with pytest.raises(FivetranError, match="doesn't exist"):
        fast_client().get_connection("nope")


def test_lists_every_page_of_connections(fake_fivetran, fast_client):
    fake_fivetran.page_size = 1
    ids = [item["id"] for item in fast_client().list_connections()]
    assert ids == ["sf_conn", "pg_conn"]
    assert [item["id"] for item in fast_client().list_groups()] == ["grp_lake"]


def test_enabled_tables_use_destination_names_and_skip_disabled(fast_client):
    assert fast_client().enabled_tables("sf_conn") == [
        "salesforce.account",
        "salesforce.opportunity",
    ]
    # A disabled schema hides its enabled tables too.
    assert fast_client().enabled_tables("pg_conn") == ["app_public.users"]


def test_enabled_tables_of_an_empty_config():
    assert enabled_tables({}) == []
    assert enabled_tables({"schemas": []}) == []


def test_sync_starts_one_and_waits_for_it(fake_fivetran, fast_client):
    before = fake_fivetran.connection("sf_conn")["succeeded_at"]
    evidence = fast_client().sync("sf_conn", timeout_seconds=60)
    assert fake_fivetran.posted("/sync") == [{"force": False}]
    assert evidence.triggered and not evidence.joined_running_sync
    assert evidence.connection.succeeded_at > datetime.fromisoformat(before.replace("Z", "+00:00"))
    metadata = evidence.metadata()
    assert metadata["fivetran_connection_id"] == "sf_conn"
    assert metadata["fivetran_dashboard_url"].endswith("/connections/sf_conn")
    assert metadata["fivetran_previous_completed_at"] is not None


def test_a_failed_sync_fails_with_fivetrans_reason(fake_fivetran, fast_client):
    fake_fivetran.next_outcome = "failure"
    with pytest.raises(SyncFailedError, match="token expired"):
        fast_client().sync("sf_conn", timeout_seconds=60)


def test_a_paused_connection_is_never_synced(fake_fivetran, fast_client):
    with pytest.raises(FivetranError, match="paused"):
        fast_client().sync("pg_conn", timeout_seconds=60)
    assert fake_fivetran.posted("/sync") == []


def test_a_broken_connection_is_never_synced(fake_fivetran, fast_client):
    fake_fivetran.connection("sf_conn")["status"]["setup_state"] = "broken"
    with pytest.raises(FivetranError, match="not set up"):
        fast_client().sync("sf_conn", timeout_seconds=60)
    assert fake_fivetran.posted("/sync") == []


def test_joins_a_sync_already_running(fake_fivetran, fast_client):
    fake_fivetran.connection("sf_conn")["status"]["sync_state"] = "syncing"
    fake_fivetran._pending["sf_conn"] = 3
    evidence = fast_client().sync("sf_conn", timeout_seconds=60)
    assert evidence.joined_running_sync
    assert evidence.connection.last_sync_succeeded


def test_force_restarts_a_running_sync(fake_fivetran, fast_client):
    fake_fivetran.connection("sf_conn")["status"]["sync_state"] = "syncing"
    evidence = fast_client().sync("sf_conn", timeout_seconds=60, force=True)
    assert fake_fivetran.posted("/sync") == [{"force": True}]
    assert not evidence.joined_running_sync


def test_times_out_naming_the_sync_state(fake_fivetran, fast_client):
    fake_fivetran.sync_polls = 10_000
    ticks = iter(range(0, 10_000, 30))
    client = fast_client(clock=lambda: next(ticks))
    with pytest.raises(TimeoutError, match="'syncing'"):
        client.sync("sf_conn", timeout_seconds=100)


def test_an_unknown_sync_state_fails_closed(fake_fivetran, fast_client):
    fake_fivetran.connection("sf_conn")["status"]["sync_state"] = "teleporting"
    with pytest.raises(AmbiguousSyncStateError, match="teleporting"):
        fast_client().sync("sf_conn", timeout_seconds=60)
    assert fake_fivetran.posted("/sync") == []


def test_pausing_during_a_sync_fails_the_wait(fake_fivetran, fast_client):
    fake_fivetran.sync_polls = 10_000
    client = fast_client()

    def pause(connection: Connection) -> None:
        fake_fivetran.connection("sf_conn")["paused"] = True

    client.start_sync("sf_conn")
    with pytest.raises(FivetranError, match="paused before its sync finished"):
        client.wait_for_sync(
            "sf_conn",
            after=datetime.now(UTC),
            timeout_seconds=60,
            on_poll=pause,
        )


def test_last_sync_reports_fivetrans_own_runs(fake_fivetran, fast_client):
    fake_fivetran.finish_scheduled_sync("sf_conn")
    evidence = fast_client().last_sync("sf_conn")
    assert not evidence.triggered
    assert fake_fivetran.posted("/sync") == []
    fake_fivetran.finish_scheduled_sync("sf_conn", failed=True)
    with pytest.raises(SyncFailedError):
        fast_client().last_sync("sf_conn")


def test_last_sync_of_a_never_synced_connection(fake_fivetran, fast_client):
    with pytest.raises(FivetranError, match="has not finished a sync"):
        fast_client().last_sync("pg_conn")


def test_connection_without_status_fails_closed():
    with pytest.raises(AmbiguousSyncStateError):
        Connection.from_api({"id": "x"})
    with pytest.raises(AmbiguousSyncStateError):
        Connection.from_api(
            {"id": "x", "status": {"sync_state": "scheduled"}, "succeeded_at": "yesterday"}
        )
