"""One place to read and write a project's generated secrets.

A project keeps its secrets in one of three forms:

* Plaintext (the default): ``.phlo/secrets/.env``, mode 0600 and ignored by
  Git.
* Encrypted (opt-in, ``phlo secrets encrypt``): ``.phlo/secrets.sops.env``, a
  SOPS dotenv file encrypted to one or more age recipients. It is safe to
  commit; the age key that opens it stays outside the project (see
  :mod:`phlo.config.age_keys`). phlo decrypts it in memory when it needs a
  value and never writes the plaintext to disk.
* Provider (opt-in, ``phlo secrets use <provider>``): an external secret
  manager named by ``secrets.provider`` in phlo.yaml, reached through an
  installed secret backend (:mod:`phlo.capabilities.secrets`). Nothing is
  kept in the project.

More than one at once is refused: phlo cannot tell which one is current.

Inside a phlo container the secrets arrive as a file Compose mounts at
``/run/secrets/phlo-project-secrets.env``; code there reads that instead of
decrypting or calling the secret manager, because neither the age key nor the
manager's credential enters a container.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import threading
import time
from collections.abc import Generator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from phlo.config import age_keys, sops_dotenv
from phlo.config.dotenv import edit_dotenv, parse_dotenv, text_of
from phlo.config.layout import env_secrets_path, project_env_paths
from phlo.config.secret_ages import set_secret_ages

if TYPE_CHECKING:
    # phlo.capabilities imports configuration, so it is imported where used.
    from phlo.capabilities.secrets import SecretBackend, SecretBackendContext

ENCRYPTED_SECRETS_FILE = "secrets.sops.env"
# Where Compose mounts the project's secrets inside services that run
# project code; phlo.plugins.compose.secret_env exports them into the process.
RUNTIME_SECRETS_PATH = Path("/run/secrets/phlo-project-secrets.env")

SecretsForm = Literal["encrypted", "plaintext", "provider", "absent"]
# Forms with no plaintext file for Compose to read: phlo hands Compose the values.
MANAGED_FORMS: frozenset[str] = frozenset({"encrypted", "provider"})
# `phlo secrets use file` moves them back into the project.
PROJECT_FILE_PROVIDER = "file"
# How long a command waits for another one that is changing the secrets.
_LOCK_SECONDS = 60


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


@dataclass(frozen=True, slots=True)
class SecretsProvider:
    """The secret manager phlo.yaml names, with the backend that reaches it."""

    name: str
    backend: SecretBackend
    context: SecretBackendContext

    def describe(self) -> str:
        return f"{self.name}: {_backend_call(lambda: self.backend.describe(self.context))}"


def _phlo_yaml(phlo_dir: Path) -> Path:
    return phlo_dir.parent / "phlo.yaml"


def _read_phlo_yaml(phlo_dir: Path) -> dict[str, Any]:
    import yaml

    from phlo.config.project_file import read_project_document

    if not _phlo_yaml(phlo_dir).is_file():
        return {}
    try:
        return read_project_document(phlo_dir.parent)
    except (OSError, yaml.YAMLError) as exc:
        raise ProjectSecretsError(f"phlo.yaml cannot be read: {exc}") from exc


def provider_settings(phlo_dir: Path) -> tuple[str, dict[str, Any]] | None:
    """The ``secrets:`` block of phlo.yaml as (provider, settings), or None when absent.

    Read from the file each time, not the cached project model, so a command
    that has just changed it sees the change.
    """
    block = _read_phlo_yaml(phlo_dir).get("secrets")
    if block is None:
        return None
    from pydantic import ValidationError

    from phlo.config_schema import SecretsConfig

    try:
        config = SecretsConfig.model_validate(block)
    except ValidationError as exc:
        fields = ", ".join(
            ".".join(["secrets", *map(str, error["loc"])]) + f" ({error['msg']})"
            for error in exc.errors()
        )
        raise ProjectSecretsError(f"phlo.yaml: invalid {fields}") from exc
    settings = {key: value for key, value in block.items() if key != "provider"}
    return config.provider, settings


_backend_lock = threading.Lock()
_backends: dict[str, SecretBackend] = {}


def register_secret_backend(name: str, backend: SecretBackend) -> None:
    """Make ``backend`` the secret backend ``secrets.provider: <name>`` selects in this process.

    Installed plugins need not call this: they are found through the
    ``phlo.secret_backends`` entry point group.
    """
    with _backend_lock:
        _backends[name] = backend


def unregister_secret_backend(name: str) -> None:
    """Forget a backend registered with :func:`register_secret_backend`."""
    with _backend_lock:
        _backends.pop(name, None)


def secret_backend(name: str) -> SecretBackend:
    """The installed secret backend called ``name``.

    Looks among backends registered in this process, then loads the
    ``phlo.secret_backends`` entry point of that name: a ``SecretBackendSpec``
    (or any object with ``name`` and ``provider``), a backend, or a callable
    returning one of those.
    """
    from phlo.capabilities.secrets import SECRET_BACKEND_ENTRY_POINT_GROUP
    from phlo.installed_packages import entry_points

    with _backend_lock:
        if name in _backends:
            return _backends[name]
        available = list(entry_points(group=SECRET_BACKEND_ENTRY_POINT_GROUP))
        found = [ep for ep in available if ep.name == name]
        if not found:
            installed = sorted(set(_backends) | {ep.name for ep in available})
            raise ProjectSecretsError(
                f"phlo.yaml secrets.provider is {name!r}, but no installed plugin provides a "
                f"secret backend called {name!r} (installed: {', '.join(installed) or 'none'}). "
                f"Find the package that provides it with `phlo plugin search {name}` and add it "
                "to the project."
            )
        loaded = found[0].load()
        if callable(loaded) and not hasattr(loaded, "read"):
            loaded = loaded()
        backend = getattr(loaded, "provider", loaded)
        if getattr(loaded, "name", name) != name or not all(
            callable(getattr(backend, method, None))
            for method in ("validate", "describe", "read", "write", "revision", "read_revision")
        ):
            raise ProjectSecretsError(
                f"the {name!r} entry point in {SECRET_BACKEND_ENTRY_POINT_GROUP} does not give a "
                f"secret backend called {name!r}"
            )
        _backends[name] = backend
        return backend


def _project_name(phlo_dir: Path) -> str:
    name = _read_phlo_yaml(phlo_dir).get("name")
    return str(name) if isinstance(name, str) and name.strip() else phlo_dir.parent.resolve().name


def project_provider(phlo_dir: Path) -> SecretsProvider | None:
    """The secret manager this project's phlo.yaml selects, or None when it selects none."""
    configured = provider_settings(phlo_dir)
    if configured is None:
        return None
    return _provider(phlo_dir, *configured)


def _provider(phlo_dir: Path, name: str, settings: Mapping[str, Any]) -> SecretsProvider:
    from phlo.capabilities.secrets import SecretBackendContext

    backend = secret_backend(name)
    context = SecretBackendContext(
        project_root=phlo_dir.parent.resolve(),
        project_name=_project_name(phlo_dir),
        settings=dict(settings),
    )
    _backend_call(lambda: backend.validate(context))
    return SecretsProvider(name=name, backend=backend, context=context)


def _backend_call(action):
    from phlo.capabilities.secrets import SecretBackendError, SecretBackendUnavailableError

    try:
        return action()
    except SecretBackendUnavailableError as exc:
        raise SecretsUnavailableError(str(exc)) from exc
    except SecretBackendError as exc:
        raise ProjectSecretsError(str(exc)) from exc


# What a secret manager answered, and when. One command reads its settings many
# times; a process that lives on must still see what another one changed.
_provider_cache: dict[str, tuple[float, dict[str, str]]] = {}
_PROVIDER_CACHE_SECONDS = 15.0


def forget_provider_values() -> None:
    """Ask the secret manager again: another process may have changed the secrets."""
    _provider_cache.clear()


def _provider_key(provider: SecretsProvider) -> str:
    return json.dumps(
        [provider.name, str(provider.context.project_root), dict(provider.context.settings)],
        sort_keys=True,
        default=str,
    )


def _provider_read(provider: SecretsProvider) -> dict[str, str]:
    key = _provider_key(provider)
    read_at, values = _provider_cache.get(key, (None, {}))
    if read_at is None or time.monotonic() - read_at > _PROVIDER_CACHE_SECONDS:
        answer = _backend_call(lambda: provider.backend.read(provider.context))
        values = {str(k): str(v) for k, v in answer.items()}
        _provider_cache[key] = (time.monotonic(), values)
    return dict(values)


def _provider_write(provider: SecretsProvider, values: Mapping[str, str]) -> None:
    clean = _one_line(values)
    _provider_cache.pop(_provider_key(provider), None)
    _backend_call(lambda: provider.backend.write(provider.context, clean))
    _provider_cache[_provider_key(provider)] = (time.monotonic(), dict(clean))


def secrets_form(phlo_dir: Path) -> SecretsForm:
    """Which form the project's secrets take; refuses a project that has more than one."""
    encrypted = encrypted_secrets_path(phlo_dir).is_file()
    plaintext = plaintext_secrets_path(phlo_dir).is_file()
    configured = provider_settings(phlo_dir)
    if configured is not None:
        local = [
            _relative(phlo_dir, path)
            for path, exists in (
                (plaintext_secrets_path(phlo_dir), plaintext),
                (encrypted_secrets_path(phlo_dir), encrypted),
            )
            if exists
        ]
        if local:
            raise ProjectSecretsError(
                f"phlo.yaml keeps the secrets in {configured[0]} (secrets.provider), but "
                f"{' and '.join(local)} also exist, so phlo cannot tell which secrets are "
                f"current. Run `phlo secrets use {configured[0]}` to finish moving them there, "
                f"or `phlo secrets use {PROJECT_FILE_PROVIDER}` to move them back."
            )
        return "provider"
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


def _one_line(values: Mapping[str, str | None]) -> dict[str, str]:
    """Write ``values`` as text, refusing one of several lines: no service could receive it."""
    clean = {str(key): "" if value is None else str(value) for key, value in values.items()}
    for key, value in clean.items():
        if "\n" in value or "\r" in value:
            raise ProjectSecretsError(
                f"{key} has more than one line, which phlo cannot pass to services. "
                "Store it on one line, for example encoded with base64."
            )
    return clean


def render_dotenv(values: Mapping[str, str]) -> str:
    """Render values as ``NAME=value`` lines that :func:`parse_dotenv` and Compose read back."""
    return edit_dotenv("", _one_line(values))


def render_runtime_secrets(values: Mapping[str, str]) -> str:
    """Render values for :data:`RUNTIME_SECRETS_PATH`.

    A shell script in the container reads that file (``phlo.plugins.compose.secret_env``). It
    takes one pair of quotes off a value and changes nothing else.
    """
    lines = []
    for key, value in _one_line(values).items():
        quoted = len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}
        lines.append(f'{key}="{value}"' if quoted else f"{key}={value}")
    return "\n".join(lines) + ("\n" if lines else "")


def _runtime_secrets() -> dict[str, str]:
    values: dict[str, str] = {}
    for line in RUNTIME_SECRETS_PATH.read_text(encoding="utf-8").split("\n"):
        key, found, value = line.partition("=")
        if found and not line.startswith("#"):
            if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
                value = value[1:-1]
            values[key] = value
    return values


def _read_text(phlo_dir: Path, path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise ProjectSecretsError(
            f"{_relative(phlo_dir, path)} is not UTF-8 text. Save it as UTF-8."
        ) from exc


def _identities() -> list[str]:
    try:
        return age_keys.load_identities()
    except OSError as exc:
        raise SecretsUnavailableError(str(exc)) from exc


def _encrypted_document(phlo_dir: Path) -> sops_dotenv.SopsDotenv:
    path = encrypted_secrets_path(phlo_dir)
    try:
        return sops_dotenv.parse(_read_text(phlo_dir, path))
    except sops_dotenv.SopsFormatError as exc:
        raise ProjectSecretsError(f"{_relative(phlo_dir, path)}: {exc}") from exc


def _decrypt(path: Path, phlo_dir: Path) -> dict[str, str]:
    stat = path.stat()
    identities = _identities()
    fingerprint = hashlib.sha256("\n".join(identities).encode()).hexdigest()
    cache_key = (str(path.resolve()), stat.st_mtime_ns, stat.st_size, fingerprint)
    if cache_key in _cache:
        return dict(_cache[cache_key])
    document = _encrypted_document(phlo_dir)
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
        "on this machine opens them. Run `phlo secrets key` here, and have somebody who can "
        "read them run `phlo secrets recipients add` with that key. Or copy a key that opens "
        f"them (an AGE-SECRET-KEY-1... line) into {age_keys.key_file()}, or point "
        "SOPS_AGE_KEY_FILE at a file that holds it. "
        f"The file is encrypted to: {', '.join(recipients) or 'no age recipients'}."
    )
    return f"{message} ({detail})" if detail else message


def is_managed(form: SecretsForm) -> bool:
    """Whether ``form`` has no plaintext file, so phlo hands the values to Compose."""
    return form in MANAGED_FORMS


def read_project_secrets(phlo_dir: Path, *, as_written: bool = False) -> dict[str, str]:
    """Return the project's secrets, decrypting or fetching them as their form needs.

    ``as_written`` gives the text that stands for each value in a dotenv file, for a file
    phlo generates again. Raises :class:`SecretsUnavailableError` when they are encrypted
    and no age key opens them, or held by a secret manager this machine cannot sign in
    to, rather than carrying on without credentials.
    """
    form = secrets_form(phlo_dir)
    if form == "absent":
        return {}
    if form == "plaintext":
        path = plaintext_secrets_path(phlo_dir)
        return parse_dotenv(_read_text(phlo_dir, path), as_written=as_written)
    if RUNTIME_SECRETS_PATH.is_file() and (form == "provider" or not _identities()):
        # Inside a phlo container: phlo delivered the values when it started it.
        values = _runtime_secrets()
    elif form == "provider":
        provider = project_provider(phlo_dir)
        assert provider is not None  # secrets_form said phlo.yaml names one
        values = _provider_read(provider)
    else:
        values = _decrypt(encrypted_secrets_path(phlo_dir), phlo_dir)
    return {key: text_of(value) for key, value in values.items()} if as_written else values


def project_env_layers(phlo_dir: Path) -> list[tuple[Path, dict[str, str]]]:
    """Each environment layer and its values, in precedence order (later wins).

    The secrets layer comes from :func:`read_project_secrets`, so callers see
    the same values whether the secrets are encrypted or not.
    """
    secrets_path = plaintext_secrets_path(phlo_dir)
    layers: list[tuple[Path, dict[str, str]]] = []
    form = secrets_form(phlo_dir)
    for path in project_env_paths(phlo_dir):
        if path == secrets_path and is_managed(form):
            # A secret manager leaves no file; the layer keeps the secrets file's place.
            shown = encrypted_secrets_path(phlo_dir) if form == "encrypted" else path
            layers.append((shown, read_project_secrets(phlo_dir)))
        elif path.is_file():
            try:
                layers.append((path, parse_dotenv(_read_text(phlo_dir, path))))
            except OSError:
                continue
    return layers


def settings_layers(phlo_dir: Path, *, secrets: bool = True) -> list[dict[str, str]]:
    """The environment layers for a settings object, which must load without the secrets.

    Settings load on import, including for ``phlo secrets status`` and ``phlo doctor``, which
    must work on a machine without the key. Without the secrets layer, a setting that needs a
    credential is missing and fails closed; commands that hand credentials to services read
    the store directly and name the missing key.
    """
    paths = project_env_paths(phlo_dir)
    stamps = tuple(file_stamp(path) for path in (*paths, encrypted_secrets_path(phlo_dir)))
    layers = [dict(values) for values in _file_layers(paths, stamps)]
    try:
        if secrets and is_managed(secrets_form(phlo_dir)):
            layers.append(read_project_secrets(phlo_dir))
    except ProjectSecretsError:
        pass
    return layers


def file_stamp(path: Path) -> tuple[int, int, int] | None:
    """What tells whether a file changed; None when there is none."""
    try:
        info = path.stat()
    except OSError:
        return None
    return (info.st_mtime_ns, info.st_size, info.st_ino)


@lru_cache(maxsize=32)
def _file_layers(paths: tuple[Path, ...], _stamps: tuple[object, ...]) -> list[dict[str, str]]:
    """The layers kept in files, as they were at that time and size: every setting asks."""
    layers = []
    for path in paths:
        try:
            layers.append(parse_dotenv(path.read_text(encoding="utf-8")))
        except (OSError, UnicodeDecodeError):
            continue
    return layers


def project_env_values(phlo_dir: Path) -> dict[str, str]:
    """All environment layers merged, later layers winning."""
    merged: dict[str, str] = {}
    for _, values in project_env_layers(phlo_dir):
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
        previous = _encrypted_document(phlo_dir)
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
    values = _one_line(values)
    previous, old_key, previous_values = _open_previous(phlo_dir)
    # Rotating draws a new data key; the old one still re-encrypts the comments.
    key = None if rotate else old_key
    if recipients is not None:
        targets = list(recipients)
    else:
        targets = previous.recipients if previous else []
    if not targets:
        targets = [own_recipient()[0]]
    unchanged = (
        previous is not None
        and previous_values is not None
        # Order is not content: a run that gathers the same secrets in another
        # order (another platform's plugin discovery) must not rewrite them.
        and dict(previous_values) == values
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
    phlo_dir: Path, values: Mapping[str, str], *, encrypt: bool = False, rotate_key: bool = False
) -> Path:
    """Replace the project's secrets with ``values`` in their current form.

    A project without secrets yet gets the plaintext file, as encryption is
    opt-in, unless ``encrypt`` asks for the other. ``rotate_key``
    encrypts under a new data key. A project whose phlo.yaml names a secret
    manager writes there (and the returned path is phlo.yaml, which says where).
    """
    with recording_changes(phlo_dir):
        return _write_project_secrets(phlo_dir, values, encrypt=encrypt, rotate_key=rotate_key)


@contextmanager
def recording_changes(phlo_dir: Path) -> Generator[None]:
    """Record which secrets have another value after the block than before it."""
    before = read_project_secrets(phlo_dir)
    yield
    after = read_project_secrets(phlo_dir)
    now = datetime.now(UTC).isoformat(timespec="seconds")
    set_secret_ages(
        phlo_dir,
        {
            name: now if after.get(name) else None
            for name in before.keys() | after.keys()
            if before.get(name) != after.get(name) and not name.startswith(ROTATION_PREVIOUS_PREFIX)
        },
    )


def _write_project_secrets(
    phlo_dir: Path, values: Mapping[str, str], *, encrypt: bool, rotate_key: bool
) -> Path:
    form = secrets_form(phlo_dir)
    if form == "provider":
        provider = project_provider(phlo_dir)
        assert provider is not None
        if _provider_read(provider) != {str(k): str(v) for k, v in values.items()}:
            _provider_write(provider, values)
        return _phlo_yaml(phlo_dir)
    if form == "encrypted" or (form == "absent" and encrypt):
        return _write_encrypted(phlo_dir, values, rotate=rotate_key)
    path = plaintext_secrets_path(phlo_dir)
    # Comments stay, as does everything somebody wrote in it.
    text = _read_text(phlo_dir, path) if path.is_file() else ""
    _atomic_write(path, edit_dotenv(text, _one_line(values)))
    return path


@contextmanager
def _changing(phlo_dir: Path) -> Generator[None]:
    """Wait for other phlo commands that change these secrets, then keep them waiting."""
    from phlo.process_lock import hold_lock

    lock = phlo_dir / "state" / "secrets.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + _LOCK_SECONDS
    while True:
        with hold_lock(lock) as held:
            if held:
                yield
                return
        if time.monotonic() > deadline:
            raise ProjectSecretsError("another phlo command is still changing the secrets")
        time.sleep(0.05)


def update_project_secrets(
    phlo_dir: Path, changes: Mapping[str, str | None], *, rotate_key: bool = False
) -> Path:
    """Set (or, for ``None``, remove) individual secrets, keeping the rest."""
    with _changing(phlo_dir):
        # Somebody else may have changed them since this process last looked.
        forget_provider_values()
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
# Backups run on the host. A service that could reach their bucket could delete
# the copies that are there for the day a service is broken into.
BACKUP_KEYS_PREFIX = "BACKUP_REMOTE_"
_KEPT_FROM_SERVICES = (ROTATION_PREVIOUS_PREFIX, BACKUP_KEYS_PREFIX)


def service_secrets(values: Mapping[str, str]) -> dict[str, str]:
    """The secrets services receive: without a rotation's old values and the host's own."""
    return {key: value for key, value in values.items() if not key.startswith(_KEPT_FROM_SERVICES)}


def encrypt_project_secrets(phlo_dir: Path, recipients: Sequence[str] = ()) -> Path:
    """Move plaintext secrets into the encrypted file and delete the plaintext."""
    plaintext = plaintext_secrets_path(phlo_dir)
    encrypted = encrypted_secrets_path(phlo_dir)
    if provider_settings(phlo_dir) is not None:
        raise ProjectSecretsError(
            "phlo.yaml keeps the secrets in a secret manager (secrets.provider). Run "
            f"`phlo secrets use {PROJECT_FILE_PROVIDER}` first to bring them back into the project."
        )
    if plaintext.parent == phlo_dir:
        raise ProjectSecretsError(
            "This project uses the legacy .phlo/.env.local layout. Run "
            "`phlo services migrate` first, then `phlo secrets encrypt`."
        )
    values: dict[str, str] = {}
    if encrypted.is_file():
        values.update(_decrypt(encrypted, phlo_dir))
    if plaintext.is_file():
        values.update(parse_dotenv(_read_text(phlo_dir, plaintext)))
    elif not encrypted.is_file():
        raise ProjectSecretsError(
            "This project has no secrets yet. Run `phlo services init` to generate them."
        )
    targets = _encrypted_document(phlo_dir).recipients if encrypted.is_file() else []
    # This machine always keeps its access, or phlo could no longer start the project here.
    targets = targets or [own_recipient()[0]]
    try:
        added = [sops_dotenv.validate_recipient(recipient) for recipient in recipients]
    except ValueError as exc:
        raise ProjectSecretsError(str(exc)) from exc
    targets = list(dict.fromkeys([*targets, *added]))
    # Until the plaintext is deleted both forms exist and phlo refuses to run,
    # so an interrupted run is finished by running this again.
    _write_encrypted_fresh(phlo_dir, values, targets)
    plaintext.unlink(missing_ok=True)
    return encrypted


def own_recipient() -> tuple[str, Path | None]:
    """This machine's public age key, and the file it was written to when it is new."""
    try:
        identity, created = age_keys.ensure_identity()
        return age_keys.public_key(identity), created
    except (OSError, ValueError) as exc:
        raise ProjectSecretsError(
            f"the age key in {age_keys.key_file()} cannot be used: {exc}. "
            "Restore it from your backup, or move the file away to make a new key."
        ) from exc


def _write_encrypted_fresh(
    phlo_dir: Path, values: Mapping[str, str], targets: Sequence[str]
) -> None:
    values = _one_line(values)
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
    return _encrypted_document(phlo_dir).recipients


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


def _local_values(phlo_dir: Path) -> dict[str, str] | None:
    """The secrets held in the project's own files, or None when it has none."""
    plaintext = plaintext_secrets_path(phlo_dir)
    encrypted = encrypted_secrets_path(phlo_dir)
    if not plaintext.is_file() and not encrypted.is_file():
        return None
    values: dict[str, str] = {}
    if encrypted.is_file():
        values.update(_decrypt(encrypted, phlo_dir))
    if plaintext.is_file():
        values.update(parse_dotenv(_read_text(phlo_dir, plaintext)))
    return values


def _write_secrets_block(phlo_dir: Path, block: Mapping[str, Any] | None) -> None:
    from phlo.config.project_file import write_project_document

    path = _phlo_yaml(phlo_dir)
    if not path.is_file():
        path.touch()
    updated = {k: v for k, v in _read_phlo_yaml(phlo_dir).items() if k != "secrets"}
    if block:
        updated["secrets"] = dict(block)
    write_project_document(phlo_dir.parent, updated)


def move_to_provider(phlo_dir: Path, name: str, settings: Mapping[str, Any]) -> SecretsProvider:
    """Move the project's secrets into the secret manager ``name``; record it in phlo.yaml.

    Order makes an interrupted move safe to run again: the values are written
    and read back first, then phlo.yaml names the manager (from here phlo
    refuses to run while local files remain), then the local files go.
    A location that already holds a different set is refused, so two projects
    cannot overwrite each other's credentials.
    """
    if name == PROJECT_FILE_PROVIDER:
        raise ProjectSecretsError(f"use move_to_project for {PROJECT_FILE_PROVIDER!r}")
    current = provider_settings(phlo_dir)
    if current is not None and (current[0], current[1]) != (name, dict(settings)):
        raise ProjectSecretsError(
            f"phlo.yaml already keeps the secrets in {current[0]}. Run "
            f"`phlo secrets use {PROJECT_FILE_PROVIDER}` first to move them back into the "
            "project, then move them to the new location."
        )
    provider = _provider(phlo_dir, name, settings)
    local = _local_values(phlo_dir)
    _provider_cache.pop(_provider_key(provider), None)
    held = _provider_read(provider)
    if local is None:
        if not held and current is None:
            from phlo.config.project import runs_without_containers

            make = "phlo services init"
            if runs_without_containers(phlo_dir.parent):
                make = "phlo secrets set NAME"
            raise ProjectSecretsError(
                f"This project has no secrets yet. Run `{make}` first, or add "
                "the `secrets:` block to phlo.yaml before it so the generated credentials "
                "go straight to the secret manager."
            )
    else:
        if held and held != local:
            raise ProjectSecretsError(
                f"{provider.describe()} already holds {len(held)} secrets that differ from this "
                "project's. phlo will not overwrite them: point the settings at an empty "
                "location, or remove what is there if it is no longer used."
            )
        if held != local:
            _provider_write(provider, local)
        _provider_cache.pop(_provider_key(provider), None)
        if _provider_read(provider) != local:
            raise ProjectSecretsError(
                f"{provider.describe()} did not return the secrets phlo wrote; the project's "
                "files were left in place."
            )
    _write_secrets_block(phlo_dir, {"provider": name, **dict(settings)})
    plaintext_secrets_path(phlo_dir).unlink(missing_ok=True)
    encrypted_secrets_path(phlo_dir).unlink(missing_ok=True)
    _cache.clear()
    return provider


def move_to_project(phlo_dir: Path) -> Path:
    """Move the secrets from the secret manager into ``.phlo/secrets/.env``.

    The manager keeps its copy; phlo stops reading it once phlo.yaml no
    longer names it.
    """
    configured = provider_settings(phlo_dir)
    if configured is None:
        raise ProjectSecretsError("phlo.yaml names no secret manager (secrets.provider).")
    provider = _provider(phlo_dir, *configured)
    _provider_cache.pop(_provider_key(provider), None)
    values = _provider_read(provider)
    if encrypted_secrets_path(phlo_dir).is_file():
        raise ProjectSecretsError(
            f"{_relative(phlo_dir, encrypted_secrets_path(phlo_dir))} exists beside "
            "secrets.provider; remove the file you do not want first."
        )
    path = plaintext_secrets_path(phlo_dir)
    _atomic_write(path, render_dotenv(values))
    _write_secrets_block(phlo_dir, None)
    return path


def secrets_revision(phlo_dir: Path) -> dict[str, str] | None:
    """What a backup records about secrets held by a secret manager, or None.

    The provider and the manager's id of the current set; no values.
    """
    if secrets_form(phlo_dir) != "provider":
        return None
    provider = project_provider(phlo_dir)
    assert provider is not None
    revision = _backend_call(lambda: provider.backend.revision(provider.context))
    record = {"provider": provider.name, "location": provider.describe()}
    if revision is not None:
        record["revision"] = str(revision)
    return record


def _recorded_provider(phlo_dir: Path, record: Mapping[str, Any]) -> SecretsProvider:
    configured = provider_settings(phlo_dir)
    if configured is None or configured[0] != record.get("provider"):
        raise ProjectSecretsError(
            f"the backup's secrets are in {record.get('location') or record.get('provider')}, "
            "but phlo.yaml does not name that secret manager now. Put the `secrets:` block "
            "back in phlo.yaml first."
        )
    return _provider(phlo_dir, *configured)


def check_secrets_revision(phlo_dir: Path, record: Mapping[str, Any]) -> str | None:
    """Why the secrets a backup recorded cannot be put back from here, or None."""
    try:
        provider = _recorded_provider(phlo_dir, record)
        if provider.describe() != record.get("location"):
            return (
                f"the backup's secrets are in {record.get('location')}, but phlo.yaml now "
                f"points at {provider.describe()}"
            )
        revision = record.get("revision")
        if revision is None:
            _provider_read(provider)
        else:
            _backend_call(lambda: provider.backend.read_revision(provider.context, str(revision)))
    except ProjectSecretsError as exc:
        return str(exc)
    return None


def restore_secrets_revision(phlo_dir: Path, record: Mapping[str, Any]) -> bool:
    """Make the secret manager hold the set a backup recorded; True when it changed it."""
    provider = _recorded_provider(phlo_dir, record)
    revision = record.get("revision")
    if revision is None:
        return False  # the manager keeps no versions: the current set stays
    wanted = _backend_call(lambda: provider.backend.read_revision(provider.context, str(revision)))
    _provider_cache.pop(_provider_key(provider), None)
    if _provider_read(provider) == wanted:
        return False
    _provider_write(provider, wanted)
    return True
