"""Personal inbox reads survive connections while remaining actor- and environment-bound."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from starlette.requests import Request
from testcontainers.community.postgres import PostgresContainer

from phlo_api import incidents, notifications
from phlo_api.activity import FailureReason


def _listed(request, env, view, limit, after=None, *, unread_only=False, loads=()):
    return notifications._page(request, env, view, limit, after, unread_only, list(loads))


@pytest.mark.integration
def test_notification_filters_and_read_receipts_are_durable_and_actor_scoped(monkeypatch):
    with PostgresContainer("postgres:18-alpine", password="test") as postgres:
        monkeypatch.setenv("PHLO_RUN_EVIDENCE_DB_URL", postgres.get_connection_url(driver=None))
        subject = {"value": "alice"}
        monkeypatch.setattr(
            incidents,
            "get_request_principal",
            lambda request: SimpleNamespace(
                subject=subject["value"],
                principal_type="user",
                email=f"{subject['value']}@example.com",
            ),
        )
        monkeypatch.setattr(notifications, "_visible", lambda request, incident_id: True)
        incidents.initialize_incidents()
        incidents.initialize_incidents()
        with incidents._transaction() as connection, connection.cursor() as cur:
            for identity, env, owner in [
                ("assigned", "prod", "alice"),
                ("watched", "prod", "bob"),
                ("other", "staging", "alice"),
            ]:
                cur.execute(
                    "INSERT INTO phlo.incident(incident_id,env,asset_id,kind,title,status,owner) VALUES (%s,%s,%s,'audit','Real incident','open',%s)",
                    (identity, env, identity, owner),
                )
                cur.execute(
                    "INSERT INTO phlo.incident_event(event_id,incident_id,env,actor,kind,payload) VALUES (%s,%s,%s,'sensor','signal','{}')",
                    (f"event-{identity}", identity, env),
                )
            cur.execute(
                "INSERT INTO phlo.incident_subscription(env,incident_id,subject) VALUES ('prod','watched','alice')"
            )
            cur.execute("INSERT INTO phlo.person(subject,name) VALUES ('sensor','sam@example.com')")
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
        assert [item.id for item in assigned.items] == ["event-assigned"]
        assert [item.id for item in watching.items] == ["event-watched"]
        assert [(item.actor, item.actor_name) for item in watching.items] == [
            ("sensor", "sam@example.com")
        ]
        notifications.v1_notifications_read(
            request, notifications.NotificationReadInput(event_ids=["event-assigned"]), "prod"
        )
        incidents.initialize_incidents()
        assert _listed(request, "prod", "for_you", 100).items[0].read
        subject["value"] = "bob"
        bob = _listed(request, "prod", "all", 100)
        assert all(not item.read for item in bob.items)
        assert (
            notifications.v1_incident_subscription(request, "watched", "prod").subscribed is False
        )
        subject["value"] = "alice"
        assert notifications.v1_incident_subscription(request, "watched", "prod").subscribed is True
        with pytest.raises(Exception) as denied:
            notifications.v1_notifications_read(
                request, notifications.NotificationReadInput(event_ids=["event-other"]), "prod"
            )
        assert denied.value.status_code == 404


@pytest.mark.integration
def test_notification_backlog_keysets_unread_filter_and_denied_scan_continuation(monkeypatch):
    with PostgresContainer("postgres:18-alpine", password="test") as postgres:
        monkeypatch.setenv("PHLO_RUN_EVIDENCE_DB_URL", postgres.get_connection_url(driver=None))
        actor = SimpleNamespace(subject="alice", principal_type="user", email="alice@example.com")
        monkeypatch.setattr(incidents, "get_request_principal", lambda request: actor)
        monkeypatch.setattr(
            notifications, "_visible", lambda request, incident_id: incident_id != "hidden"
        )
        incidents.initialize_incidents()
        with incidents._transaction() as connection, connection.cursor() as cur:
            cur.executemany(
                "INSERT INTO phlo.incident(incident_id,env,asset_id,kind,title,status,owner) VALUES (%s,'prod',%s,'audit',%s,'open','alice')",
                [("visible", "asset", "Visible"), ("hidden", "secret", "Private")],
            )
            cur.executemany(
                "INSERT INTO phlo.incident_event(event_id,incident_id,env,actor,kind,payload,occurred_at) VALUES (%s,'visible','prod','sensor','signal','{}',now())",
                [(f"event-{index:03d}",) for index in range(150)],
            )
            cur.execute(
                "INSERT INTO phlo.incident_notification_read(env,subject,event_id) SELECT 'prod','alice',event_id FROM phlo.incident_event ORDER BY event_id DESC LIMIT 100"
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

        with incidents._transaction() as connection, connection.cursor() as cur:
            cur.executemany(
                "INSERT INTO phlo.incident_event(event_id,incident_id,env,actor,kind,payload,occurred_at) VALUES (%s,'hidden','prod','sensor','signal','{}',now()+interval '1 minute')",
                [(f"hidden-{index:03d}",) for index in range(201)],
            )
        denied_page = _listed(request, "prod", "all", 100)
        assert denied_page.items == [] and denied_page.next_cursor and denied_page.truncated
        visible_page = _listed(request, "prod", "all", 100, denied_page.next_cursor)
        assert len(visible_page.items) == 100
        assert all(item.incident_id == "visible" for item in visible_page.items)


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
        monkeypatch.setattr(incidents, "get_request_principal", lambda request: actor)
        monkeypatch.setattr(notifications, "_visible", lambda request, incident_id: True)
        incidents.initialize_incidents()
        now = datetime.now(UTC)
        with incidents._transaction() as connection, connection.cursor() as cur:
            cur.execute(
                "INSERT INTO phlo.incident(incident_id,env,asset_id,kind,title,status,owner)"
                " VALUES ('one','prod','orders','audit','Wrong','open','alice')"
            )
            cur.executemany(
                "INSERT INTO phlo.incident_event(event_id,incident_id,env,actor,kind,payload,occurred_at)"
                " VALUES (%s,'one','prod','sensor','signal','{}',%s)",
                [("newer", now - timedelta(hours=1)), ("older", now - timedelta(hours=3))],
            )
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
        with incidents._transaction() as connection, connection.cursor() as cur:
            cur.execute("SELECT reason_id FROM phlo.failed_load_read")
            assert cur.fetchall() == [("0123456789ab",)]
