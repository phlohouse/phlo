"""One place to read and write a project's generated secrets.

A project keeps its secrets in one of two forms:

* Encrypted (the default for new projects): ``.phlo/secrets.sops.env``, a
  SOPS dotenv file encrypted to one or more age recipients. It is safe to
  commit; the age key that opens it stays outside the project (see
  :mod:`phlo.config.age_keys`). phlo decrypts it in memory when it needs a
  value and never writes the plaintext to disk.
* Plaintext: ``.phlo/secrets/.env``, mode 0600 and ignored by Git. Projects
  created before encryption keep this form until ``phlo secrets encrypt``.

Both at once is refused: phlo cannot tell which one is current.

Inside a phlo container the secrets arrive as a file Compose mounts at
``/run/secrets/phlo-project-secrets.env``; code there reads that instead of
decrypting, because the age key never enters a container.
"""

from __future__ import annotations

import hashlib
import os
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Literal

from phlo.config import age_keys, sops_dotenv
from phlo.config.layout import env_secrets_path, project_env_paths

ENCRYPTED_SECRETS_FILE = "secrets.sops.env"
# Where Compose mounts the project's secrets inside services that run
# project code; phlo.plugins.compose.secret_env exports them into the process.
RUNTIME_SECRETS_PATH = Path("/run/secrets/phlo-project-secrets.env")

SecretsForm = Literal["encrypted", "plaintext", "absent"]


class ProjectSecretsError(RuntimeError):
    """The project's secrets cannot be read or written as asked."""


class SecretsUnavailableError(ProjectSecretsError):
    """The project's secrets are encrypted and no available age key opens them."""


_cache: dict[tuple[str, int, int, str], dict[str, str]] = {}


def encrypted_secrets_path(phlo_dir: Path) -> Path:
    """The encrypted secrets file of the project whose state lives in ``phlo_dir``."""
    return phlo_dir / ENCRYPTED_SECRETS_FILE


def plaintext_secrets_path(phlo_dir: Path) -> Path:
    """The plaintext secrets file for the project's layout."""
    return env_secrets_path(phlo_dir)


def _relative(phlo_dir: Path, path: Path) -> str:
    try:
        return path.relative_to(phlo_dir.parent).as_posix()
    except ValueError:
        return str(path)


def secrets_form(phlo_dir: Path) -> SecretsForm:
    """Which form the project's secrets take; refuses a project that has both."""
    encrypted = encrypted_secrets_path(phlo_dir).is_file()
    plaintext = plaintext_secrets_path(phlo_dir).is_file()
    if encrypted and plaintext:
        raise ProjectSecretsError(
            f"{_relative(phlo_dir, plaintext_secrets_path(phlo_dir))} and "
            f"{_relative(phlo_dir, encrypted_secrets_path(phlo_dir))} both exist, so phlo "
            "cannot tell which secrets are current. Run `phlo secrets encrypt` to fold the "
            "plaintext file into the encrypted one, or remove the file you do not want."
        )
    if encrypted:
        return "encrypted"
    if plaintext:
        return "plaintext"
    return "absent"


def parse_dotenv(text: str, *, strip_quotes: bool = True) -> dict[str, str]:
    """Parse dotenv text the way phlo's env files are parsed."""
    values: dict[str, str] = {}
    for line in text.splitlines():
        trimmed = line.strip()
        if not trimmed or trimmed.startswith("#") or "=" not in trimmed:
            continue
        key, value = trimmed.split("=", 1)
        key = key.strip()
        if strip_quotes:
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
                value = value[1:-1]
        if key:
            values[key] = value
    return values


def render_dotenv(values: Mapping[str, str]) -> str:
    """Render values as ``NAME=value`` lines; a value may not contain a newline."""
    lines = []
    for key, value in values.items():
        text = "" if value is None else str(value)
        if "\n" in text or "\r" in text:
            raise ProjectSecretsError(f"{key} contains a newline, which a dotenv file cannot hold")
        lines.append(f"{key}={text}")
    return "\n".join(lines) + ("\n" if lines else "")


def _identities() -> list[str]:
    try:
        return age_keys.load_identities()
    except OSError as exc:
        raise SecretsUnavailableError(str(exc)) from exc


def _decrypt(path: Path, phlo_dir: Path) -> dict[str, str]:
    stat = path.stat()
    identities = _identities()
    fingerprint = hashlib.sha256("\n".join(identities).encode()).hexdigest()
    cache_key = (str(path.resolve()), stat.st_mtime_ns, stat.st_size, fingerprint)
    if cache_key in _cache:
        return dict(_cache[cache_key])
    text = path.read_text(encoding="utf-8")
    try:
        document = sops_dotenv.parse(text)
    except sops_dotenv.SopsFormatError as exc:
        raise ProjectSecretsError(f"{_relative(phlo_dir, path)}: {exc}") from exc
    if not identities:
        raise SecretsUnavailableError(_no_key_message(phlo_dir, path, document.recipients))
    try:
        key = sops_dotenv.data_key(document, identities)
        values = sops_dotenv.decrypt_document(document, key)
    except sops_dotenv.SopsDecryptError as exc:
        raise SecretsUnavailableError(
            _no_key_message(phlo_dir, path, document.recipients, detail=str(exc))
        ) from exc
    except sops_dotenv.SopsFormatError as exc:
        raise ProjectSecretsError(f"{_relative(phlo_dir, path)}: {exc}") from exc
    _cache.clear()
    _cache[cache_key] = dict(values)
    return values


def _no_key_message(
    phlo_dir: Path, path: Path, recipients: Sequence[str], *, detail: str = ""
) -> str:
    message = (
        f"This project's secrets are encrypted in {_relative(phlo_dir, path)} and no age key "
        "on this machine opens them. Copy the project's age key (an AGE-SECRET-KEY-1... line) "
        f"into {age_keys.key_file()}, or point SOPS_AGE_KEY_FILE at a file that holds it. "
        f"The file is encrypted to: {', '.join(recipients) or 'no age recipients'}."
    )
    return f"{message} ({detail})" if detail else message


def read_project_secrets(phlo_dir: Path, *, strip_quotes: bool = True) -> dict[str, str]:
    """Return the project's secrets, decrypting them when they are encrypted.

    Raises :class:`SecretsUnavailableError` when they are encrypted and no age
    key opens them, rather than carrying on without credentials.
    """
    form = secrets_form(phlo_dir)
    if form == "absent":
        return {}
    if form == "plaintext":
        return parse_dotenv(
            plaintext_secrets_path(phlo_dir).read_text(encoding="utf-8"),
            strip_quotes=strip_quotes,
        )
    if RUNTIME_SECRETS_PATH.is_file() and not _identities():
        # Inside a phlo container: Compose delivered the decrypted values.
        return parse_dotenv(RUNTIME_SECRETS_PATH.read_text(encoding="utf-8"))
    return _decrypt(encrypted_secrets_path(phlo_dir), phlo_dir)


def project_env_layers(
    phlo_dir: Path, *, strip_quotes: bool = False
) -> list[tuple[Path, dict[str, str]]]:
    """Each environment layer and its values, in precedence order (later wins).

    The secrets layer comes from :func:`read_project_secrets`, so callers see
    the same values whether the secrets are encrypted or not.
    """
    secrets_path = plaintext_secrets_path(phlo_dir)
    layers: list[tuple[Path, dict[str, str]]] = []
    for path in project_env_paths(phlo_dir):
        if path == secrets_path and secrets_form(phlo_dir) == "encrypted":
            layers.append((encrypted_secrets_path(phlo_dir), read_project_secrets(phlo_dir)))
            continue
        if path.is_file():
            try:
                text = path.read_text(encoding="utf-8")
            except OSError:
                continue
            layers.append((path, parse_dotenv(text, strip_quotes=strip_quotes)))
    return layers


def project_env_values(phlo_dir: Path, *, strip_quotes: bool = False) -> dict[str, str]:
    """All environment layers merged, later layers winning."""
    merged: dict[str, str] = {}
    for _, values in project_env_layers(phlo_dir, strip_quotes=strip_quotes):
        merged.update(values)
    return merged


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    tmp = Path(tmp_name)
    try:
        if os.name == "posix":
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        tmp.replace(path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _open_previous(
    phlo_dir: Path,
) -> tuple[sops_dotenv.SopsDotenv | None, bytes | None, dict[str, str] | None]:
    """The current encrypted file, its data key and its values, if it exists."""
    path = encrypted_secrets_path(phlo_dir)
    if not path.is_file():
        return None, None, None
    try:
        previous = sops_dotenv.parse(path.read_text(encoding="utf-8"))
        key = sops_dotenv.data_key(previous, _identities())
        return previous, key, sops_dotenv.decrypt_document(previous, key)
    except sops_dotenv.SopsDecryptError as exc:
        raise SecretsUnavailableError(
            _no_key_message(phlo_dir, path, previous.recipients, detail=str(exc))
        ) from exc
    except sops_dotenv.SopsFormatError as exc:
        raise ProjectSecretsError(f"{_relative(phlo_dir, path)}: {exc}") from exc


def _write_encrypted(
    phlo_dir: Path,
    values: Mapping[str, str],
    *,
    recipients: Sequence[str] | None = None,
    rotate: bool = False,
) -> Path:
    path = encrypted_secrets_path(phlo_dir)
    previous, old_key, previous_values = _open_previous(phlo_dir)
    # Rotating draws a new data key; the old one still re-encrypts the comments.
    key = None if rotate else old_key
    if recipients is not None:
        targets = list(recipients)
    else:
        targets = previous.recipients if previous else []
    if not targets:
        identity, _ = age_keys.ensure_identity()
        targets = [age_keys.public_key(identity)]
    unchanged = (
        previous is not None
        and previous_values is not None
        and list(previous_values.items()) == [(k, str(v)) for k, v in values.items()]
        and previous.recipients == targets
    )
    if unchanged:
        return path  # keep the committed file byte for byte
    try:
        content = sops_dotenv.encrypt(
            values,
            targets,
            key=key,
            previous=previous,
            previous_values=previous_values,
            previous_key=old_key,
        )
    except ValueError as exc:
        raise ProjectSecretsError(str(exc)) from exc
    _atomic_write(path, content)
    _cache.clear()
    return path


def write_project_secrets(
    phlo_dir: Path, values: Mapping[str, str], *, encrypt: bool = True, rotate_key: bool = False
) -> Path:
    """Replace the project's secrets with ``values`` in their current form.

    A project without secrets yet gets the encrypted form unless ``encrypt``
    is false; the age key is created when this machine has none. ``rotate_key``
    encrypts under a new data key.
    """
    form = secrets_form(phlo_dir)
    if form == "encrypted" or (form == "absent" and encrypt):
        return _write_encrypted(phlo_dir, values, rotate=rotate_key)
    path = plaintext_secrets_path(phlo_dir)
    _atomic_write(path, render_dotenv(values))
    return path


def update_project_secrets(
    phlo_dir: Path, changes: Mapping[str, str | None], *, rotate_key: bool = False
) -> Path:
    """Set (or, for ``None``, remove) individual secrets, keeping the rest."""
    values = read_project_secrets(phlo_dir)
    for key, value in changes.items():
        if value is None:
            values.pop(key, None)
        else:
            values[key] = value
    return write_project_secrets(phlo_dir, values, rotate_key=rotate_key)


# `phlo secrets rotate` keeps each old value under this prefix until it finishes,
# so an interrupted rotation can be undone. Services never receive them.
ROTATION_PREVIOUS_PREFIX = "PHLO_ROTATION_PREVIOUS__"


def service_secrets(values: Mapping[str, str]) -> dict[str, str]:
    """The secrets services receive: ``values`` without a rotation's old values."""
    return {
        key: value for key, value in values.items() if not key.startswith(ROTATION_PREVIOUS_PREFIX)
    }


def encrypt_project_secrets(phlo_dir: Path, recipients: Sequence[str] = ()) -> Path:
    """Move plaintext secrets into the encrypted file and delete the plaintext."""
    plaintext = plaintext_secrets_path(phlo_dir)
    encrypted = encrypted_secrets_path(phlo_dir)
    if plaintext.parent == phlo_dir:
        raise ProjectSecretsError(
            "This project uses the legacy .phlo/.env.local layout. Run "
            "`phlo services migrate` first, then `phlo secrets encrypt`."
        )
    values: dict[str, str] = {}
    if encrypted.is_file():
        values.update(_decrypt(encrypted, phlo_dir))
    if plaintext.is_file():
        values.update(parse_dotenv(plaintext.read_text(encoding="utf-8")))
    elif not encrypted.is_file():
        raise ProjectSecretsError(
            "This project has no secrets yet. Run `phlo services init` to generate them."
        )
    targets = list(recipients) or None
    if targets is None and encrypted.is_file():
        targets = sops_dotenv.parse(encrypted.read_text(encoding="utf-8")).recipients
    # Until the plaintext is deleted both forms exist and phlo refuses to run,
    # so an interrupted run is finished by running this again.
    _write_encrypted_fresh(phlo_dir, values, targets)
    plaintext.unlink(missing_ok=True)
    return encrypted


def _write_encrypted_fresh(
    phlo_dir: Path, values: Mapping[str, str], recipients: Sequence[str] | None
) -> None:
    targets = list(recipients or [])
    if not targets:
        identity, _ = age_keys.ensure_identity()
        targets = [age_keys.public_key(identity)]
    previous, old_key, _ = _open_previous(phlo_dir)
    try:
        content = sops_dotenv.encrypt(values, targets, previous=previous, previous_key=old_key)
    except ValueError as exc:
        raise ProjectSecretsError(str(exc)) from exc
    _atomic_write(encrypted_secrets_path(phlo_dir), content)
    _cache.clear()


def decrypt_project_secrets(phlo_dir: Path) -> Path:
    """Write the encrypted secrets back to the plaintext file and delete the encrypted one."""
    if secrets_form(phlo_dir) != "encrypted":
        raise ProjectSecretsError("This project's secrets are not encrypted.")
    values = read_project_secrets(phlo_dir)
    path = plaintext_secrets_path(phlo_dir)
    _atomic_write(path, render_dotenv(values))
    encrypted_secrets_path(phlo_dir).unlink()
    _cache.clear()
    return path


def project_recipients(phlo_dir: Path) -> list[str]:
    """The age recipients of the project's encrypted secrets."""
    path = encrypted_secrets_path(phlo_dir)
    if not path.is_file():
        raise ProjectSecretsError("This project's secrets are not encrypted.")
    return sops_dotenv.parse(path.read_text(encoding="utf-8")).recipients


def add_recipient(phlo_dir: Path, recipient: str) -> list[str]:
    """Let another age key open the project's secrets; the data key is kept."""
    current = project_recipients(phlo_dir)
    try:
        value = sops_dotenv.validate_recipient(recipient)
    except ValueError as exc:
        raise ProjectSecretsError(str(exc)) from exc
    if value in current:
        return current
    targets = [*current, value]
    _write_encrypted(phlo_dir, read_project_secrets(phlo_dir), recipients=targets)
    return targets


def remove_recipient(phlo_dir: Path, recipient: str) -> list[str]:
    """Stop an age key opening the secrets: re-encrypt under a new data key.

    The removed key could have kept a copy of the old file, so the values
    themselves should be rotated too; this only stops it opening new versions.
    """
    current = project_recipients(phlo_dir)
    value = recipient.strip()
    if value not in current:
        raise ProjectSecretsError(f"{value} is not a recipient of this project's secrets.")
    targets = [item for item in current if item != value]
    if not targets:
        raise ProjectSecretsError("Refusing to remove the last recipient: nobody could decrypt.")
    try:
        local = set(age_keys.local_recipients())
    except OSError as exc:
        raise SecretsUnavailableError(str(exc)) from exc
    if not local & set(targets):
        raise ProjectSecretsError(
            "Refusing to remove the only recipient whose key is on this machine: "
            "phlo could no longer start this project here."
        )
    values = read_project_secrets(phlo_dir)
    _write_encrypted(phlo_dir, values, recipients=targets, rotate=True)
    return targets
