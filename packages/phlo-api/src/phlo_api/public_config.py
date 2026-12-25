"""The project's settings, without what is secret in them, for people who may only look."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from phlo.config.secret_references import REFERENCE
from phlo.exceptions import is_sensitive_key

HIDDEN = "<redacted>"


def public_config(value: Any, *, secret: bool = False) -> Any:
    """Copy ``value`` with every secret that is written out in it hidden.

    A reference such as ``${API_KEY}`` stays: it says where the secret is, not
    what it is.
    """
    if isinstance(value, dict):
        return {
            key: public_config(item, secret=secret or is_sensitive_key(str(key)))
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [public_config(item, secret=secret) for item in value]
    if not isinstance(value, str) or not REFERENCE.sub("", value):
        return value
    if "://" in value:
        return _public_url(value)
    return HIDDEN if secret else value


def _public_url(value: str) -> str:
    """Keep an address that is only an address.

    The address of an alert, such as ``slack://...`` or a webhook, is itself a
    secret, and so are a user's password and what comes after ``?``.
    """
    scheme, _, rest = value.partition("://")
    try:
        parts = urlsplit(value)
    except ValueError:
        return f"{scheme}://{HIDDEN}"
    host = rest.split("/", 1)[0].rpartition("@")[2].split("?", 1)[0]
    if "hook" in value.lower() or scheme.lower() not in _PLAIN_SCHEMES:
        return f"{scheme}://{host if scheme.lower() in _PLAIN_SCHEMES else HIDDEN}"
    query = f"?{HIDDEN}" if parts.query else ""
    return f"{scheme}://{host}{parts.path}{query}"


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
