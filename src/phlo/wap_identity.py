"""Shared helpers for write-audit-publish (WAP) backend identity.

A WAP launch binds to a hash of the backend it was created against, so a
configuration change can block a run but never silently redirect it. The hash
is built from facts the *providers* declare; core never names a backend.

Catalogue providers take part by exposing:

``wap_backend_identity() -> dict``
    Non-secret routing facts. Must include ``"endpoint"``, an HTTP(S) URL.
    A catalogue without this method cannot take part in WAP (fail closed).

``wap_writer_identity(endpoint, resolve) -> dict`` (optional)
    Validate and describe the process writers that share the catalogue (for
    example the ``table_store`` and ``query_engine`` capabilities), using
    ``resolve(capability)``. Raise ``ValueError`` for a writer that cannot be
    proven to route to the same backend. Omit it when the catalogue has no
    process writers to bind.

Writers describe themselves with their own ``wap_backend_identity()`` and, for
query engines, ``wap_catalog_route(catalog)``.
"""

from __future__ import annotations

from urllib.parse import urlsplit


def canonical_endpoint(url: str) -> str:
    """Canonicalise an endpoint without retaining URL credentials or tokens."""
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("WAP requires an HTTP(S) backend endpoint")
    # Query-based routing cannot be distinguished safely from token parameters.
    if parsed.query or parsed.fragment:
        raise ValueError("WAP backend endpoints cannot contain a query or fragment")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    return f"{parsed.scheme.lower()}://{parsed.hostname.lower()}:{port}{parsed.path.rstrip('/')}"
