"""Rotate Polaris's credentials (``phlo secrets rotate``).

Polaris keeps every principal's secret in its realm, so ``apply`` replaces it
there with the management API's reset endpoint (``ENABLE_CREDENTIAL_RESET``,
on by default), then checks the new secret obtains a token and the old one no
longer does.

* Root (``POLARIS_ROOT_CREDENTIALS``): reset signed in with the old root
  credentials.
* The writer and reader principals (``POLARIS_WRITER_CLIENT_SECRET``,
  ``POLARIS_READER_CLIENT_SECRET``): Polaris made their first secrets, which
  phlo saved in ``.phlo/polaris-principals.json`` for its catalogue clients.
  ``apply`` resets each to the project's generated value, signed in as root,
  and saves it to that file under the same client id, so the clients pick it
  up when the services restart.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

import requests

from phlo_polaris.resource import REQUEST_TIMEOUT_SECONDS
from phlo_polaris.settings import get_settings


def _split(credentials: str) -> tuple[str, str]:
    client_id, separator, client_secret = credentials.partition(":")
    if not client_id or not separator or not client_secret:
        raise ValueError("Polaris root credentials must be client_id:client_secret")
    return client_id, client_secret


def _token(credentials: str) -> str | None:
    response = requests.post(
        get_settings().oauth_token_uri(),
        auth=_split(credentials),
        data={"grant_type": "client_credentials", "scope": "PRINCIPAL_ROLE:ALL"},
        timeout=REQUEST_TIMEOUT_SECONDS,
    )
    if response.status_code != 200:
        return None
    return str(response.json()["access_token"])


def apply_root_credentials(context) -> None:
    """Reset the root principal's credentials from ``context.old`` to ``context.new``."""
    if _token(context.new) is not None:
        return  # already changed: an interrupted run being undone
    token = _token(context.old)
    if token is None:
        raise RuntimeError("Polaris does not accept the current root credentials")
    client_id, client_secret = _split(context.new)
    response = requests.post(
        f"{get_settings().polaris_api_uri()}/api/management/v1/principals/root/reset",
        headers={"Authorization": f"Bearer {token}"},
        json={"clientId": client_id, "clientSecret": client_secret},
        timeout=REQUEST_TIMEOUT_SECONDS,
    )
    if response.status_code != 200:
        raise RuntimeError(
            f"Polaris refused to reset the root credentials (HTTP {response.status_code})"
        )
    verify_root_credentials(context)


def verify_root_credentials(context) -> None:
    """Polaris issues tokens for the new root credentials and not the old ones."""
    if _token(context.new) is None:
        raise RuntimeError("Polaris does not accept the new root credentials")
    if _token(context.old) is not None:
        raise RuntimeError("Polaris still accepts the old root credentials")


# --------------------------------------------------------------- writer and reader

_PRINCIPALS = {
    "POLARIS_WRITER_CLIENT_SECRET": "polaris_writer_client_id",
    "POLARIS_READER_CLIENT_SECRET": "polaris_reader_client_id",
}
_ROOT = "POLARIS_ROOT_CREDENTIALS"


def _principal(context) -> str:
    setting = _PRINCIPALS.get(context.name)
    if setting is None:
        raise ValueError(f"{context.name} is not a Polaris principal secret")
    return str(getattr(get_settings(), setting))


def _saved_path(context) -> Path:
    return Path(context.root) / ".phlo" / "polaris-principals.json"


def _saved(context) -> dict[str, str]:
    path = _saved_path(context)
    if not path.is_file():
        raise RuntimeError(
            f"{path} is missing, so the {_principal(context)} principal's client id is unknown; "
            "run `phlo services start` so Polaris's bootstrap creates it"
        )
    return dict(json.loads(path.read_text(encoding="utf-8")))


def _save(context, saved: dict[str, str]) -> None:
    path = _saved_path(context)
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(json.dumps(saved, indent=2, sort_keys=True))
            stream.flush()
            os.fsync(stream.fileno())
        Path(temporary).chmod(0o600)
        Path(temporary).replace(path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def _root_token(context) -> str:
    """A root token, from whichever root credentials Polaris holds right now.

    Root may be rotated in the same run, before (and, when undoing, after)
    these principals, so try the current value, then the one it replaced.
    """
    from phlo.config.project_secrets import ROTATION_PREVIOUS_PREFIX, read_project_secrets

    stored = read_project_secrets(Path(context.root) / ".phlo")
    candidates = [
        context.values.get(_ROOT),
        stored.get(_ROOT),
        stored.get(ROTATION_PREVIOUS_PREFIX + _ROOT),
    ]
    for credentials in dict.fromkeys(value for value in candidates if value):
        token = _token(credentials)
        if token is not None:
            return token
    raise RuntimeError("Polaris does not accept the project's root credentials")


def apply_principal_secret(context) -> None:
    """Reset the writer or reader principal's secret to ``context.new`` and save it."""
    name = _principal(context)
    saved = _saved(context)
    client_id, separator, current = str(saved.get(name, "")).partition(":")
    if not client_id or not separator or not current:
        raise RuntimeError(f"{_saved_path(context)} holds no credentials for {name}")
    if _token(f"{client_id}:{context.new}") is not None:
        # Already changed (an interrupted run being undone): just save it.
        saved[name] = f"{client_id}:{context.new}"
        _save(context, saved)
        return
    response = requests.post(
        f"{get_settings().polaris_api_uri()}/api/management/v1/principals/{name}/reset",
        headers={"Authorization": f"Bearer {_root_token(context)}"},
        json={"clientId": client_id, "clientSecret": context.new},
        timeout=REQUEST_TIMEOUT_SECONDS,
    )
    if response.status_code != 200:
        raise RuntimeError(
            f"Polaris refused to reset the {name} credentials (HTTP {response.status_code})"
        )
    saved[name] = f"{client_id}:{context.new}"
    _save(context, saved)
    if _token(saved[name]) is None:
        raise RuntimeError(f"Polaris does not accept the new {name} credentials")
    # The secret it replaced may be one Polaris issued, not context.old.
    if _token(f"{client_id}:{current}") is not None:
        raise RuntimeError(f"Polaris still accepts the replaced {name} credentials")


def verify_principal_secret(context) -> None:
    """Polaris issues tokens for the saved new secret and not the old one."""
    name = _principal(context)
    client_id, _, secret = str(_saved(context).get(name, "")).partition(":")
    if secret != context.new:
        raise RuntimeError(f"{_saved_path(context)} does not hold the new {name} secret")
    if _token(f"{client_id}:{context.new}") is None:
        raise RuntimeError(f"Polaris does not accept the new {name} credentials")
    if _token(f"{client_id}:{context.old}") is not None:
        raise RuntimeError(f"Polaris still accepts the old {name} credentials")
