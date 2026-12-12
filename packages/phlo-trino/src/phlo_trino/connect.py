"""Trino as a ``phlo connect`` endpoint: the SQL way in for BI tools and SQL clients.

What a tool signs in with follows the project's choices:

* no query sign-in (the default): Trino checks nothing, so any tool that reaches
  the port can read and change every table under any user name;
* query sign-in (``query_auth``) with ``connect: {reader: true}``: the read-only
  ``phlo-reader`` identity and its generated password;
* query sign-in alone: the ``admin`` identity, which can change everything.
"""

from __future__ import annotations

from phlo.connect import READER_USER, ConnectContext, ConnectCredential, ConnectEndpoint

SERVICE = "trino"
CONTAINER_PORT = 8080
CATALOG = "iceberg"

_NO_SIGN_IN = (
    "This Trino has no sign-in: any tool that reaches it can read and change every table, "
    "under any user name."
)
_ADMIN = "This is the admin identity: a tool using it can change and drop every table."
_HOW_READER = (
    "For a read-only identity run `phlo connect --reader on`, then "
    "`phlo services init` and `phlo services restart trino`."
)
_HOW_SIGN_IN = (
    "Sign-in is opt-in: `phlo services init --query-auth` (with TLS), then "
    "`phlo connect --reader on` gives tools a read-only identity."
)


class TrinoConnectEndpoint:
    """Describe the project's Trino for tools outside the stack."""

    def describe(self, context: ConnectContext) -> ConnectEndpoint | None:
        if not context.has_service(SERVICE):
            return None
        published = context.published_port(SERVICE, CONTAINER_PORT)
        if published is None:
            return None
        warnings: list[str] = []
        hints: list[str] = []
        if not context.query_auth:
            credential = ConnectCredential(sign_in="none", access="write")
            warnings.append(_NO_SIGN_IN)
            hints.append(_HOW_SIGN_IN)
        elif context.reader:
            credential = ConnectCredential(
                sign_in="password",
                access="read",
                user=READER_USER,
                secret="TRINO_READER_PASSWORD",
            )
        else:
            credential = ConnectCredential(
                sign_in="password", access="write", user="admin", secret="TRINO_ADMIN_PASSWORD"
            )
            warnings.append(_ADMIN)
            hints.append(_HOW_READER)
        scheme = "https" if context.tls else "http"
        return ConnectEndpoint(
            name=SERVICE,
            protocol="trino",
            title="Trino SQL",
            url=f"{scheme}://{context.host}:{published.port}",
            credential=credential,
            host=context.host,
            port=published.port,
            tls=context.tls,
            properties={"catalog": CATALOG},
            ca_file=context.ca_file,
            warnings=tuple(warnings),
            hints=tuple(hints),
        )
