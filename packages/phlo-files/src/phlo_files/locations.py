"""Where files come from: folders, object storage, SFTP and IMAP mailboxes.

A location lists files with a cheap fingerprint (size and modified time, or
an email's UID and size) and reads one file's bytes on request. Folders,
S3, GCS, Azure and SFTP go through dlt's filesystem layer (fsspec), so
their credentials and URL forms are the ones dlt documents. IMAP mailboxes
use the standard library and are opened read-only: phlo never marks a
message read, moves it or deletes it.
"""

from __future__ import annotations

import email.utils
import fnmatch
import imaplib
import json
import mimetypes
import os
import posixpath
import re
import ssl
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol
from urllib.parse import unquote, urlsplit, urlunsplit

from phlo.exceptions import PhloConfigError

from phlo_files.secrets import SecretLookup, project_root

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence

FSSPEC_SCHEMES = {
    "file": "file",
    "s3": "s3",
    "s3a": "s3",
    "gs": "gs",
    "gcs": "gs",
    "az": "az",
    "abfs": "az",
    "abfss": "az",
    "azure": "az",
    "sftp": "sftp",
}
IMAP_SCHEMES = {"imap", "imaps"}
# What Office keeps beside a document while somebody has it open.
_LOCK_FILE = "~$"
SUPPORTED_SCHEMES = sorted({*FSSPEC_SCHEMES, *IMAP_SCHEMES})

# Short credential names accepted for each kind of location, mapped to dlt's.
_CREDENTIAL_ALIASES: dict[str, dict[str, str]] = {
    "s3": {
        "access_key_id": "aws_access_key_id",
        "secret_access_key": "aws_secret_access_key",
        "session_token": "aws_session_token",
        "region": "region_name",
        "profile": "profile_name",
    },
    "az": {
        "account_name": "azure_storage_account_name",
        "account_key": "azure_storage_account_key",
        "sas_token": "azure_storage_sas_token",
    },
    "sftp": {
        "port": "sftp_port",
        "username": "sftp_username",
        "password": "sftp_password",
        "key_filename": "sftp_key_filename",
        "key_passphrase": "sftp_key_passphrase",
    },
    "gs": {},
}


@dataclass(frozen=True, slots=True)
class ListedFile:
    """One file a location listed, before it is read."""

    path: str
    name: str
    media_type: str
    size: int | None
    modified_at: datetime | None
    fingerprint: str


class Location(Protocol):
    """A place phlo lists and reads files from."""

    display: str

    def list(self) -> Iterator[ListedFile]:
        """List every file, before include and exclude filters."""
        ...

    def read(self, path: str) -> bytes:
        """Return one file's bytes."""
        ...

    def close(self) -> None:
        """Release connections."""
        ...


def media_type_for(name: str) -> str:
    """Guess a media type from a file name."""
    guessed, compression = mimetypes.guess_type(name, strict=False)
    if compression:
        # "orders.csv.gz" is a gzip file; the CSV is what it holds.
        return f"application/{compression}"
    if guessed:
        return guessed
    if name.lower().endswith(".eml"):
        return "message/rfc822"
    return "application/octet-stream"


def redact(url: str) -> str:
    """Return the URL without a password or query string, safe to log and store."""
    parts = urlsplit(url)
    if not parts.scheme or "://" not in url:
        return url
    host = parts.hostname or ""
    if parts.port:
        host = f"{host}:{parts.port}"
    if parts.username:
        host = f"{parts.username}@{host}"
    return urlunsplit((parts.scheme, host, parts.path, "", ""))


def matches(path: str, include: Sequence[str], exclude: Sequence[str]) -> bool:
    """Apply include and exclude globs to a relative path or its file name."""

    def hit(pattern: str) -> bool:
        name = posixpath.basename(path)
        return (
            fnmatch.fnmatchcase(path, pattern)
            or fnmatch.fnmatchcase(name, pattern)
            or (pattern.startswith("**/") and fnmatch.fnmatchcase(path, pattern[3:]))
        )

    if include and not any(hit(pattern) for pattern in include):
        return False
    return not any(hit(pattern) for pattern in exclude)


def scheme_of(location: str) -> str:
    """Return the location's scheme, ``file`` for a plain path."""
    if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", location):
        return urlsplit(location).scheme.lower()
    return "file"


def validate_location(location: str) -> str:
    """Check a location string at decoration time and return its scheme."""
    if not location or not location.strip():
        raise PhloConfigError(message="files: location must not be empty")
    scheme = scheme_of(location)
    if scheme not in FSSPEC_SCHEMES and scheme not in IMAP_SCHEMES:
        raise PhloConfigError(
            message=f"files: unsupported location scheme {scheme!r}",
            suggestions=[f"Use one of: {', '.join(SUPPORTED_SCHEMES)}, or a folder path"],
        )
    if scheme != "file" and urlsplit(location).password:
        raise PhloConfigError(
            message="files: put the password in credentials, not in the location URL",
            suggestions=['credentials={"password": "${MY_SECRET}"}'],
        )
    return scheme


def open_location(
    location: str,
    credentials: Mapping[str, Any] | None,
    options: Mapping[str, Any] | None,
    secrets: SecretLookup,
    root: Path | None = None,
) -> Location:
    """Resolve secrets and open a location for one run or sensor check.

    A relative folder is inside ``root``, the project root by default.
    """
    url = secrets.expand(location, what="files location")
    resolved = secrets.expand_mapping(credentials or {}, what="files credentials")
    settings = secrets.expand_mapping(options or {}, what="files options")
    scheme = scheme_of(url)
    if scheme in IMAP_SCHEMES:
        return ImapLocation(url, resolved, settings)
    return FsspecLocation(url, resolved, settings, root=root)


def _local_path(url: str, root: Path | None) -> Path:
    raw = unquote(urlsplit(url).path) if url.startswith("file://") else url
    path = Path(raw).expanduser()
    return path if path.is_absolute() else (root or project_root()) / path


def _dlt_credentials(protocol: str, values: dict[str, Any], url: str) -> Any:
    from dlt.common.configuration.specs import (
        AwsCredentials,
        AzureCredentials,
        GcpServiceAccountCredentials,
        SFTPCredentials,
    )

    classes = {
        "s3": AwsCredentials,
        "az": AzureCredentials,
        "gs": GcpServiceAccountCredentials,
        "sftp": SFTPCredentials,
    }
    if protocol not in classes:
        return None
    aliases = _CREDENTIAL_ALIASES[protocol]
    values = dict(values)
    if protocol == "gs" and isinstance(values.get("service_account_json"), str):
        values.update(json.loads(values.pop("service_account_json")))
    if protocol == "sftp":
        parts = urlsplit(url)
        if parts.username:
            values.setdefault("username", unquote(parts.username))
        if parts.port:
            values.setdefault("port", parts.port)
    credentials = classes[protocol]()
    known = {name for name in credentials.__dataclass_fields__ if not name.startswith("__")}
    for key, value in values.items():
        field = aliases.get(key, key)
        if field not in known:
            accepted = sorted({*aliases, *known})
            raise PhloConfigError(
                message=f"files: unknown credential {key!r} for a {protocol} location",
                suggestions=[f"Use one of: {', '.join(accepted)}"],
            )
        setattr(credentials, field, value)
    return credentials


def _sftp_filesystem(url: str, credentials: Any, options: Mapping[str, Any]) -> Any:
    """Open an SFTP filesystem with the arguments the installed paramiko accepts.

    dlt's SFTP settings include GSS-API options that paramiko 5 removed, and
    paramiko below 5 accepts SHA-1 RSA signatures, so phlo-files requires 5
    and passes only what ``SSHClient.connect`` takes.
    """
    import inspect

    import paramiko
    from fsspec.implementations.sftp import SFTPFileSystem

    accepted = set(inspect.signature(paramiko.SSHClient.connect).parameters) - {"self"}
    arguments = {
        key: value
        for key, value in credentials.to_fsspec_credentials().items()
        if key in accepted and value is not None
    }
    arguments.update(options.get("kwargs") or {})
    host = urlsplit(url).hostname
    if not host:
        raise PhloConfigError(message="files: an SFTP location needs a host")
    # Without a connection of its own, a run would get one that an earlier run or
    # sensor check opened, and keep failing after the server had dropped it.
    return SFTPFileSystem(host, skip_instance_cache=True, **arguments)


class FsspecLocation:
    """A folder, bucket or SFTP directory, listed and read through dlt's fsspec layer."""

    def __init__(
        self,
        url: str,
        credentials: dict[str, Any],
        options: dict[str, Any],
        *,
        root: Path | None = None,
    ) -> None:
        from dlt.common.storages.configuration import FilesystemConfiguration
        from dlt.common.storages.fsspec_filesystem import fsspec_from_config

        scheme = scheme_of(url)
        self.protocol = FSSPEC_SCHEMES[scheme]
        if self.protocol == "file":
            root = _local_path(url, root)
            if not root.is_dir():
                raise PhloConfigError(
                    message=f"files: folder {root} does not exist",
                    suggestions=[
                        "Create it, or fix the location. A relative path is inside the project."
                    ],
                )
            self.url = root.as_uri()
            self.display = str(root)
        else:
            self.url = url
            self.display = redact(url)
        self._credentials = _dlt_credentials(self.protocol, credentials, url)
        if self.protocol == "sftp":
            self.fs = _sftp_filesystem(self.url, self._credentials, options)
            return
        try:
            # dlt picks the filesystem from the URL's scheme, so it gets the URL.
            self.fs, _ = fsspec_from_config(
                FilesystemConfiguration(
                    bucket_url=self.url,
                    credentials=self._credentials,
                    kwargs=options.get("kwargs"),
                    client_kwargs=options.get("client_kwargs"),
                )
            )
        except Exception as exc:
            if type(exc).__name__ == "MissingDependencyException":
                raise PhloConfigError(
                    message=f"files: reading {scheme}:// locations needs an extra package",
                    suggestions=[f"uv add 'phlo-files[{self.protocol}]'"],
                ) from exc
            raise

    def _list_folder(self) -> Iterator[ListedFile]:
        """List a folder without globbing, which would read "[1]" in its name as a pattern."""
        root = Path(unquote(urlsplit(self.url).path))
        for folder, folders, names in os.walk(root, followlinks=True):
            folders[:] = [name for name in folders if not name.startswith(".")]
            for name in names:
                file = Path(folder) / name
                if name.startswith((".", _LOCK_FILE)) or not file.is_file():
                    continue
                details = file.stat()
                modified = datetime.fromtimestamp(details.st_mtime, UTC)
                path = file.relative_to(root).as_posix()
                yield ListedFile(
                    path=path,
                    name=name,
                    media_type=media_type_for(path),
                    size=details.st_size,
                    modified_at=modified,
                    fingerprint=f"{details.st_size}:{modified.isoformat()}",
                )

    def list(self) -> Iterator[ListedFile]:
        from dlt.common.storages.fsspec_filesystem import glob_files

        if self.protocol == "file":
            yield from self._list_folder()
            return
        for item in glob_files(self.fs, self.url, "**", fetch_file_info=True):
            modified = item.get("modification_date")
            if str(item["file_name"]).startswith(_LOCK_FILE):
                continue
            size = item.get("size_in_bytes")
            path = str(item["relative_path"])
            yield ListedFile(
                path=path,
                name=str(item["file_name"]),
                media_type=media_type_for(path),
                size=size,
                modified_at=modified,
                fingerprint=f"{size}:{modified.isoformat() if modified else ''}",
            )

    def _full_path(self, path: str) -> str:
        if self.protocol == "file":
            return str(Path(unquote(urlsplit(self.url).path)) / path)
        root = self.fs._strip_protocol(self.url)
        return posixpath.join(root, path)

    def read(self, path: str) -> bytes:
        with self.fs.open(self._full_path(path), "rb") as handle:
            return handle.read()

    def close(self) -> None:
        if self.protocol == "sftp":
            sftp: Any = self.fs
            sftp.client.close()


_FETCH = re.compile(rb"UID (\d+)|RFC822\.SIZE (\d+)|INTERNALDATE \"([^\"]+)\"")


class ImapLocation:
    """An IMAP mailbox: each message is a file ``<mailbox>/<uidvalidity>.<uid>.eml``.

    ``imaps://`` uses TLS from the start. ``imap://`` upgrades with STARTTLS
    and refuses a server that cannot, unless ``options={"tls": "none"}``
    says the connection may stay unencrypted. The mailbox is opened
    read-only, so nothing on the server changes.
    """

    def __init__(self, url: str, credentials: dict[str, Any], options: dict[str, Any]) -> None:
        parts = urlsplit(url)
        if not parts.hostname:
            raise PhloConfigError(message="files: an IMAP location needs a host")
        username = credentials.get("username") or (
            unquote(parts.username) if parts.username else None
        )
        password = credentials.get("password")
        if not username or not password:
            raise PhloConfigError(
                message="files: an IMAP location needs a username and a password",
                suggestions=[
                    'location="imaps://me@mail.example.com/INBOX", '
                    'credentials={"password": "${MAIL_PASSWORD}"}'
                ],
            )
        unknown = set(credentials) - {"username", "password"}
        if unknown:
            raise PhloConfigError(
                message=f"files: unknown IMAP credential {sorted(unknown)[0]!r}",
                suggestions=["IMAP takes username and password"],
            )
        self.scheme = parts.scheme.lower()
        self.host = parts.hostname
        self.port = parts.port or (993 if self.scheme == "imaps" else 143)
        self.mailbox = unquote(parts.path.strip("/")) or "INBOX"
        self.tls = str(options.get("tls", "required"))
        if self.tls not in {"required", "none"}:
            raise PhloConfigError(message="files: IMAP option tls must be 'required' or 'none'")
        self.display = redact(url)
        self._username = str(username)
        self._password = str(password)
        self._client: imaplib.IMAP4 | None = None
        self._uidvalidity = "0"

    def _connect(self) -> imaplib.IMAP4:
        if self._client is not None:
            return self._client
        context = ssl.create_default_context()
        if self.scheme == "imaps":
            client: imaplib.IMAP4 = imaplib.IMAP4_SSL(self.host, self.port, ssl_context=context)
        else:
            client = imaplib.IMAP4(self.host, self.port)
            if self.tls == "required":
                if "STARTTLS" not in client.capabilities:
                    client.logout()
                    raise PhloConfigError(
                        message=f"files: {self.host} does not offer STARTTLS",
                        suggestions=[
                            "Use imaps://, or pass options={'tls': 'none'} to allow an "
                            "unencrypted connection"
                        ],
                    )
                client.starttls(ssl_context=context)
        client.login(self._username, self._password)
        status, _ = client.select(_quote_mailbox(self.mailbox), readonly=True)
        if status != "OK":
            client.logout()
            raise PhloConfigError(message=f"files: mailbox {self.mailbox!r} does not exist")
        _, validity = client.response("UIDVALIDITY")
        self._uidvalidity = (validity[0] or b"0").decode() if validity else "0"
        self._client = client
        return client

    def list(self) -> Iterator[ListedFile]:
        client = self._connect()
        status, data = client.uid("SEARCH", "ALL")
        if status != "OK":
            raise RuntimeError(f"IMAP search failed on {self.mailbox}")
        uids = data[0].split() if data and data[0] else []
        for start in range(0, len(uids), 500):
            batch = b",".join(uids[start : start + 500]).decode()
            status, rows = client.uid("FETCH", batch, "(UID RFC822.SIZE INTERNALDATE)")
            if status != "OK":
                raise RuntimeError(f"IMAP fetch failed on {self.mailbox}")
            for row in rows:
                raw = row[0] if isinstance(row, tuple) else row
                if not isinstance(raw, bytes):
                    continue
                yield self._listed(raw)

    def _listed(self, raw: bytes) -> ListedFile:
        uid = size = None
        received: datetime | None = None
        for match in _FETCH.finditer(raw):
            if match.group(1):
                uid = match.group(1).decode()
            elif match.group(2):
                size = int(match.group(2))
            elif match.group(3):
                parsed = email.utils.parsedate_to_datetime(
                    _internaldate_as_rfc2822(match.group(3).decode())
                )
                received = parsed.astimezone(UTC)
        # A new UIDVALIDITY means the server renumbered the mailbox.
        name = f"{self._uidvalidity}.{uid}.eml"
        return ListedFile(
            path=f"{self.mailbox}/{name}",
            name=name,
            media_type="message/rfc822",
            size=size,
            modified_at=received,
            fingerprint=f"{self._uidvalidity}.{uid}:{size}",
        )

    def read(self, path: str) -> bytes:
        client = self._connect()
        uid = posixpath.basename(path).removesuffix(".eml").rsplit(".", 1)[-1]
        status, data = client.uid("FETCH", uid, "(BODY.PEEK[])")
        if status != "OK":
            raise RuntimeError(f"IMAP could not read message {uid}")
        for item in data:
            if isinstance(item, tuple) and isinstance(item[1], bytes):
                return item[1]
        raise FileNotFoundError(path)

    def close(self) -> None:
        if self._client is not None:
            try:
                self._client.logout()
            finally:
                self._client = None


def _quote_mailbox(name: str) -> str:
    return '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _internaldate_as_rfc2822(value: str) -> str:
    # IMAP INTERNALDATE: "17-Jul-1996 02:44:25 -0700"
    day_month_year, clock, zone = value.split()
    day, month, year = day_month_year.split("-")
    return f"{int(day):02d} {month} {year} {clock} {zone}"
