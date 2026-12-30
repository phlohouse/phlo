"""Alert destinations chosen by the URLs in ``phlo.yaml``'s ``alerts:`` key.

Each class implements :class:`phlo.capabilities.alerts.AlertDestination` and
is exposed by :class:`phlo_alerting.resource_provider.AlertingResourceProvider`
as an ``alert_destination`` capability. Other packages can add more
destinations the same way; the most specific match for a URL wins. Each also says how
people pick it and what they fill in, which Observatory asks for (``AlertPlaceToPick``).

URL forms:

* ``observatory``: the list behind the bell in Observatory, which needs no address.
* ``https://hooks.slack.com/services/...``: a Slack incoming webhook.
* ``pagerduty://<routing key>``: PagerDuty Events API v2.
* ``smtp://user:password@host:587?to=a@example.com,b@example.com``: email over
  STARTTLS (``smtps://`` for implicit TLS, usually port 465). Optional query
  keys: ``from`` (default: the user, else ``phlo@<host>``) and
  ``starttls=false`` for a relay that offers no TLS, which is your choice.
* any other ``https://`` or ``http://`` URL: a generic webhook that receives
  the ``phlo.alert.v1`` JSON event.

Errors never repeat the URL, which usually holds a credential.
"""

from __future__ import annotations

import re
import smtplib
import ssl
from collections.abc import Mapping
from email.message import EmailMessage
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlsplit

import requests
from phlo.alerts import OBSERVATORY
from phlo.alerts.inbox import keep
from phlo.capabilities.alerts import AlertDeliveryError, AlertEvent, AlertField, AlertPlace

from phlo_alerting.destinations.slack import as_it_is

_TIMEOUT_SECONDS = 15
_SLACK_HOSTS = {"hooks.slack.com"}
_PAGERDUTY_URL = "https://events.pagerduty.com/v2/enqueue"
# PagerDuty refuses a longer one.
_PAGERDUTY_SUMMARY = 1024
_COLOURS = {"info": "#36a64f", "warning": "#ff9900", "error": "#ff3333", "critical": "#cc0000"}


def _lines(event: AlertEvent) -> list[str]:
    lines = [event.message]
    if event.project:
        lines.append(f"Project: {event.project}")
    if event.subject:
        lines.append(f"Subject: {event.subject}")
    if event.run_id:
        lines.append(f"Run: {event.run_id}")
    lines.append(f"When: {event.occurred_at.isoformat(timespec='seconds')}")
    return lines


def _post(url: str, payload: dict[str, Any], accepted: set[int] | None = None) -> None:
    try:
        response = requests.post(url, json=payload, timeout=_TIMEOUT_SECONDS)
    except requests.RequestException as exc:
        raise AlertDeliveryError(f"request failed ({type(exc).__name__})") from None
    ok = response.status_code in accepted if accepted else 200 <= response.status_code < 300
    if not ok:
        raise AlertDeliveryError(f"HTTP {response.status_code}")


class ObservatoryDestination:
    """Keep the alert in the project, where Observatory reads it."""

    def match(self, url: str) -> int:
        return 10 if url == OBSERVATORY else 0

    def check(self, url: str) -> None:
        return None

    def label(self, _url: str) -> str:
        return "Observatory"

    def place(self) -> AlertPlace:
        return AlertPlace("Here in Observatory")

    def address(self, _values: Mapping[str, str]) -> str:
        return OBSERVATORY

    def send(self, url: str, event: AlertEvent) -> None:
        try:
            keep(event)
        except OSError as exc:
            raise AlertDeliveryError(f"it could not be kept ({exc.strerror})") from exc


class WebhookDestination:
    """POST the ``phlo.alert.v1`` JSON event to any HTTP(S) endpoint."""

    def match(self, url: str) -> int:
        return 1 if urlsplit(url).scheme in {"http", "https"} else 0

    def check(self, url: str) -> None:
        if not urlsplit(url).hostname:
            raise ValueError("a webhook URL needs a host")

    def place(self) -> AlertPlace:
        return AlertPlace(
            "Another web address",
            (
                AlertField(
                    "link",
                    "Address",
                    kind="link",
                    placeholder="https://example.com/hook",
                    help="phlo posts each alert there as JSON.",
                ),
            ),
        )

    def address(self, values: Mapping[str, str]) -> str:
        url = values.get("link", "").strip()
        if self.match(url) == 0:
            raise ValueError("the address starts with https:// or http://")
        return url

    def send(self, url: str, event: AlertEvent) -> None:
        _post(url, event.as_payload())


class SlackDestination:
    """Post to a Slack incoming webhook."""

    def match(self, url: str) -> int:
        parts = urlsplit(url)
        return 10 if parts.scheme == "https" and parts.hostname in _SLACK_HOSTS else 0

    def check(self, url: str) -> None:
        if not urlsplit(url).path.startswith("/services/"):
            raise ValueError(
                "a Slack incoming webhook URL looks like https://hooks.slack.com/services/..."
            )

    def place(self) -> AlertPlace:
        return AlertPlace(
            "A Slack channel",
            (
                AlertField(
                    "link",
                    "The channel’s webhook",
                    kind="link",
                    placeholder="https://hooks.slack.com/services/…",
                    help="Slack makes one for a channel. Anyone who has it can post there, so "
                    "phlo keeps it with the project’s secrets.",
                    help_url="https://api.slack.com/messaging/webhooks",
                ),
            ),
        )

    def address(self, values: Mapping[str, str]) -> str:
        url = values.get("link", "").strip()
        if self.match(url) == 0:
            raise ValueError("a Slack webhook starts with https://hooks.slack.com/")
        self.check(url)
        return url

    def send(self, url: str, event: AlertEvent) -> None:
        payload = {
            "text": as_it_is(f"[{event.severity.upper()}] {event.title}"),
            "attachments": [
                {
                    "color": _COLOURS.get(event.severity, "#999999"),
                    "title": as_it_is(event.title),
                    "text": as_it_is("\n".join(_lines(event))),
                    "footer": f"phlo · {event.kind}",
                }
            ],
        }
        _post(url, payload)


class PagerDutyDestination:
    """Trigger a PagerDuty incident through the Events API v2."""

    def match(self, url: str) -> int:
        return 10 if urlsplit(url).scheme == "pagerduty" else 0

    def check(self, url: str) -> None:
        if not urlsplit(url).netloc:
            raise ValueError("a PagerDuty URL looks like pagerduty://<routing key>")

    def label(self, _url: str) -> str:
        """What to call the address in output: the rest of it is the key."""
        return "pagerduty://..."

    def place(self) -> AlertPlace:
        return AlertPlace(
            "PagerDuty",
            (
                AlertField(
                    "key",
                    "Integration key",
                    kind="password",
                    help="Add the integration “Events API V2” to a service in PagerDuty. It "
                    "shows the key.",
                    help_url="https://support.pagerduty.com/main/docs/services-and-integrations",
                ),
            ),
        )

    def address(self, values: Mapping[str, str]) -> str:
        key = values.get("key", "").strip()
        if not key:
            raise ValueError("PagerDuty needs an integration key")
        return f"pagerduty://{quote(key, safe='')}"

    def send(self, url: str, event: AlertEvent) -> None:
        recovered = event.kind in ("service_recovered", "computer_recovered")
        payload: dict[str, Any] = {
            "routing_key": unquote(urlsplit(url).netloc),
            "event_action": "resolve" if recovered else "trigger",
            # A recovery resolves the incident its unhealthy event opened.
            "dedup_key": str(event.details.get("incident_key") or event.key),
        }
        if not recovered:
            payload["payload"] = {
                "summary": event.title[:_PAGERDUTY_SUMMARY],
                "severity": event.severity,
                "source": event.project or "phlo",
                "timestamp": event.occurred_at.isoformat(),
                "custom_details": event.as_payload(),
            }
        _post(_PAGERDUTY_URL, payload, accepted={202})


class EmailDestination:
    """Send a plain-text email through an SMTP server."""

    def match(self, url: str) -> int:
        return 10 if urlsplit(url).scheme in {"smtp", "smtps"} else 0

    @staticmethod
    def _settings(url: str) -> dict[str, Any]:
        parts = urlsplit(url)
        # A plus sign belongs to the address (ops+phlo@example.com); it is no space here.
        query = parse_qs(parts.query.replace("+", "%2B"))
        recipients = [
            address.strip()
            for value in query.get("to", [])
            for address in value.split(",")
            if address.strip()
        ]
        user = unquote(parts.username) if parts.username else None
        starttls = query.get("starttls", ["true"])[-1].lower()
        if starttls not in {"true", "false"}:
            raise ValueError("starttls must be true or false")
        return {
            "implicit_tls": parts.scheme == "smtps",
            "host": parts.hostname,
            "port": parts.port or (465 if parts.scheme == "smtps" else 587),
            "user": user,
            "password": unquote(parts.password) if parts.password else None,
            "recipients": recipients,
            "sender": query.get("from", [None])[-1]
            or (user if user and "@" in user else f"phlo@{parts.hostname}"),
            "starttls": starttls == "true",
        }

    def check(self, url: str) -> None:
        settings = self._settings(url)
        if not settings["host"]:
            raise ValueError("an SMTP URL needs a host")
        if not settings["recipients"]:
            raise ValueError("an SMTP URL needs recipients: add ?to=ops@example.com")
        if settings["user"] and not settings["password"]:
            raise ValueError("an SMTP URL with a user needs a password")

    def place(self) -> AlertPlace:
        return AlertPlace(
            "Email",
            (
                AlertField(
                    "to",
                    "Send to",
                    kind="emails",
                    placeholder="you@example.com",
                    help="For several people, put a comma between them.",
                ),
                AlertField("server", "Mail server", placeholder="mail.example.com"),
                AlertField("port", "Port", kind="port", default="587"),
                AlertField("user", "User name", required=False),
                AlertField(
                    "password",
                    "Password",
                    kind="password",
                    required=False,
                    help="Your mail provider’s help pages have these, often under “SMTP”. phlo "
                    "keeps the password with the project’s other secrets.",
                ),
            ),
        )

    def address(self, values: Mapping[str, str]) -> str:
        to = [address.strip() for address in values.get("to", "").split(",") if address.strip()]
        server, port = values.get("server", "").strip(), values.get("port", "").strip()
        user = values.get("user", "").strip()
        if not to or not all(re.fullmatch(r"[^\s@]+@[^\s@]+", address) for address in to):
            raise ValueError("an email needs whole addresses, with commas between them")
        if not re.fullmatch(r"[A-Za-z0-9.-]+", server):
            raise ValueError("the mail server is a name such as mail.example.com")
        if not re.fullmatch(r"[0-9]{1,5}", port) or not 0 < int(port) < 65536:
            raise ValueError("the port is a number up to 65535")
        who = f"{quote(user, safe='')}:{quote(values.get('password', ''), safe='')}@"
        # 465 is the port that is encrypted from the start; the others change over.
        url = (
            f"{'smtps' if port == '465' else 'smtp'}://{who if user else ''}{server}:{port}"
            f"?to={','.join(quote(address, safe='') for address in to)}"
        )
        self.check(url)
        return url

    def send(self, url: str, event: AlertEvent) -> None:
        settings = self._settings(url)
        message = EmailMessage()
        # A subject is one line, and a title can be the text of an error.
        message["Subject"] = " ".join(f"[{event.severity.upper()}] {event.title}".split())
        message["From"] = settings["sender"]
        message["To"] = ", ".join(settings["recipients"])
        message.set_content("\n\n".join(_lines(event)) + f"\n\nphlo alert: {event.kind}\n")
        context = ssl.create_default_context()
        try:
            if settings["implicit_tls"]:
                client: smtplib.SMTP = smtplib.SMTP_SSL(
                    settings["host"], settings["port"], timeout=_TIMEOUT_SECONDS, context=context
                )
            else:
                client = smtplib.SMTP(settings["host"], settings["port"], timeout=_TIMEOUT_SECONDS)
            with client:
                if not settings["implicit_tls"] and settings["starttls"]:
                    client.starttls(context=context)
                if settings["user"]:
                    client.login(settings["user"], settings["password"])
                client.send_message(message)
        except (smtplib.SMTPException, OSError) as exc:
            raise AlertDeliveryError(f"SMTP delivery failed ({type(exc).__name__})") from None
