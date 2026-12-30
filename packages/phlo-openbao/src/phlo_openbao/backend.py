"""Keep a phlo project's secrets in an OpenBao KV version 2 secrets engine.

OpenBao speaks the HashiCorp Vault HTTP API, so the same backend works against
Vault. The whole set of secrets is one KV entry: every write is one new
version, and phlo writes with check-and-set so two machines cannot silently
overwrite each other. Backups record the version; a restore writes that
version's values back as the newest one.

Settings (the ``secrets:`` block of phlo.yaml, beside ``provider: openbao``):

``address``
    The server URL, such as ``https://bao.example.com:8200``. Default:
    ``BAO_ADDR`` or ``VAULT_ADDR``; one of them is required.
``mount``
    The KV v2 mount. Default ``secret``.
``path``
    The entry under the mount. Default ``phlo/<project name>``.
``namespace``
    An OpenBao/Vault namespace, when the server uses them.
``auth``
    ``token`` (default) or ``approle``.
``role_id``, ``approle_mount``
    For ``auth: approle``: the role id (or ``BAO_ROLE_ID``) and the auth mount
    (default ``approle``). The secret id comes from ``BAO_SECRET_ID`` or the
    file named by ``secret_id_file``, never from phlo.yaml.
``token_file``
    For ``auth: token``: a file holding the token, used when ``BAO_TOKEN`` and
    ``VAULT_TOKEN`` are unset. Default ``~/.vault-token``, where ``bao login``
    and ``vault login`` keep it.
``ca_cert``
    A CA bundle that signs the server's certificate. Default ``BAO_CACERT`` or
    ``VAULT_CACERT``, else the system trust store.

There is no default credential: without a token or an AppRole secret id phlo
stops and says where it looked.
"""

from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

import httpx
from phlo.capabilities.secrets import (
    SecretBackendContext,
    SecretBackendError,
    SecretBackendUnavailableError,
)
from phlo.capabilities.specs import SecretBackendSpec
from phlo.capabilities.support import CapabilitySupport

if TYPE_CHECKING:
    from collections.abc import Mapping

NAME = "openbao"
_SETTINGS = frozenset(
    {
        "address",
        "mount",
        "path",
        "namespace",
        "auth",
        "role_id",
        "approle_mount",
        "secret_id_file",
        "token_file",
        "ca_cert",
    }
)
# Credentials belong in the environment or a file outside the project, never in
# phlo.yaml, which is committed.
_REFUSED = frozenset({"token", "secret_id", "password"})
_TIMEOUT = httpx.Timeout(10.0)


# The variables the bao and vault commands read, so a signed-in shell just works.
def _environment() -> dict[str, str | None]:
    return {
        "BAO_ADDR": os.environ.get("BAO_ADDR"),
        "VAULT_ADDR": os.environ.get("VAULT_ADDR"),
        "BAO_TOKEN": os.environ.get("BAO_TOKEN"),
        "VAULT_TOKEN": os.environ.get("VAULT_TOKEN"),
        "BAO_ROLE_ID": os.environ.get("BAO_ROLE_ID"),
        "VAULT_ROLE_ID": os.environ.get("VAULT_ROLE_ID"),
        "BAO_SECRET_ID": os.environ.get("BAO_SECRET_ID"),
        "VAULT_SECRET_ID": os.environ.get("VAULT_SECRET_ID"),
        "BAO_CACERT": os.environ.get("BAO_CACERT"),
        "VAULT_CACERT": os.environ.get("VAULT_CACERT"),
    }


def _env(*names: str) -> str | None:
    environment = _environment()
    for name in names:
        value = (environment.get(name) or "").strip()
        if value:
            return value
    return None


def _segment_path(value: str) -> str:
    return "/".join(quote(part, safe="") for part in value.strip("/").split("/") if part)


class OpenBaoSecretBackend:
    """The ``openbao`` secret backend (see the module docstring for its settings)."""

    def __init__(self, transport: httpx.BaseTransport | None = None) -> None:
        self._transport = transport
        self._tokens: dict[tuple[str, ...], str] = {}
        self._lock = threading.Lock()
        # The version each entry had when this process last read or wrote it.
        self._seen: dict[str, int] = {}

    # -- settings -----------------------------------------------------------

    def validate(self, context: SecretBackendContext) -> None:
        settings = dict(context.settings)
        refused = sorted(set(settings) & _REFUSED)
        if refused:
            raise SecretBackendError(
                f"secrets.{refused[0]} must not be in phlo.yaml, which is committed. Give the "
                "token as BAO_TOKEN (or `bao login`), or the AppRole secret id as BAO_SECRET_ID "
                "or secrets.secret_id_file."
            )
        unknown = sorted(set(settings) - _SETTINGS)
        if unknown:
            raise SecretBackendError(
                f"secrets.{unknown[0]} is not an openbao setting "
                f"(known: {', '.join(sorted(_SETTINGS))})"
            )
        for key, value in settings.items():
            if not isinstance(value, str) or not value.strip():
                raise SecretBackendError(f"secrets.{key} must be a non-empty string")
        address = self._address(context)
        if not address.startswith(("http://", "https://")):
            raise SecretBackendError(f"secrets.address must be an http(s) URL, not {address!r}")
        auth = settings.get("auth", "token")
        if auth not in {"token", "approle"}:
            raise SecretBackendError(f"secrets.auth must be token or approle, not {auth!r}")
        if not self._path(context):
            raise SecretBackendError("secrets.path is empty")

    def _address(self, context: SecretBackendContext) -> str:
        address = context.settings.get("address") or _env("BAO_ADDR", "VAULT_ADDR")
        if not address:
            raise SecretBackendError(
                "OpenBao has no address: set secrets.address in phlo.yaml "
                "(or BAO_ADDR in the environment)."
            )
        return str(address).rstrip("/")

    def _mount(self, context: SecretBackendContext) -> str:
        return _segment_path(str(context.settings.get("mount") or "secret"))

    def _path(self, context: SecretBackendContext) -> str:
        return _segment_path(str(context.settings.get("path") or f"phlo/{context.project_name}"))

    def describe(self, context: SecretBackendContext) -> str:
        namespace = context.settings.get("namespace")
        where = f"{self._mount(context)}/{self._path(context)}"
        prefix = f"namespace {namespace}, " if namespace else ""
        return f"OpenBao at {self._address(context)} ({prefix}KV v2 {where})"

    # -- HTTP ----------------------------------------------------------------

    def _client(self, context: SecretBackendContext) -> httpx.Client:
        ca_cert = context.settings.get("ca_cert") or _env("BAO_CACERT", "VAULT_CACERT")
        verify: Any = True
        if ca_cert:
            path = Path(str(ca_cert)).expanduser()
            if not path.is_absolute():
                path = context.project_root / path
            if not path.is_file():
                raise SecretBackendError(f"OpenBao CA bundle {path} does not exist")
            import ssl

            verify = ssl.create_default_context(cafile=str(path))
        headers = {}
        namespace = context.settings.get("namespace")
        if namespace:
            headers["X-Vault-Namespace"] = str(namespace)
        return httpx.Client(
            base_url=self._address(context),
            headers=headers,
            timeout=_TIMEOUT,
            verify=verify,
            transport=self._transport,
            trust_env=True,
        )

    def _request(
        self,
        context: SecretBackendContext,
        method: str,
        url: str,
        *,
        token: str | None = None,
        json: Any = None,
        params: Mapping[str, str] | None = None,
    ) -> httpx.Response:
        headers = {"X-Vault-Token": token} if token else {}
        try:
            with self._client(context) as client:
                return client.request(method, url, headers=headers, json=json, params=params)
        except httpx.HTTPError as exc:
            raise SecretBackendError(
                f"cannot reach OpenBao at {self._address(context)}: {type(exc).__name__}: {exc}"
            ) from exc

    @staticmethod
    def _errors(response: httpx.Response) -> str:
        try:
            errors = response.json().get("errors") or []
        except ValueError:
            errors = []
        # OpenBao wraps errors as "1 error occurred:\n\t* permission denied\n\n".
        text = "; ".join(" ".join(str(error).split()) for error in errors if error)
        return text.replace("1 error occurred: * ", "") or f"HTTP {response.status_code}"

    # -- authentication ------------------------------------------------------

    def _token(self, context: SecretBackendContext) -> str:
        auth = context.settings.get("auth", "token")
        if auth == "approle":
            return self._approle_token(context)
        token = _env("BAO_TOKEN", "VAULT_TOKEN")
        if token:
            return token
        token_file = Path(str(context.settings.get("token_file") or "~/.vault-token")).expanduser()
        try:
            token = token_file.read_text(encoding="utf-8").strip()
        except OSError:
            token = ""
        if token:
            return token
        raise SecretBackendUnavailableError(
            f"no OpenBao token on this machine: set BAO_TOKEN, or sign in with `bao login` "
            f"(which writes {token_file}), to reach {self.describe(context)}."
        )

    def _approle_token(self, context: SecretBackendContext) -> str:
        role_id = context.settings.get("role_id") or _env("BAO_ROLE_ID", "VAULT_ROLE_ID")
        secret_id = _env("BAO_SECRET_ID", "VAULT_SECRET_ID")
        secret_file = context.settings.get("secret_id_file")
        if not secret_id and secret_file:
            path = Path(str(secret_file)).expanduser()
            try:
                secret_id = path.read_text(encoding="utf-8").strip()
            except OSError as exc:
                raise SecretBackendUnavailableError(
                    f"cannot read the AppRole secret id from {path}: {exc.strerror}"
                ) from exc
        if not role_id or not secret_id:
            missing = (
                "role id (secrets.role_id or BAO_ROLE_ID)"
                if not role_id
                else ("secret id (BAO_SECRET_ID or secrets.secret_id_file)")
            )
            raise SecretBackendUnavailableError(
                f"OpenBao AppRole sign-in needs a {missing} to reach {self.describe(context)}."
            )
        mount = _segment_path(str(context.settings.get("approle_mount") or "approle"))
        key = (self._address(context), str(context.settings.get("namespace")), mount, role_id)
        with self._lock:
            if key in self._tokens:
                return self._tokens[key]
        response = self._request(
            context,
            "POST",
            f"/v1/auth/{mount}/login",
            json={"role_id": role_id, "secret_id": secret_id},
        )
        if response.status_code != 200:
            raise SecretBackendUnavailableError(
                f"OpenBao refused the AppRole sign-in at auth/{mount}: {self._errors(response)}"
            )
        token = str(response.json()["auth"]["client_token"])
        with self._lock:
            self._tokens[key] = token
        return token

    def _call(
        self,
        context: SecretBackendContext,
        method: str,
        url: str,
        *,
        json: Any = None,
        params: Mapping[str, str] | None = None,
    ) -> httpx.Response:
        response = self._request(
            context, method, url, token=self._token(context), json=json, params=params
        )
        if response.status_code in (401, 403):
            with self._lock:
                self._tokens.clear()
            raise SecretBackendUnavailableError(
                f"OpenBao refused the request ({self._errors(response)}). The token needs "
                f"read, create and update on {self._mount(context)}/data/{self._path(context)}; "
                "sign in again if it has expired."
            )
        return response

    # -- KV v2 ---------------------------------------------------------------

    def _data_url(self, context: SecretBackendContext) -> str:
        return f"/v1/{self._mount(context)}/data/{self._path(context)}"

    def _check_kv2(self, context: SecretBackendContext) -> None:
        """Refuse a KV version 1 mount, where the v2 URLs would write somewhere else."""
        response = self._request(
            context,
            "GET",
            f"/v1/sys/internal/ui/mounts/{self._mount(context)}",
            token=self._token(context),
        )
        if response.status_code != 200:
            return  # not allowed to look: the data requests will fail clearly instead
        data = response.json().get("data") or {}
        if data.get("type") == "kv" and str((data.get("options") or {}).get("version")) != "2":
            raise SecretBackendError(
                f"{self._mount(context)} is a KV version 1 mount; phlo needs KV version 2 "
                f"(`bao secrets enable -path={self._mount(context)} kv-v2`)."
            )

    def _latest(self, context: SecretBackendContext) -> tuple[int, dict[str, str]]:
        """The newest version number (0 when none) and its values (empty when deleted)."""
        self._check_kv2(context)
        response = self._call(context, "GET", self._data_url(context))
        if response.status_code == 404:
            body = self._json(response)
            metadata = ((body.get("data") or {}).get("metadata")) or {}
            return int(metadata.get("version") or 0), {}
        if response.status_code != 200:
            raise SecretBackendError(
                f"OpenBao could not read {self.describe(context)}: {self._errors(response)}"
            )
        data = self._json(response).get("data") or {}
        version = int((data.get("metadata") or {}).get("version") or 0)
        return version, {str(k): str(v) for k, v in (data.get("data") or {}).items()}

    def _overwritten(self, context: SecretBackendContext) -> SecretBackendError:
        return SecretBackendError(
            f"{self.describe(context)} changed while phlo was writing it (another machine "
            "or person wrote a new version). Nothing was overwritten; run the command again."
        )

    @staticmethod
    def _json(response: httpx.Response) -> dict[str, Any]:
        try:
            body = response.json()
        except ValueError:
            return {}
        return body if isinstance(body, dict) else {}

    def read(self, context: SecretBackendContext) -> dict[str, str]:
        version, values = self._latest(context)
        self._seen[self._data_url(context)] = version
        return values

    def write(self, context: SecretBackendContext, values: Mapping[str, str]) -> None:
        version, current = self._latest(context)
        wanted = {str(k): str(v) for k, v in values.items()}
        if version and current == wanted:
            self._seen[self._data_url(context)] = version
            return
        # What is written was worked out from the version read, not from the newest one.
        if self._seen.get(self._data_url(context), version) != version:
            raise self._overwritten(context)
        response = self._call(
            context,
            "POST",
            self._data_url(context),
            json={"data": wanted, "options": {"cas": version}},
        )
        if response.status_code in (200, 204):
            self._seen[self._data_url(context)] = version + 1
            return
        errors = self._errors(response)
        if "check-and-set" in errors:
            raise self._overwritten(context)
        raise SecretBackendError(f"OpenBao could not write {self.describe(context)}: {errors}")

    def revision(self, context: SecretBackendContext) -> str | None:
        version, _ = self._latest(context)
        return str(version) if version else None

    def read_revision(self, context: SecretBackendContext, revision: str) -> dict[str, str]:
        if not str(revision).isdigit():
            raise SecretBackendError(f"{revision!r} is not an OpenBao KV version")
        self._check_kv2(context)
        response = self._call(
            context, "GET", self._data_url(context), params={"version": str(revision)}
        )
        data = self._json(response).get("data") or {}
        values = data.get("data")
        if response.status_code != 200 or values is None:
            raise SecretBackendError(
                f"{self.describe(context)} no longer has version {revision} (deleted, destroyed "
                "or beyond the mount's max_versions)."
            )
        return {str(k): str(v) for k, v in values.items()}


def secret_backend_spec() -> SecretBackendSpec:
    """The ``phlo.secret_backends`` entry point: the backend ``secrets.provider: openbao`` selects."""
    return SecretBackendSpec(
        name=NAME,
        provider=OpenBaoSecretBackend(),
        metadata={"package": "phlo-openbao", "compatible": ["OpenBao", "HashiCorp Vault"]},
        support=CapabilitySupport(),
    )
