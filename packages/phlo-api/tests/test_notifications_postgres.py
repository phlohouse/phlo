"""Personal inbox reads survive connections while remaining actor- and environment-bound."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from starlette.requests import Request
from testcontainers.community.postgres import PostgresContainer

from phlo_api import database, notifications
from phlo_api.activity import FailureReason


def _problem(cur, identity, env="prod", taker=None):
    cur.execute(
        "INSERT INTO phlo.problem(problem_id,env,kind,about,title,asset_ids,taker,began_at,last_at)"
        " VALUES (%s,%s,'report',%s,'Wrong',jsonb_build_array(%s::text),%s,now(),now())",
        (identity, env, identity, identity, taker),
    )


def _event(cur, identity, problem, env="prod", at=None):
    cur.execute(
        "INSERT INTO phlo.problem_event(event_id,problem_id,env,actor,kind,occurred_at)"
        " VALUES (%s,%s,%s,'sam','noted',coalesce(%s,now()))",
        (identity, problem, env, at),
    )


def _listed(request, env, view, limit, after=None, *, unread_only=False, loads=()):
    return notifications._page(request, env, view, limit, after, unread_only, list(loads))


@pytest.mark.integration
def test_notification_filters_and_read_receipts_are_durable_and_actor_scoped(monkeypatch):
    with PostgresContainer("postgres:18-alpine", password="test") as postgres:
        monkeypatch.setenv("PHLO_RUN_EVIDENCE_DB_URL", postgres.get_connection_url(driver=None))
        subject = {"value": "alice"}
        monkeypatch.setattr(
            database,
            "get_request_principal",
            lambda request: SimpleNamespace(
                subject=subject["value"],
                principal_type="user",
                email=f"{subject['value']}@example.com",
            ),
        )
        database.initialize_database()
        database.initialize_database()
        with database.transaction() as connection, connection.cursor() as cur:
            for identity, env, owner in [
                ("assigned", "prod", "alice"),
                ("watched", "prod", "bob"),
                ("other", "staging", "alice"),
            ]:
                _problem(cur, identity, env, owner)
                _event(cur, f"event-{identity}", identity, env)
            cur.execute(
                "INSERT INTO phlo.problem_watcher(env,problem_id,subject) VALUES ('prod','watched','alice')"
            )
            cur.execute("INSERT INTO phlo.person(subject,name) VALUES ('sam','sam@example.com')")
        request = Request(
            {
                "type": "http",
                "method": "PUT",
                "scheme": "http",
                "server": ("testserver", 80),
                "path": "/api/v1/notifications/read-state",
                "query_string": b"env=prod",
                "headers": [
                    (b"x-phlo-intent", b"notifications.mark-read"),
                    (b"content-type", b"application/json"),
                ],
            }
        )
        assigned = _listed(request, "prod", "for_you", 100)
        watching = _listed(request, "prod", "watching", 100)
        # Whoever asks to be told about a problem hears of it with their own.
        assert {item.id for item in assigned.items} == {"event-assigned", "event-watched"}
        assert [item.id for item in watching.items] == ["event-watched"]
        assert [(item.actor, item.actor_name) for item in watching.items] == [
            ("sam", "sam@example.com")
        ]
        notifications.v1_notifications_read(
            request, notifications.NotificationReadInput(event_ids=["event-assigned"]), "prod"
        )
        database.initialize_database()
        read = {item.id: item.read for item in _listed(request, "prod", "for_you", 100).items}
        assert read == {"event-assigned": True, "event-watched": False}
        subject["value"] = "bob"
        bob = _listed(request, "prod", "all", 100)
        assert all(not item.read for item in bob.items)
        subject["value"] = "alice"
        with pytest.raises(Exception) as denied:
            notifications.v1_notifications_read(
                request, notifications.NotificationReadInput(event_ids=["event-other"]), "prod"
            )
        assert denied.value.status_code == 404


@pytest.mark.integration
def test_a_long_list_goes_on_where_it_stopped(monkeypatch):
    with PostgresContainer("postgres:18-alpine", password="test") as postgres:
        monkeypatch.setenv("PHLO_RUN_EVIDENCE_DB_URL", postgres.get_connection_url(driver=None))
        actor = SimpleNamespace(subject="alice", principal_type="user", email="alice@example.com")
        monkeypatch.setattr(database, "get_request_principal", lambda request: actor)
        database.initialize_database()
        with database.transaction() as connection, connection.cursor() as cur:
            _problem(cur, "one", taker="alice")
            cur.execute("SELECT now()")
            [at] = cur.fetchone()
            for index in range(150):
                _event(cur, f"event-{index:03d}", "one", at=at)
            cur.execute(
                "INSERT INTO phlo.problem_event_read(env,subject,event_id) SELECT 'prod','alice',event_id FROM phlo.problem_event ORDER BY event_id DESC LIMIT 100"
            )
        request = Request(
            {
                "type": "http",
                "method": "PUT",
                "scheme": "http",
                "server": ("testserver", 80),
                "path": "/api/v1/notifications",
                "query_string": b"env=prod",
                "headers": [
                    (b"x-phlo-intent", b"notifications.mark-read"),
                    (b"content-type", b"application/json"),
                ],
            }
        )
        first = _listed(request, "prod", "all", 100)
        assert len(first.items) == 100 and first.unread == 0 and first.next_cursor
        second = _listed(request, "prod", "all", 100, first.next_cursor)
        assert [item.id for item in second.items] == [
            f"event-{index:03d}" for index in range(49, -1, -1)
        ]
        assert second.unread == 50 and second.next_cursor is None and not second.truncated

        unread = _listed(request, "prod", "all", 10, unread_only=True)
        assert [item.id for item in unread.items] == [
            f"event-{index:03d}" for index in range(49, 39, -1)
        ]
        notifications.v1_notifications_read(
            request,
            notifications.NotificationReadInput(event_ids=[item.id for item in unread.items]),
            "prod",
        )
        continued = _listed(request, "prod", "all", 10, unread.next_cursor, unread_only=True)
        assert [item.id for item in continued.items] == [
            f"event-{index:03d}" for index in range(39, 29, -1)
        ]
        for env, view, unread_only in [
            ("staging", "all", True),
            ("prod", "watching", True),
            ("prod", "all", False),
        ]:
            with pytest.raises(Exception) as invalid:
                _listed(request, env, view, 10, unread.next_cursor, unread_only=unread_only)
            assert invalid.value.status_code == 400
        actor.subject = "bob"
        with pytest.raises(Exception) as invalid_actor:
            _listed(request, "prod", "all", 10, unread.next_cursor, unread_only=True)
        assert invalid_actor.value.status_code == 400
        actor.subject = "alice"


def _load(began, last, *, standing=True, reason_id="0123456789ab"):
    reason = FailureReason(
        id=reason_id,
        kind="unreachable",
        title="shop-db did not answer",
        detail="Connection refused",
        subject="shop-db",
        error_type="ConnectionError",
        file=None,
        line=None,
        stage=None,
        first_failed_at=began,
        last_failed_at=last,
        latest_run_id="run",
        run_count=1,
        stopped_count=int(standing),
        recovered_count=int(not standing),
        replaced_count=0,
        gone_count=0,
        retrying_count=0,
        never_loaded_count=0,
        domains=[],
        affected=["orders"],
        missing=[],
        missing_count=0,
        jobs=[],
        buckets=[],
    )
    return notifications.FailedLoad(reason, began, standing)


def _id(load):
    return load.item(None).id


@pytest.mark.integration
def test_a_failed_load_is_read_until_it_starts_to_fail_anew(monkeypatch):
    with PostgresContainer("postgres:18-alpine", password="test") as postgres:
        monkeypatch.setenv("PHLO_RUN_EVIDENCE_DB_URL", postgres.get_connection_url(driver=None))
        actor = SimpleNamespace(subject="alice", principal_type="user", email="alice@example.com")
        monkeypatch.setattr(database, "get_request_principal", lambda request: actor)
        database.initialize_database()
        now = datetime.now(UTC)
        with database.transaction() as connection, connection.cursor() as cur:
            _problem(cur, "one", taker="alice")
            _event(cur, "newer", "one", at=now - timedelta(hours=1))
            _event(cur, "older", "one", at=now - timedelta(hours=3))
            cur.execute(
                "INSERT INTO phlo.failed_load_read VALUES ('prod','alice','ffffffffffff',%s)",
                (now - timedelta(days=40),),
            )
        request = Request(
            {
                "type": "http",
                "method": "PUT",
                "scheme": "http",
                "server": ("testserver", 80),
                "path": "/api/v1/notifications/read-state",
                "query_string": b"env=prod",
                "headers": [
                    (b"x-phlo-intent", b"notifications.mark-read"),
                    (b"content-type", b"application/json"),
                ],
            }
        )

        def shown(*loads, **more):
            return _listed(request, "prod", "all", more.pop("limit", 100), loads=loads, **more)

        def item(*loads):
            [found] = [one for one in shown(*loads).items if one.type == "failed_load"]
            return found

        began = now - timedelta(hours=2)
        load = _load(began, now - timedelta(hours=2))
        # Both kinds are one list by time, also over more than one page.
        assert [one.id for one in shown(load).items] == ["newer", _id(load), "older"]
        first = shown(load, limit=2)
        assert [one.id for one in first.items] == ["newer", _id(load)]
        rest = shown(load, limit=2, after=first.next_cursor)
        assert [one.id for one in rest.items] == ["older"]
        assert rest.next_cursor is None

        assert not item(load).read
        body = notifications.NotificationReadInput(event_ids=["newer", _id(load)])
        assert notifications.v1_notifications_read(request, body, "prod").event_ids == [
            "newer",
            _id(load),
        ]
        assert item(load).read
        assert [one.id for one in shown(load, unread_only=True).items] == ["older"]
        # The schedule fails again for the same reason: that is no news.
        assert item(_load(began, now)).read
        # It worked in between, and stopped again.
        again = _load(now - timedelta(minutes=5), now)
        assert not item(again).read
        # What loads again asks for nothing.
        assert item(_load(now - timedelta(minutes=5), now, standing=False)).read
        # Reading an older list later takes nothing back.
        for one in (again, load):
            notifications.v1_notifications_read(
                request, notifications.NotificationReadInput(event_ids=[_id(one)]), "prod"
            )
        assert item(again).read
        actor.subject = "bob"
        assert not item(load).read
        with database.transaction() as connection, connection.cursor() as cur:
            cur.execute("SELECT reason_id FROM phlo.failed_load_read")
            assert cur.fetchall() == [("0123456789ab",)]
