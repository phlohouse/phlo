"""Destinations chosen by the URLs in phlo.yaml's ``alerts:`` key."""

from __future__ import annotations

import smtplib
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest
import requests
from phlo.capabilities.alerts import AlertDeliveryError, AlertEvent, AlertKind

from phlo_alerting import url_destinations as dest
from phlo_alerting.resource_provider import AlertingResourceProvider

SLACK = "https://hooks.slack.com/services/T0/B0/secret"


def _event(kind: AlertKind = "run_failed", **extra: Any) -> AlertEvent:
    return AlertEvent(kind=kind, key="run:1", title="Run failed: job", message="boom", **extra)


@pytest.fixture()
def posts(monkeypatch):
    calls: list[tuple[str, dict]] = []
    status = {"code": 200}

    def post(url, json, timeout):
        calls.append((url, json))
        return SimpleNamespace(status_code=status["code"])

    monkeypatch.setattr(dest.requests, "post", post)
    return calls, status


def _winner(url: str) -> str:
    specs = AlertingResourceProvider().get_alert_destinations()
    scored = sorted(((spec.provider.match(url), spec.name) for spec in specs), reverse=True)
    return scored[0][1] if scored[0][0] else "none"


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (SLACK, "slack"),
        ("https://example.com/hook", "webhook"),
        ("http://10.0.0.5:8080/hook", "webhook"),
        ("pagerduty://routingkey", "pagerduty"),
        ("smtp://mail.example.com?to=a@example.com", "email"),
        ("smtps://mail.example.com?to=a@example.com", "email"),
        ("ftp://example.com", "none"),
    ],
)
def test_url_picks_destination(url: str, expected: str) -> None:
    assert _winner(url) == expected


def test_webhook_posts_the_event_json(posts) -> None:
    calls, _ = posts
    dest.WebhookDestination().send("https://example.com/hook", _event(project="demo"))
    url, body = calls[0]
    assert url == "https://example.com/hook"
    assert body["schema"] == "phlo.alert.v1" and body["kind"] == "run_failed"
    assert body["project"] == "demo"


def test_non_2xx_is_a_delivery_error_without_the_url(posts) -> None:
    _, status = posts
    status["code"] = 500
    with pytest.raises(AlertDeliveryError) as raised:
        dest.SlackDestination().send(SLACK, _event())
    assert "secret" not in str(raised.value) and "500" in str(raised.value)


def test_network_error_is_a_delivery_error_without_the_url(monkeypatch) -> None:
    def post(url, json, timeout):
        raise requests.ConnectionError(f"cannot reach {url}")

    monkeypatch.setattr(dest.requests, "post", post)
    with pytest.raises(AlertDeliveryError) as raised:
        dest.WebhookDestination().send("https://user:pw@example.com/x", _event())
    assert "pw" not in str(raised.value)


def test_slack_message(posts) -> None:
    calls, _ = posts
    dest.SlackDestination().send(SLACK, _event(subject="orders", run_id="abc"))
    body = calls[0][1]
    assert body["text"] == "[ERROR] Run failed: job"
    assert "Run: abc" in body["attachments"][0]["text"]


def test_slack_shows_an_error_as_text_not_as_a_mention(posts) -> None:
    calls, _ = posts
    dest.SlackDestination().send(SLACK, _event(subject="<!channel> & <class 'int'>"))
    text = calls[0][1]["attachments"][0]["text"]
    assert "Subject: &lt;!channel&gt; &amp; &lt;class 'int'&gt;" in text


def test_slack_rejects_a_non_webhook_path() -> None:
    with pytest.raises(ValueError):
        dest.SlackDestination().check("https://hooks.slack.com/other")


def test_pagerduty_triggers_and_recovery_resolves(posts) -> None:
    calls, status = posts
    status["code"] = 202
    pd = dest.PagerDutyDestination()
    pd.send("pagerduty://key123", _event("service_unhealthy", details={"incident_key": "svc:t"}))
    pd.send("pagerduty://key123", _event("service_recovered", details={"incident_key": "svc:t"}))
    trigger, resolve = (body for _, body in calls)
    assert calls[0][0] == "https://events.pagerduty.com/v2/enqueue"
    assert trigger["routing_key"] == "key123" and trigger["event_action"] == "trigger"
    assert resolve["event_action"] == "resolve" and resolve["dedup_key"] == "svc:t"
    with pytest.raises(ValueError):
        pd.check("pagerduty://")


class FakeSMTP:
    instances: list[FakeSMTP] = []

    def __init__(self, host, port, timeout=None, context=None) -> None:
        self.host, self.port = host, port
        self.tls = False
        self.login_args = None
        self.messages = []
        FakeSMTP.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self, context=None):
        self.tls = True

    def login(self, user, password):
        self.login_args = (user, password)

    def send_message(self, message):
        self.messages.append(message)


@pytest.fixture()
def smtp(monkeypatch):
    FakeSMTP.instances = []
    monkeypatch.setattr(dest.smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(dest.smtplib, "SMTP_SSL", FakeSMTP)
    return FakeSMTP.instances


def test_email_uses_starttls_and_login(smtp) -> None:
    url = "smtp://alerts%40example.com:p%40ss@mail.example.com?to=a@example.com,b@example.com"
    email = dest.EmailDestination()
    email.check(url)
    email.send(url, _event())
    [client] = smtp
    assert (client.host, client.port, client.tls) == ("mail.example.com", 587, True)
    assert client.login_args == ("alerts@example.com", "p@ss")
    message = client.messages[0]
    assert message["To"] == "a@example.com, b@example.com"
    assert message["From"] == "alerts@example.com"
    assert message["Subject"] == "[ERROR] Run failed: job"


def test_email_keeps_the_plus_sign_of_an_address(smtp) -> None:
    url = "smtp://mail.example.com?to=ops+phlo@example.com&from=phlo+dev@example.com"
    dest.EmailDestination().send(url, _event())
    message = smtp[0].messages[0]
    assert (message["To"], message["From"]) == ("ops+phlo@example.com", "phlo+dev@example.com")


def test_email_starttls_can_be_switched_off_explicitly(smtp) -> None:
    dest.EmailDestination().send("smtp://relay:25?to=a@x.org&starttls=false", _event())
    assert smtp[0].tls is False and smtp[0].port == 25 and smtp[0].login_args is None


@pytest.mark.parametrize(
    "url",
    [
        "smtp://mail.example.com",
        "smtp://user@mail.example.com?to=a@x.org",
        "smtp://mail.example.com?to=a@x.org&starttls=maybe",
    ],
)
def test_email_rejects_incomplete_urls(url: str) -> None:
    with pytest.raises(ValueError):
        dest.EmailDestination().check(url)


def test_email_failure_is_a_delivery_error(monkeypatch) -> None:
    def refuse(*args, **kwargs):
        raise smtplib.SMTPConnectError(421, b"busy")

    monkeypatch.setattr(dest.smtplib, "SMTP", refuse)
    with pytest.raises(AlertDeliveryError, match="SMTPConnectError"):
        dest.EmailDestination().send("smtp://mail.example.com?to=a@x.org", _event())


def test_a_long_title_with_lines_reaches_everyone(smtp, posts) -> None:
    calls, status = posts
    status["code"] = 202
    event = replace(_event(), title="Run failed:\nKeyError " + "x" * 3000)

    dest.EmailDestination().send("smtp://mail.example.com?to=a@x.org", event)
    dest.PagerDutyDestination().send("pagerduty://key123", event)

    assert smtp[0].messages[0]["Subject"].startswith("[ERROR] Run failed: KeyError xxx")
    assert len(calls[0][1]["payload"]["summary"]) == 1024


_MAIL = {"to": "sam@example.com, jo+x@example.com", "server": "mail.example.com", "port": "587"}


@pytest.mark.parametrize(
    ("place", "values", "url"),
    [
        ("observatory", {}, "observatory"),
        (
            "slack",
            {"link": " https://hooks.slack.com/services/T/B/x "},
            "https://hooks.slack.com/services/T/B/x",
        ),
        ("webhook", {"link": "https://example.com/hook"}, "https://example.com/hook"),
        ("pagerduty", {"key": "a/key"}, "pagerduty://a%2Fkey"),
        ("email", _MAIL, "smtp://mail.example.com:587?to=sam%40example.com,jo%2Bx%40example.com"),
        (
            "email",
            {**_MAIL, "port": "465", "to": "a@b.c", "user": "me@b.c", "password": "a:b/c@d?"},
            "smtps://me%40b.c:a%3Ab%2Fc%40d%3F@mail.example.com:465?to=a%40b.c",
        ),
    ],
)
def test_what_someone_fills_in_makes_an_address_that_the_same_place_takes(
    place: str, values: dict[str, str], url: str
) -> None:
    specs = {
        spec.name: spec.provider for spec in AlertingResourceProvider().get_alert_destinations()
    }
    assert specs[place].address(values) == url
    assert _winner(url) == place
    specs[place].check(url)


@pytest.mark.parametrize(
    ("place", "values"),
    [
        ("slack", {"link": "https://example.com/secret"}),
        ("slack", {"link": "https://hooks.slack.com/secret"}),
        ("webhook", {"link": "ftp://secret.example.com"}),
        ("pagerduty", {"key": " "}),
        ("email", {**_MAIL, "to": "secret"}),
        ("email", {**_MAIL, "server": "mail/secret"}),
        ("email", {**_MAIL, "port": "70000"}),
        ("email", {**_MAIL, "user": "secret"}),
    ],
)
def test_what_does_not_fit_is_refused_without_repeating_it(
    place: str, values: dict[str, str]
) -> None:
    specs = {
        spec.name: spec.provider for spec in AlertingResourceProvider().get_alert_destinations()
    }
    with pytest.raises(ValueError) as refused:
        specs[place].address(values)
    assert "secret" not in str(refused.value)


def test_a_plus_sign_that_was_filled_in_reaches_the_mail_server(smtp) -> None:
    url = dest.EmailDestination().address(_MAIL)
    assert dest.EmailDestination._settings(url)["recipients"] == [
        "sam@example.com",
        "jo+x@example.com",
    ]
