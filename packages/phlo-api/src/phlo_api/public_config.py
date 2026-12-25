"""The project's settings, without what is secret in them, for people who may only look."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from phlo.config.secret_references import REFERENCE
from phlo.exceptions import is_sensitive_key

HIDDEN = "<redacted>"


def public_config(value: Any, *, secret: bool = False, alert: bool = False) -> Any:
    """Copy ``value`` with every secret that is written out in it hidden.

    A reference such as ``${API_KEY}`` stays: it says where the secret is, not
    what it is.
    """
    if isinstance(value, dict):
        return {
            key: public_config(
                item,
                secret=secret or is_sensitive_key(str(key)),
                alert=alert or any(word in str(key).lower() for word in _ALERT_KEYS),
            )
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [public_config(item, secret=secret, alert=alert) for item in value]
    if value is None or isinstance(value, bool):
        return value
    if not isinstance(value, str):
        return HIDDEN if secret else value
    if not REFERENCE.sub("", value):
        return value
    if "://" in value:
        return _public_url(value, only_host=secret or alert)
    return HIDDEN if secret else value


def _public_url(value: str, *, only_host: bool) -> str:
    """Keep an address that is only an address.

    The path of an alert's address, such as a webhook, is itself a secret, and so are a user's password and what comes after ``?``.
    """
    scheme, _, rest = value.partition("://")
    try:
        parts = urlsplit(value)
    except ValueError:
        return f"{scheme}://{HIDDEN}"
    host = rest.split("/", 1)[0].rpartition("@")[2].split("?", 1)[0]
    if only_host or "hook" in value.lower() or scheme.lower() not in _PLAIN_SCHEMES:
        return f"{scheme}://{host if scheme.lower() in _PLAIN_SCHEMES else HIDDEN}"
    query = f"?{HIDDEN}" if parts.query else ""
    return f"{scheme}://{host}{parts.path}{query}"


# What alerts go to is under one of these.
_ALERT_KEYS = ("alert", "hook", "notif")

# In the others the place of the host can hold a key.
_PLAIN_SCHEMES = {
    "http",
    "https",
    "s3",
    "s3a",
    "gs",
    "abfss",
    "file",
    "postgres",
    "postgresql",
    "clickhouse",
    "trino",
    "nessie",
    "sftp",
}
