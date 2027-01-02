"""Apply the opt-in TLS overlay that service definitions declare under ``tls:``.

With TLS off nothing here runs and every definition renders exactly as before.
With TLS on, each service that declares a ``tls:`` block gets its overlay merged
over its Compose definition, and a one-shot ``phlo-tls-setup`` service copies the
certificates from ``.phlo/certs`` into a named volume with the owner each service
runs as. Services mount only their own subdirectory (``subpath``), so a service
never sees another service's private key and no key is baked into an image.

A ``tls:`` block has these keys, all optional::

    certificate: true      # this service serves TLS and gets a leaf certificate
    client: true           # this service only needs to trust the CA (``client`` dir)
    owner: "70:70"         # uid:gid the service reads its key as (default 0:0)
    compose: {...}         # overlay merged over ``compose`` (dicts merge; volumes, secrets,
                           # configs and ports append; anything else is replaced)
    files: [{source, dest}]  # replaces bundled files with the same ``dest``
    env_vars: {...}        # extra env_vars metadata
"""

from __future__ import annotations

import copy
import shlex
from collections.abc import Iterable, Mapping
from dataclasses import replace
from typing import Any

from phlo.config.tls import (
    CA_BUNDLE_FILE,
    CONTAINER_CA_BUNDLE,
    CONTAINER_TLS_DIR,
    TLS_CA_FILE_ENV,
    TLS_ENABLED_ENV,
    TRUSTSTORE_FILE,
)
from phlo.plugins.discovery.regulated_support import RegulatedSupport
from phlo.plugins.discovery.services import ServiceDefinition

TLS_SETUP_SERVICE = "phlo-tls-setup"
TLS_VOLUME = "phlo-tls"
CLIENT_DIR = "client"

# Same pinned image the other volume-setup companions use.
SETUP_IMAGE = (
    "alpine:3.25.1@sha256:deacde40308b959536d03736c06b3d40e090189155a25fe244ec5c606cf9dc2e"
)


# Lists the overlay adds to; every other value (command, entrypoint, healthcheck
# test, scalars) is replaced, because appending to an argv would corrupt it.
_APPENDED = frozenset({"volumes", "secrets", "configs", "ports", "depends_on"})


def _merge(base: Any, overlay: Any, key: str = "") -> Any:
    if isinstance(base, dict) and isinstance(overlay, dict):
        merged = dict(base)
        for name, value in overlay.items():
            merged[name] = (
                _merge(merged[name], value, name) if name in merged else copy.deepcopy(value)
            )
        return merged
    if key in _APPENDED and isinstance(base, list) and isinstance(overlay, list):
        return [*base, *(item for item in overlay if item not in base)]
    return copy.deepcopy(overlay)


def tls_mount(subdir: str) -> dict[str, Any]:
    """The read-only mount of one service's certificate directory."""
    return {
        "type": "volume",
        "source": TLS_VOLUME,
        "target": CONTAINER_TLS_DIR,
        "read_only": True,
        "volume": {"subpath": subdir},
    }


def client_environment() -> dict[str, str]:
    """Environment that makes common clients trust the CA (public roots stay trusted)."""
    return {
        TLS_ENABLED_ENV: "true",
        TLS_CA_FILE_ENV: CONTAINER_CA_BUNDLE,
        "SSL_CERT_FILE": CONTAINER_CA_BUNDLE,
        "REQUESTS_CA_BUNDLE": CONTAINER_CA_BUNDLE,
        "AWS_CA_BUNDLE": CONTAINER_CA_BUNDLE,
        "CURL_CA_BUNDLE": CONTAINER_CA_BUNDLE,
        "PGSSLROOTCERT": CONTAINER_CA_BUNDLE,
        "PGSSLMODE": "verify-full",
    }


def _owner(service: ServiceDefinition) -> str:
    owner = str(service.tls.get("owner", "0:0"))
    uid, _, gid = owner.partition(":")
    if not (uid.isdigit() and (gid or "0").isdigit()):
        raise ValueError(f"{service.name}: tls.owner must be uid:gid")
    return f"{uid}:{gid or '0'}"


def tls_services(services: Iterable[ServiceDefinition]) -> list[str]:
    """Names of the services that serve TLS and need a leaf certificate."""
    return sorted(s.name for s in services if s.tls.get("certificate"))


def _setup_script(services: list[ServiceDefinition]) -> str:
    trust = f"/src/ca.crt /src/{CA_BUNDLE_FILE} /src/{TRUSTSTORE_FILE}"
    lines = [
        "set -eu",
        "umask 077",
        f"mkdir -p /out/{CLIENT_DIR}",
        f"cp -f {trust} /out/{CLIENT_DIR}/",
        f"chmod 0755 /out /out/{CLIENT_DIR}",
        f"chmod 0444 /out/{CLIENT_DIR}/*",
    ]
    for service in sorted(services, key=lambda s: s.name):
        if not service.tls.get("certificate"):
            continue
        name = shlex.quote(service.name)
        owner = _owner(service)
        out = f"/out/{service.name}"
        lines += [
            f"mkdir -p {out}",
            f"cp -f {trust} {out}/",
            f"cp -f /src/{name}/server.crt /src/{name}/server.key {out}/",
            # The same material under the names each server expects.
            f"cp -f {out}/server.crt {out}/public.crt",
            f"cp -f {out}/server.key {out}/private.key",
            f"cat {out}/server.key {out}/server.crt > {out}/server.pem",
            f"mkdir -p {out}/CAs && cp -f /src/ca.crt {out}/CAs/ca.crt",
            f"chown -R {owner} {out}",
            f"chmod 0755 {out} {out}/CAs",
            f"chmod 0444 {out}/*.crt {out}/{TRUSTSTORE_FILE} {out}/CAs/ca.crt",
            f"chmod 0400 {out}/server.key {out}/private.key {out}/server.pem",
        ]
    lines.append("echo 'TLS certificates installed'")
    return "\n".join(lines)


def _setup_definition(services: list[ServiceDefinition]) -> ServiceDefinition:
    return ServiceDefinition(
        name=TLS_SETUP_SERVICE,
        description="Install the generated TLS certificates for the stack",
        category="core",
        default=False,
        image=SETUP_IMAGE,
        regulated=RegulatedSupport(
            supported=True,
            because="It copies the stack's certificates once, and then stops. Nothing reaches it.",
        ),
        compose={
            "restart": "no",
            "user": "0:0",
            "entrypoint": ["/bin/sh", "-c", _setup_script(services)],
            "volumes": ["./certs:/src:ro", f"{TLS_VOLUME}:/out"],
        },
    )


def _overlay(service: ServiceDefinition) -> ServiceDefinition:
    tls = service.tls
    compose = copy.deepcopy(service.compose)
    if tls.get("certificate"):
        # A server mounts its own directory: certificate, key, CA and truststore.
        compose = _merge(compose, {"volumes": [tls_mount(service.name)]})
    elif tls.get("client"):
        compose = _merge(compose, {"volumes": [tls_mount(CLIENT_DIR)]})
        compose = _merge(compose, {"environment": client_environment()})
    if tls.get("compose"):
        compose = _merge(compose, tls["compose"])
    files = list(service.files or [])
    for override in tls.get("files", []):
        files = [item for item in files if item["dest"] != override["dest"]]
        files.append(dict(override))
    env_vars = _merge(service.env_vars, tls.get("env_vars", {}))
    # Connection strings a service reads from a file (``secret_env``) carry
    # their TLS options too, such as a Postgres URL's sslmode.
    secret_env = _merge(service.secret_env, tls.get("secret_env", {}))
    return replace(
        service,
        compose=compose,
        files=files,
        env_vars=env_vars,
        secret_env=secret_env,
        depends_on=[*service.depends_on, TLS_SETUP_SERVICE]
        if tls.get("certificate") or tls.get("client")
        else service.depends_on,
    )


def apply_tls(
    services: list[ServiceDefinition], enabled: bool | Mapping[str, Any]
) -> list[ServiceDefinition]:
    """Return ``services`` with the TLS overlay applied, or unchanged when TLS is off."""
    if not enabled or not any(s.tls for s in services):
        return services
    overlaid = [_overlay(service) for service in services]
    return [*overlaid, _setup_definition(overlaid)]
