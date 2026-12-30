"""Opt-in TLS for traffic inside the generated stack: runtime settings.

TLS is off unless ``phlo.yaml`` sets ``tls: {enabled: true}`` (``phlo services
init --tls`` records it). Generation turns that into ``PHLO_TLS_ENABLED=true``
in the project environment and gives every client container the CA at
``PHLO_TLS_CA_FILE``. Clients read the answer here to pick ``https`` and
certificate verification; nothing in this module generates certificates (see
``phlo.cli.infrastructure.tls_certs``).
"""

from __future__ import annotations

import contextlib
import ssl
from typing import TYPE_CHECKING

from phlo.config.env import load_project_env, resolve_project_root

if TYPE_CHECKING:
    from collections.abc import Mapping

TLS_ENABLED_ENV = "PHLO_TLS_ENABLED"
TLS_CA_FILE_ENV = "PHLO_TLS_CA_FILE"

# Where the CA is mounted in generated containers, and the Java truststore
# password. The truststore holds only the public CA certificate.
CONTAINER_TLS_DIR = "/etc/phlo/tls"
CA_BUNDLE_FILE = "ca-bundle.crt"
CONTAINER_CA_BUNDLE = f"{CONTAINER_TLS_DIR}/{CA_BUNDLE_FILE}"
TRUSTSTORE_FILE = "truststore.p12"
TRUSTSTORE_PASSWORD = "changeit"  # public CA only; not a secret

_TRUE = {"1", "true", "yes", "on"}


def project_tls_enabled(config: Mapping[str, object] | None) -> bool:
    """Return whether a loaded ``phlo.yaml`` mapping turns TLS on."""
    block: object = (config or {}).get("tls")
    if isinstance(block, bool):
        return block
    if isinstance(block, dict):
        return dict(block).get("enabled") is True
    return False


def tls_enabled(env: Mapping[str, str] | None = None) -> bool:
    """Return whether the project (or the given environment) runs with TLS on."""
    values = env if env is not None else load_project_env()
    return str(values.get(TLS_ENABLED_ENV, "")).strip().lower() in _TRUE


def http_scheme(env: Mapping[str, str] | None = None) -> str:
    """Return ``https`` when TLS is on, otherwise ``http``."""
    return "https" if tls_enabled(env) else "http"


def ca_file(env: Mapping[str, str] | None = None) -> str | None:
    """Return the CA file clients verify against, or ``None`` when TLS is off.

    Inside a generated container this is ``PHLO_TLS_CA_FILE``; on the host it is
    ``.phlo/certs/ca.crt`` of the project.
    """
    values = env if env is not None else load_project_env()
    if not tls_enabled(values):
        return None
    configured = str(values.get(TLS_CA_FILE_ENV, "")).strip()
    if configured:
        return configured
    return str(resolve_project_root() / ".phlo" / "certs" / "ca.crt")


def verify_arg(env: Mapping[str, str] | None = None) -> str | bool:
    """Return the ``verify=`` value for ``requests``/``httpx`` style clients."""
    return ca_file(env) or True


def postgres_ssl_params(env: Mapping[str, str] | None = None) -> dict[str, str]:
    """libpq connection parameters that verify the server with the stack CA."""
    path = ca_file(env)
    return {"sslmode": "verify-full", "sslrootcert": path} if path else {}


def ssl_context(env: Mapping[str, str] | None = None) -> ssl.SSLContext | None:
    """A client SSL context that also trusts the stack CA, or ``None`` when TLS is off.

    For ``urllib`` callers: ``urlopen(request, context=ssl_context())``.
    """
    path = ca_file(env)
    if path is None:
        return None
    context = ssl.create_default_context()
    # Without the CA the handshake fails with a clear verification error.
    with contextlib.suppress(OSError):
        context.load_verify_locations(cafile=path)
    return context
