"""``sftp://`` destination: a folder on an SFTP server, such as a client's drop box.

URL: ``sftp://user@host[:port]/path`` (an absolute path; ``/~/path`` is
relative to the login folder). Settings (values may be ``${NAME}`` project
secrets):

* ``password`` and/or ``private_key`` (the key file's text, OpenSSH or PEM)
  with optional ``private_key_passphrase``. One is required; the SSH agent
  and ``~/.ssh`` keys are never used.
* ``host_key``: the server's public host key (``ssh-ed25519 AAAA...``, as
  ``ssh-keyscan`` prints it, one per line). Required, so a delivery cannot be
  intercepted, unless you choose ``verify_host_key: false``.
* ``user``: the login, when it is not in the URL.

Each file is uploaded under a temporary name and renamed into place, so the
receiver never picks up half a file; the manifest and ``current.json`` come
last.
"""

from __future__ import annotations

import base64
import contextlib
import io
import posixpath
import secrets
import stat
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from urllib.parse import unquote, urlsplit

from phlo.capabilities.export_destinations import (
    DeliveryReceipt,
    ExportDelivery,
    ExportDeliveryError,
    ExportTarget,
    deliver_file_set,
)

from phlo_core.exports._options import bool_option, reject_unknown, text_option

if TYPE_CHECKING:
    from pathlib import Path

_SETTINGS = (
    "user",
    "password",
    "private_key",
    "private_key_passphrase",
    "host_key",
    "verify_host_key",
)
_TIMEOUT_SECONDS = 30


@dataclass(frozen=True)
class _Server:
    host: str
    port: int
    user: str
    root: str  # absolute, or relative to the login folder when it does not start with /


def _server(target: ExportTarget) -> _Server:
    parts = urlsplit(target.url)
    if not parts.hostname:
        raise ValueError("the URL must be sftp://user@host[:port]/path")
    if parts.password:
        raise ValueError("put the password in the password setting (a ${NAME} secret), not the URL")
    try:
        port = parts.port or 22
    except ValueError:
        raise ValueError("the URL has an invalid port") from None
    user = unquote(parts.username or "") or text_option(target.options, "user")
    if not user:
        raise ValueError("name the login in the URL (sftp://user@host/path) or the user setting")
    path = unquote(parts.path) or "/"
    root = (
        path[3:].strip("/") if path.startswith("/~/") or path == "/~" else path.rstrip("/") or "/"
    )
    return _Server(host=parts.hostname, port=port, user=user, root=root)


def _host_keys(text: str) -> list[tuple[str, str]]:
    keys: list[tuple[str, str]] = []
    for line in text.splitlines():
        fields = line.split()
        if not fields or fields[0].startswith("#"):
            continue
        # Accept "type key" and known_hosts / ssh-keyscan "host type key [comment]".
        if not fields[0].startswith(("ssh-", "ecdsa-", "sk-")) and len(fields) >= 3:
            fields = fields[1:]
        if len(fields) < 2:
            raise ValueError("host_key lines must look like 'ssh-ed25519 AAAA...'")
        keys.append((fields[0], fields[1]))
    if not keys:
        raise ValueError("host_key is empty")
    return keys


def _check(target: ExportTarget) -> None:
    options = target.options
    reject_unknown(options, _SETTINGS)
    _server(target)
    if not (text_option(options, "password") or text_option(options, "private_key")):
        raise ValueError("set password or private_key (as ${NAME} project secrets)")
    verify = bool_option(options, "verify_host_key", True)
    host_key = text_option(options, "host_key")
    if verify and not host_key:
        raise ValueError(
            "set host_key to the server's public key (ssh-keyscan -t ed25519 <host>), "
            "or verify_host_key: false to skip the check"
        )
    if host_key:
        _host_keys(host_key)


def _private_key(text: str, passphrase: str | None) -> Any:
    import paramiko

    for key_class in (paramiko.Ed25519Key, paramiko.ECDSAKey, paramiko.RSAKey):
        try:
            return key_class.from_private_key(io.StringIO(text), password=passphrase)
        except paramiko.PasswordRequiredException:
            raise ExportDeliveryError(
                "private_key is encrypted; set private_key_passphrase"
            ) from None
        except (paramiko.SSHException, ValueError):
            continue
    raise ExportDeliveryError("private_key is not an Ed25519, ECDSA or RSA private key")


def _connect(target: ExportTarget) -> tuple[Any, Any, _Server]:
    import paramiko

    server = _server(target)
    options = target.options
    client = paramiko.SSHClient()
    host_key = text_option(options, "host_key")
    if bool_option(options, "verify_host_key", True):
        name = server.host if server.port == 22 else f"[{server.host}]:{server.port}"
        for key_type, key_data in _host_keys(str(host_key)):
            try:
                key = paramiko.PKey.from_type_string(key_type, base64.b64decode(key_data))
            except Exception:  # noqa: BLE001  # reason: any parse failure means the configured key is unusable
                raise ExportDeliveryError("host_key could not be read") from None
            client.get_host_keys().add(name, key_type, key)
        client.set_missing_host_key_policy(paramiko.RejectPolicy())
    else:
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    private_key = text_option(options, "private_key")
    pkey = (
        _private_key(private_key, text_option(options, "private_key_passphrase"))
        if private_key
        else None
    )
    try:
        client.connect(
            server.host,
            port=server.port,
            username=server.user,
            password=text_option(options, "password"),
            pkey=pkey,
            allow_agent=False,
            look_for_keys=False,
            timeout=_TIMEOUT_SECONDS,
            banner_timeout=_TIMEOUT_SECONDS,
            auth_timeout=_TIMEOUT_SECONDS,
        )
    except paramiko.BadHostKeyException:
        client.close()
        raise ExportDeliveryError("the server's host key does not match host_key") from None
    except paramiko.SSHException as exc:
        client.close()
        message = str(exc)
        if "not found in known_hosts" in message:
            raise ExportDeliveryError("the server's host key does not match host_key") from None
        raise ExportDeliveryError(f"SSH connection failed ({type(exc).__name__})") from None
    except OSError as exc:
        client.close()
        raise ExportDeliveryError(
            f"cannot connect ({exc.strerror or type(exc).__name__})"
        ) from None
    return client, client.open_sftp(), server


class _SftpWriter:
    def __init__(self, sftp: Any, root: str) -> None:
        self.sftp = sftp
        self.root = root
        self._made: set[str] = set()

    def _path(self, path: str) -> str:
        return posixpath.join(self.root, path) if self.root else path

    def _mkdirs(self, folder: str) -> None:
        if not folder or folder in self._made or folder == "/":
            return
        try:
            if stat.S_ISDIR(self.sftp.stat(folder).st_mode):
                self._made.add(folder)
                return
        except FileNotFoundError:
            pass
        self._mkdirs(posixpath.dirname(folder))
        try:
            self.sftp.mkdir(folder)
        except OSError:
            # Another delivery may have created it at the same time.
            if not stat.S_ISDIR(self.sftp.stat(folder).st_mode):
                raise
        self._made.add(folder)

    def _replace(self, path: str, upload) -> None:
        final = self._path(path)
        folder = posixpath.dirname(final)
        self._mkdirs(folder)
        partial = posixpath.join(
            folder, f".{posixpath.basename(final)}.{secrets.token_hex(4)}.part"
        )
        upload(partial)
        try:
            self.sftp.posix_rename(partial, final)
        except OSError:
            # Servers without the posix-rename extension refuse to replace a file.
            with contextlib.suppress(FileNotFoundError):
                self.sftp.remove(final)
            self.sftp.rename(partial, final)

    def put_file(self, path: str, source: Path) -> None:
        self._replace(path, lambda partial: self.sftp.put(str(source), partial, confirm=True))

    def put_bytes(self, path: str, data: bytes) -> None:
        self._replace(
            path, lambda partial: self.sftp.putfo(io.BytesIO(data), partial, confirm=True)
        )

    def get_bytes(self, path: str) -> bytes | None:
        buffer = io.BytesIO()
        try:
            self.sftp.getfo(self._path(path), buffer)
        except FileNotFoundError:
            return None
        return buffer.getvalue()


class SftpDestination:
    """Delivers to a folder on an SFTP server named by an ``sftp://`` URL."""

    def match(self, url: str) -> int:
        return 10 if url.lower().startswith("sftp://") else 0

    def check(self, target: ExportTarget) -> None:
        _check(target)

    def probe(self, target: ExportTarget) -> str:
        client, sftp, server = _connect(target)
        try:
            folder = server.root or sftp.normalize(".")
            try:
                is_dir = stat.S_ISDIR(sftp.stat(folder).st_mode)
            except FileNotFoundError:
                is_dir = False
            if not is_dir:
                raise ExportDeliveryError("the folder does not exist on the server")
            return "logged in; folder exists"
        finally:
            sftp.close()
            client.close()

    def deliver(self, target: ExportTarget, delivery: ExportDelivery) -> DeliveryReceipt:
        client, sftp, server = _connect(target)
        try:
            written, already = deliver_file_set(
                _SftpWriter(sftp, server.root), delivery, target.layout
            )
        except OSError as exc:
            raise ExportDeliveryError(
                f"upload failed ({exc.strerror or type(exc).__name__})"
            ) from None
        finally:
            sftp.close()
            client.close()
        shown = posixpath.join(server.root or "~", delivery.export)
        separator = "" if shown.startswith("/") else "/"
        return DeliveryReceipt(
            location=f"sftp://{server.host}{separator}{shown}",
            items=written,
            already_delivered=already,
        )
