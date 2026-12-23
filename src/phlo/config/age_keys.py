"""Find and create the age keys that open a project's encrypted secrets.

phlo looks for keys where the ``sops`` command does, so one key serves both:

1. ``SOPS_AGE_KEY``: one or more ``AGE-SECRET-KEY-1...`` lines.
2. ``SOPS_AGE_KEY_FILE``: a file of such lines.
3. ``sops/age/keys.txt`` in the user configuration directory:
   ``$XDG_CONFIG_HOME`` when set, otherwise ``~/.config`` on Linux,
   ``~/Library/Application Support`` on macOS and ``%AppData%`` on Windows.

The key never lives in the project, so committing or backing up the project
never exposes it.
"""

from __future__ import annotations

import os
import platform
from datetime import UTC, datetime
from pathlib import Path

from phlo.config.sops_dotenv import age_modules

AGE_KEY_ENV = "SOPS_AGE_KEY"
AGE_KEY_FILE_ENV = "SOPS_AGE_KEY_FILE"
_IDENTITY_PREFIX = "AGE-SECRET-KEY-1"


def default_key_file() -> Path:
    """The keys file sops reads when no environment variable names one."""
    xdg = os.environ.get("XDG_CONFIG_HOME", "").strip()
    if xdg:
        base = Path(xdg)
    elif platform.system() == "Darwin":
        base = Path.home() / "Library" / "Application Support"
    elif platform.system() == "Windows":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    else:
        base = Path.home() / ".config"
    return base / "sops" / "age" / "keys.txt"


def key_file() -> Path:
    """The keys file phlo reads and writes: ``SOPS_AGE_KEY_FILE`` or the default."""
    configured = os.environ.get(AGE_KEY_FILE_ENV, "").strip()
    return Path(configured).expanduser() if configured else default_key_file()


def _identities_in(text: str) -> list[str]:
    return [
        line.strip()
        for line in text.splitlines()
        if line.strip().upper().startswith(_IDENTITY_PREFIX)
    ]


def load_identities() -> list[str]:
    """Every age identity available to this process, environment first."""
    identities: list[str] = []
    inline = os.environ.get(AGE_KEY_ENV, "")
    if inline.strip():
        identities.extend(_identities_in(inline))
    path = key_file()
    try:
        identities.extend(_identities_in(path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        pass
    except OSError as exc:
        raise OSError(f"cannot read the age key file {path}: {exc.strerror or exc}") from exc
    return list(dict.fromkeys(identities))


def public_key(identity: str) -> str:
    """The ``age1...`` recipient for an ``AGE-SECRET-KEY-1...`` identity."""
    pyrage, x25519 = age_modules()
    try:
        return str(x25519.Identity.from_str(identity.strip()).to_public())
    except pyrage.IdentityError as exc:
        raise ValueError(f"not an age identity: {exc}") from None


def local_recipients() -> list[str]:
    """The recipients this machine's keys answer for, skipping damaged key lines."""
    recipients = []
    for identity in load_identities():
        try:
            recipients.append(public_key(identity))
        except ValueError:
            continue
    return recipients


def ensure_identity() -> tuple[str, Path | None]:
    """Return an available identity, generating one into :func:`key_file` if none exists.

    The second element is the file a new key was written to, or ``None`` when
    an existing key was used. Damaged key lines are skipped; ValueError is raised
    when every line is damaged, so a new key never hides the need for a backup.
    """
    existing = load_identities()
    for identity in existing:
        try:
            public_key(identity)
        except ValueError:
            continue
        return identity, None
    if existing:
        raise ValueError("it holds no usable age identity")
    _, x25519 = age_modules()

    identity = x25519.Identity.generate()
    path = key_file()
    _append_private(
        path,
        f"# created: {datetime.now(UTC).strftime('%Y-%m-%dT%H:%M:%SZ')}\n"
        f"# public key: {identity.to_public()}\n"
        f"{identity}\n",
    )
    return str(identity), path


def _append_private(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND
    fd = os.open(path, flags, 0o600)
    try:
        if os.name == "posix":
            os.fchmod(fd, 0o600)
        needs_separator = os.fstat(fd).st_size > 0
        with os.fdopen(fd, "a", encoding="utf-8") as handle:
            fd = -1
            if needs_separator:
                handle.write("\n")
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
    finally:
        if fd >= 0:
            os.close(fd)
