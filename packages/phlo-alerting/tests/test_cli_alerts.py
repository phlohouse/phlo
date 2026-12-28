"""What `phlo alerts test`, `list` and `status` say, and what the older destinations send."""

from __future__ import annotations

import json
import ssl
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
import requests
from click.testing import CliRunner
from phlo.capabilities.alerts import AlertDeliveryError
from rich.console import Console

from phlo_alerting import cli_alerts, manager
from phlo_alerting.cli_alerts import alerts_group
from phlo_alerting.destinations import email, pagerduty, slack
from phlo_alerting.manager import Alert, AlertDestination, AlertManager, AlertSeverity
from phlo_alerting.settings import AlertingSettings

HOOK = "https://hooks.slack.com/services/T0/B0/s3cret"


class Kept(AlertDestination):
    def __init__(self, works: bool = True) -> None:
        self.works, self.alerts = works, []

    def send(self, alert: Alert) -> bool:
        self.alerts.append(alert)
        return self.works


@pytest.fixture
def alerts(monkeypatch):
    """Run `phlo alerts` with destinations of the environment and of phlo.yaml."""
    env = AlertManager()
    project: list[Any] = []
    monkeypatch.setattr(cli_alerts, "get_alert_manager", lambda: env)
    monkeypatch.setattr(cli_alerts, "console", Console(width=200))
    monkeypatch.setattr("phlo.alerts.alerts_enabled", lambda: bool(project))
    monkeypatch.setattr("phlo.alerts.resolve_destinations", lambda: project)

    def run(*arguments: str):
        return CliRunner().invoke(alerts_group, list(arguments))

    return SimpleNamespace(run=run, env=env, project=project)


def test_without_anywhere_to_send_it_says_how_to_turn_alerts_on(alerts) -> None:
    refused = alerts.run("test")
    assert refused.exit_code == 1 and "No alert destinations configured" in refused.output
    for command in ("list", "status"):
        said = alerts.run(command)
        assert said.exit_code == 0 and "phlo alerts on" in said.output
    assert json.loads(alerts.run("list", "--json").stdout) == {"destinations": []}
    assert json.loads(alerts.run("status", "--json").stdout)["configured_destinations"] == []


def test_a_test_goes_to_the_named_destination_or_to_all(alerts) -> None:
    here, there = Kept(), Kept()
    alerts.env.register_destination("here", here)
    alerts.env.register_destination("there", there)

    said = alerts.run("test", "--destination", "here", "--severity", "critical", "--json")
    assert json.loads(said.stdout) == {
        "sent": True,
        "severity": "critical",
        "destinations": ["here"],
    }
    assert [alert.severity for alert in here.alerts] == [AlertSeverity.CRITICAL]
    assert there.alerts == []

    everyone = alerts.run("test", "--json")
    assert json.loads(everyone.stdout)["destinations"] == ["here", "there"]
    assert len(there.alerts) == 1


def test_a_test_that_nobody_took_fails(alerts) -> None:
    alerts.env.register_destination("here", Kept(works=False))
    refused = alerts.run("test")
    assert refused.exit_code == 1 and "Failed to send test alert" in refused.output


def test_phlo_yaml_decides_where_a_test_goes(alerts, monkeypatch) -> None:
    alerts.project += [
        SimpleNamespace(label="hooks.slack.com", destination_name="slack"),
        SimpleNamespace(label="smtp://mail", destination_name="email"),
    ]
    old = Kept()
    alerts.env.register_destination("old", old)
    sent: list[tuple[str, str, str | None]] = []

    def notify(events, destination=None):
        [event] = events
        sent.append((event.kind, event.severity, destination))

    monkeypatch.setattr("phlo.alerts.notify", notify)
    said = alerts.run("test", "--destination", "email", "--severity", "error", "--json")
    assert sent == [("test", "error", "email")]
    assert json.loads(said.stdout)["destinations"] == [
        {"label": "smtp://mail", "destination": "email"}
    ]
    assert "Test alert sent to hooks.slack.com (slack)" in alerts.run("test").output
    assert old.alerts == []

    def refuse(*_args, **_options):
        raise AlertDeliveryError("HTTP 500")

    monkeypatch.setattr("phlo.alerts.notify", refuse)
    refused = alerts.run("test")
    assert refused.exit_code == 1 and "HTTP 500" in refused.output

    listed = json.loads(alerts.run("list", "--json").stdout)["destinations"]
    assert [one["source"] for one in listed] == ["phlo.yaml", "phlo.yaml", "environment"]
    shown = alerts.run("list").output
    assert "slack (phlo.yaml)" in shown and "Kept" in shown
    assert "Configured Destinations: 3" in alerts.run("status").output
    assert "Next Steps" not in alerts.run("status").output


def test_a_setting_that_cannot_be_used_is_named(alerts, monkeypatch) -> None:
    def refuse():
        raise ValueError("alerts.to needs a URL")

    monkeypatch.setattr("phlo.alerts.alerts_enabled", refuse)
    for command in ("test", "list", "status"):
        refused = alerts.run(command)
        assert refused.exit_code == 1 and "alerts.to needs a URL" in refused.output


# -- what is sent --------------------------------------------------------------------------

ALERT = Alert(
    title="Load <failed>\nwith a second line",
    message="a < b & <script>alert(1)</script>",
    severity=AlertSeverity.CRITICAL,
    asset_name="raw.<orders>",
    run_id="0123456789abcdef",
    error_message="KeyError: <id>",
    timestamp=datetime(2026, 12, 27, 9, 30, tzinfo=UTC),
)


class Server:
    """An SMTP server that keeps what it was told."""

    def __init__(self, refuses: tuple[str, ...] = ()) -> None:
        self.refuses, self.did, self.message = refuses, [], None

    def __call__(self, host, port, timeout=None):
        self.did.append(("connect", host, port, timeout is not None))
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def starttls(self, context):
        self.did.append(("tls", context.verify_mode is ssl.CERT_REQUIRED, context.check_hostname))

    def login(self, user, password):
        self.did.append(("login", user, password))

    def send_message(self, message, to_addrs):
        self.message = message
        self.did.append(("to", *to_addrs))
        return dict.fromkeys(self.refuses, (550, b"unknown"))


def _email(monkeypatch, server: Server, **more: Any) -> email.EmailAlertDestination:
    monkeypatch.setattr(email.smtplib, "SMTP", server)
    given = {"smtp_host": "mail", "recipients": ["a@x.org", "b@x.org"], **more}
    return email.EmailAlertDestination(**given)


def test_an_email_is_encrypted_before_the_password_and_shows_text_as_it_is(monkeypatch) -> None:
    server = Server()
    destination = _email(monkeypatch, server, smtp_user="me@x.org", smtp_password="pw")

    assert destination.send(ALERT) is True
    assert server.did == [
        ("connect", "mail", 587, True),
        ("tls", True, True),
        ("login", "me@x.org", "pw"),
        ("to", "a@x.org", "b@x.org"),
    ]
    message = server.message
    assert message["Subject"] == "[CRITICAL] Load <failed> with a second line"
    assert (message["From"], message["To"]) == ("me@x.org", "a@x.org, b@x.org")
    plain, html = (part.get_content() for part in message.iter_parts())
    for text in ("a < b & <script>", "Asset: raw.<orders>", "0123456789abcdef", "KeyError: <id>"):
        assert text in plain
    assert "<script>" not in html and "a &lt; b &amp; &lt;script&gt;" in html
    for text in ("raw.&lt;orders&gt;", "KeyError: &lt;id&gt;", "#cc0000", "2026-12-27T09:30"):
        assert text in html


def test_an_email_leaves_out_what_an_alert_does_not_have(monkeypatch) -> None:
    server = Server()
    assert _email(monkeypatch, server).send(Alert(title="T", message="M")) is True
    assert not [step for step in server.did if step[0] == "login"]
    for part in server.message.iter_parts():
        text = part.get_content()
        assert not [word for word in ("Asset", "Run ID", "Error Details") if word in text]


def test_an_email_that_reached_someone_is_not_sent_again(monkeypatch) -> None:
    assert _email(monkeypatch, Server(refuses=("b@x.org",))).send(ALERT) is True


def test_an_email_that_was_not_sent_says_so(monkeypatch) -> None:
    server = Server()
    assert _email(monkeypatch, server, recipients=[]).send(ALERT) is False
    assert server.did == []

    def refuse(*_args, **_options):
        raise OSError("no route")

    monkeypatch.setattr(email.smtplib, "SMTP", refuse)
    assert email.EmailAlertDestination("mail", recipients=["a@x.org"]).send(ALERT) is False


@pytest.fixture
def posts(monkeypatch):
    sent: list[tuple[str, dict[str, Any]]] = []
    answer = SimpleNamespace(status_code=200)

    def post(url, json, timeout):
        assert timeout
        sent.append((url, json))
        return answer

    monkeypatch.setattr(requests, "post", post)
    return sent, answer


def test_slack_shows_text_as_it_is(posts) -> None:
    sent, answer = posts
    destination = slack.SlackAlertDestination(HOOK, channel="#data")
    assert destination.send(ALERT) is True
    [(url, payload)] = sent
    assert url == HOOK and payload["channel"] == "#data"
    [shown] = payload["attachments"]
    assert "<" not in json.dumps(payload) and "&lt;script&gt;" in shown["text"]
    fields = {field["title"]: field["value"] for field in shown["fields"]}
    assert fields["Run ID"] == "01234567" and fields["Asset"] == "raw.&lt;orders&gt;"
    assert shown["color"] == "#cc0000"

    answer.status_code = 404
    assert destination.send(ALERT) is False


def test_slack_never_logs_its_address(monkeypatch) -> None:
    said: list[Any] = []

    def refuse(url, **_options):
        raise requests.ConnectionError(f"Max retries exceeded with url: {url}")

    monkeypatch.setattr(requests, "post", refuse)
    for level in ("error", "exception"):
        monkeypatch.setattr(slack.logger, level, lambda *a, **k: said.append((a, k)), raising=False)
    assert slack.SlackAlertDestination(HOOK).send(ALERT) is False
    assert said and "s3cret" not in repr(said)
    assert said[0][1]["error_type"] == "ConnectionError"


def test_pagerduty_gets_a_summary_it_takes(posts) -> None:
    sent, answer = posts
    answer.status_code = 202
    destination = pagerduty.PagerDutyAlertDestination("key")
    assert destination.send(ALERT) is True
    long = Alert(title="x" * 3000, message="M", severity=AlertSeverity.INFO)
    assert destination.send(long) is True
    first, second = (payload for _, payload in sent)
    assert first["dedup_key"] == "phlo-raw.<orders>-0123456789abcdef"
    assert first["payload"]["severity"] == "critical"
    assert first["payload"]["custom_details"]["error"] == "KeyError: <id>"
    assert len(second["payload"]["summary"]) == 1024
    assert not {"asset", "run_id", "error"} & set(second["payload"]["custom_details"])

    # An answer of 200 is not PagerDuty's yes.
    answer.status_code = 200
    assert destination.send(ALERT) is False


def test_the_environment_says_who_gets_what(monkeypatch) -> None:
    settings = AlertingSettings(
        phlo_alert_slack_webhook=HOOK,
        phlo_alert_slack_channel="#data",
        phlo_alert_pagerduty_key="key",
        phlo_alert_email_smtp_host="mail",
        phlo_alert_email_recipients=["all@x.org"],
        phlo_alert_qa_email_recipients=["qa@x.org"],
        phlo_alert_owner_recipients={"ana": ["ana@x.org"], "nobody": []},
        phlo_alert_consumer_recipients={"finance": ["fin@x.org"]},
    )
    monkeypatch.setattr("phlo_alerting.settings.get_settings", lambda: settings)
    monkeypatch.setattr(manager, "_alert_manager", None)

    found = manager.get_alert_manager()
    assert found is manager.get_alert_manager()
    recipients = {
        name: destination.recipients
        for name, destination in found.destinations.items()
        if isinstance(destination, email.EmailAlertDestination)
    }
    assert recipients == {
        "email": ["all@x.org"],
        "qa_email": ["qa@x.org"],
        "owner:ana": ["ana@x.org"],
        "consumer:finance": ["fin@x.org"],
    }
    assert set(found.destinations) == {"slack", "pagerduty", *recipients}
    # Routes for one owner or reader are used only by name.
    sent: list[str] = []
    for name in found.destinations:
        found.destinations[name] = SimpleNamespace(send=lambda _, name=name: not sent.append(name))
    assert found.send(ALERT) is True
    assert sorted(sent) == ["email", "pagerduty", "slack"]
