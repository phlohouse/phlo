"""Optional S3-compatible destination for backup sets (``backup.remote`` in phlo.yaml).

Off unless the project configures it. A set is uploaded as one object per file
under ``<prefix>/<backup id>/``, manifest last, so an interrupted upload never
looks like a complete set. Encryption (SSE-S3 or SSE-KMS) and object-lock
retention are requested per object when configured. Credentials come from the
environment, the project's env layers or ``*_FILE`` secret files, never from
``phlo.yaml``.
"""

from __future__ import annotations

import functools
import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

if TYPE_CHECKING:
    from phlo.config_schema import BackupRemoteConfig

Progress = Callable[[str], None]

MANIFEST_NAME = "manifest.json"
ACCESS_KEY_VAR = "BACKUP_REMOTE_ACCESS_KEY"
SECRET_KEY_VAR = "BACKUP_REMOTE_SECRET_KEY"
_FALLBACK_VARS = ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY")
_ID_PATTERN = re.compile(r"^\d{8}T\d{6}Z-[0-9a-f]{6}$")
# `${NAME:-default}` in the addresses a service declares.
_VARIABLE = re.compile(r"\$\{(\w+)(?::?-([^}]*))?\}")
_LOOPBACK = frozenset({"localhost", "127.0.0.1", "::1", "host.docker.internal"})


class RemoteError(RuntimeError):
    """The remote destination could not be used; the message says how to fix it."""


@dataclass(frozen=True, slots=True)
class Endpoint:
    """A parsed ``backup.remote.endpoint``."""

    host: str  # host or host:port, as the S3 client wants it
    hostname: str
    port: int | None
    secure: bool


def parse_endpoint(raw: str) -> Endpoint:
    """Accept ``https://host[:port]``, ``http://host[:port]`` or ``host[:port]`` (TLS)."""
    text = raw.strip()
    parsed = urlparse(text if "://" in text else f"https://{text}")
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise RemoteError(f"backup.remote.endpoint {raw!r} is not a valid http(s) endpoint")
    if parsed.path not in ("", "/"):
        raise RemoteError("backup.remote.endpoint must not include a path")
    return Endpoint(
        host=parsed.netloc,
        hostname=parsed.hostname,
        port=parsed.port,
        secure=parsed.scheme == "https",
    )


def _secret(env: Mapping[str, str], name: str, fallback: str | None = None) -> str | None:
    file_name = env.get(f"{name}_FILE")
    if file_name:
        try:
            value = Path(file_name).read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise RemoteError(f"cannot read {name}_FILE ({file_name}): {exc}") from exc
        if value:
            return value
    value = env.get(name) or (env.get(fallback) if fallback else None)
    return value.strip() if value else None


def resolve_credentials(env: Mapping[str, str]) -> tuple[str, str]:
    """Return (access key, secret key) from env, project env layers or ``*_FILE`` files."""
    access = _secret(env, ACCESS_KEY_VAR, _FALLBACK_VARS[0])
    secret = _secret(env, SECRET_KEY_VAR, _FALLBACK_VARS[1])
    if not access or not secret:
        raise RemoteError(
            f"backup.remote needs credentials: set {ACCESS_KEY_VAR} and {SECRET_KEY_VAR} "
            "(or their _FILE variants pointing at a 0600 file, or AWS_ACCESS_KEY_ID / "
            "AWS_SECRET_ACCESS_KEY) in the environment or .phlo/secrets/.env. "
            "Credentials are never read from phlo.yaml."
        )
    return access, secret


def _stack_stores() -> dict[str, list[str]]:
    """The addresses each installed service declares for the object store it runs."""
    from phlo.plugins.discovery.services import ServiceDiscovery

    return {
        name: [
            value
            for key, value in service.provides.get("object_store", {}).items()
            if key.endswith("endpoint")
        ]
        for name, service in ServiceDiscovery().discover().items()
        if "object_store" in service.provides
    }


def _default_port(secure: bool) -> int:
    return 443 if secure else 80


def _own_store(
    endpoint: Endpoint, env: Mapping[str, str], stores: Mapping[str, list[str]]
) -> str | None:
    """The service of this stack that answers at ``endpoint``, or None."""
    port = endpoint.port or _default_port(endpoint.secure)
    for service, addresses in stores.items():
        for address in addresses:
            filled = _VARIABLE.sub(lambda match: env.get(match[1]) or match[2] or "", address)
            try:
                own = parse_endpoint(filled)
            except (RemoteError, ValueError):
                continue
            published = own.hostname in _LOOPBACK and endpoint.hostname in _LOOPBACK
            if (published or own.hostname == endpoint.hostname) and port == (
                own.port or _default_port(own.secure)
            ):
                return service
    return None


def same_host_warning(
    config: BackupRemoteConfig,
    env: Mapping[str, str],
    stores: Mapping[str, list[str]] | None = None,
) -> str | None:
    """Warn when the destination looks like the project's own object store or this host."""
    endpoint = parse_endpoint(config.endpoint)
    own = _own_store(endpoint, env, _stack_stores() if stores is None else stores)
    if own:
        return (
            f"backup.remote points at this project's own object store ({own}). Backups there "
            "share the host and disk with the data they protect and are lost with it; use a "
            "different machine or provider for real protection."
        )
    if endpoint.hostname in _LOOPBACK:
        return (
            "backup.remote points at this host. Backups on the same machine do not "
            "survive its loss; use a different machine or provider for real protection."
        )
    return None


def _unreachable(func: Callable[..., Any]) -> Callable[..., Any]:
    """Turn connection and protocol errors into a RemoteError that names the endpoint."""

    @functools.wraps(func)
    def wrapper(self: RemoteStore, *args: Any, **kwargs: Any) -> Any:
        from minio.error import MinioException
        from urllib3.exceptions import HTTPError

        try:
            return func(self, *args, **kwargs)
        except RemoteError:
            raise
        except (HTTPError, MinioException, ValueError) as exc:
            reason = getattr(exc, "reason", None) or exc
            raise RemoteError(
                f"cannot use backup.remote at {self.config.endpoint}: {reason}. "
                "Check the endpoint, that the service is running, and the credentials."
            ) from exc

    return wrapper


class RemoteStore:
    """Upload, list and download backup sets in one bucket."""

    def __init__(
        self,
        config: BackupRemoteConfig,
        env: Mapping[str, str],
        *,
        project: str | None = None,
        progress: Progress = lambda _message: None,
        client: Any | None = None,
    ) -> None:
        """Bind to the configured bucket; ``client`` replaces the S3 client in tests.

        ``project`` is the name this project's sets carry. Several projects may
        share a bucket, and only sets of this one are ever deleted.
        """
        self.project = project
        self.config = config
        self.progress = progress
        self.prefix = config.prefix.strip("/")
        if client is None:
            from minio import Minio

            endpoint = parse_endpoint(config.endpoint)
            access, secret = resolve_credentials(env)
            client = Minio(
                endpoint.host,
                access_key=access,
                secret_key=secret,
                secure=endpoint.secure,
                region=config.region,
            )
        self.client = client
        self.warnings: list[str] = []
        warning = same_host_warning(config, env)
        if warning:
            self._warn(warning)
        if (
            config.encryption
            and config.encryption.mode == "sse-kms"
            and not parse_endpoint(config.endpoint).secure
        ):
            raise RemoteError(
                "sse-kms requires a TLS endpoint: use an https:// backup.remote.endpoint "
                "(S3 refuses KMS-encrypted requests over plain HTTP)."
            )

    def _warn(self, message: str) -> None:
        self.warnings.append(message)
        self.progress(f"WARNING: {message}")

    def _key(self, backup_id: str, relative: str = "") -> str:
        parts = [part for part in (self.prefix, backup_id, relative) if part]
        return "/".join(parts)

    def _sse(self) -> Any:
        encryption = self.config.encryption
        if encryption is None:
            return None
        from minio.sse import SseKMS, SseS3

        if encryption.mode == "sse-kms":
            return SseKMS(str(encryption.key_id), {})
        return SseS3()

    # -- bucket ---------------------------------------------------------

    def _lock_enabled(self) -> bool:
        from minio.error import S3Error

        try:
            self.client.get_object_lock_config(self.config.bucket)
        except S3Error as exc:
            if exc.code in (
                "ObjectLockConfigurationNotFoundError",
                "NoSuchObjectLockConfiguration",
            ):
                return False
            raise
        return True

    @_unreachable
    def ensure_bucket(self) -> bool:
        """Create the bucket when missing; return whether object lock is usable on it."""
        from minio.error import S3Error
        from minio.objectlockconfig import DAYS, ObjectLockConfig

        lock = self.config.object_lock
        bucket = self.config.bucket
        try:
            exists = self.client.bucket_exists(bucket)
        except S3Error as exc:
            raise RemoteError(f"cannot reach bucket {bucket!r}: {exc.message or exc}") from exc
        if not exists:
            self.progress(f"Creating bucket {bucket}" + (" with object lock" if lock else ""))
            try:
                self.client.make_bucket(bucket, location=self.config.region, object_lock=bool(lock))
                if lock:
                    self.client.set_object_lock_config(
                        bucket, ObjectLockConfig(lock.mode.upper(), lock.days, DAYS)
                    )
            except S3Error as exc:
                raise RemoteError(f"cannot create bucket {bucket!r}: {exc.message or exc}") from exc
            return bool(lock)
        if not lock:
            return False
        try:
            usable = self._lock_enabled()
        except S3Error:
            usable = False
        if not usable:
            self._warn(
                f"bucket {bucket!r} already exists without object lock, so backups uploaded "
                "to it are NOT protected from deletion. Object lock can only be turned on "
                "when a bucket is created (MinIO and most S3 services). To get it, create a "
                "new bucket with object lock enabled (for example `mc mb --with-lock "
                f"<alias>/{bucket}-locked`) and set backup.remote.bucket to it. "
                "The upload continues without retention."
            )
        return usable

    @_unreachable
    def try_out(self) -> bool:
        """Write to the bucket and read it back; return whether a lock holds there.

        On a bucket with object lock the few bytes stay until the lock runs out.
        """
        from io import BytesIO

        from minio.error import S3Error

        locked = self.ensure_bucket()
        key = self._key("phlo-was-here")
        try:
            self.client.put_object(self.config.bucket, key, BytesIO(b"phlo\n"), 5)
            self.client.stat_object(self.config.bucket, key)
        except S3Error as exc:
            raise RemoteError(
                f"cannot write to bucket {self.config.bucket!r}: {exc.message or exc}"
            ) from exc
        self.client.remove_object(self.config.bucket, key)
        return locked

    # -- upload ---------------------------------------------------------

    @_unreachable
    def upload(self, set_dir: Path) -> list[str]:
        """Upload every file of a finished set (manifest last); return the warnings raised."""
        from minio.commonconfig import GOVERNANCE
        from minio.retention import Retention

        manifest = json.loads((set_dir / MANIFEST_NAME).read_text(encoding="utf-8"))
        backup_id = str(manifest["backup_id"])
        locked = self.ensure_bucket()
        sse = self._sse()
        lock = self.config.object_lock
        retention = None
        if locked and lock:
            until = datetime.now(UTC) + timedelta(days=lock.days)
            mode = GOVERNANCE if lock.mode == "governance" else "COMPLIANCE"
            retention = Retention(mode, until)
        records = [str(r["path"]) for r in manifest.get("files") or []]
        self.progress(
            f"Uploading {len(records) + 1} files to "
            f"{self.config.endpoint}/{self.config.bucket}/{self._key(backup_id)}"
        )
        for relative in [*records, MANIFEST_NAME]:
            self._put(backup_id, relative, set_dir / relative, sse, retention)
        if sse is not None:
            self._check_encrypted(backup_id)
        return list(self.warnings)

    def _put(self, backup_id: str, relative: str, path: Path, sse: Any, retention: Any) -> None:
        from minio.error import S3Error

        try:
            self.client.fput_object(
                self.config.bucket,
                self._key(backup_id, relative),
                str(path),
                sse=sse,
                retention=retention,
            )
        except S3Error as exc:
            hint = ""
            if sse is not None and exc.code in (
                "NotImplemented",
                "InvalidRequest",
                "KMS.NotConfiguredException",
            ):
                hint = (
                    " The server may have no encryption key configured; for MinIO set "
                    "MINIO_KMS_SECRET_KEY (or configure a KMS) so SSE can be used."
                )
            raise RemoteError(
                f"uploading {relative} failed: {exc.code}: {exc.message}.{hint}"
            ) from exc

    def _check_encrypted(self, backup_id: str) -> None:
        stat = self.client.stat_object(self.config.bucket, self._key(backup_id, MANIFEST_NAME))
        header = {k.lower(): v for k, v in (stat.metadata or {}).items()}
        algorithm = header.get("x-amz-server-side-encryption")
        if not algorithm:
            self._warn(
                "the object store did not report server-side encryption on the uploaded "
                "objects even though backup.remote.encryption is set; check its configuration."
            )

    # -- list / download -------------------------------------------------

    @_unreachable
    def list_backups(self) -> list[dict[str, Any]]:
        """Return complete sets (those with a manifest) in the bucket, newest first.

        ``project`` names whose each set is, and ``own`` whether it is this project's.
        """
        rows: list[dict[str, Any]] = []
        base = f"{self.prefix}/" if self.prefix else ""
        seen = self.client.list_objects(self.config.bucket, prefix=base, recursive=False)
        for entry in seen:
            name = entry.object_name.removeprefix(base).strip("/")
            if not _ID_PATTERN.match(name):
                continue
            try:
                manifest = self._manifest(name)
            except ValueError:
                rows.append({"backup_id": name, "readable": False, "remote": True, "own": False})
                continue
            if manifest is None:
                continue
            size = sum(int(r.get("size") or 0) for r in manifest.get("files") or [])
            rows.append(
                {
                    "backup_id": name,
                    "created_at": manifest.get("created_at"),
                    "reason": manifest.get("reason"),
                    "phlo_version": (manifest.get("phlo_versions") or {}).get("phlo"),
                    "size_bytes": size,
                    "readable": True,
                    "remote": True,
                    "project": manifest.get("project"),
                    "own": self._is_own(manifest),
                }
            )
        return sorted(rows, key=lambda row: row["backup_id"], reverse=True)

    def _is_own(self, manifest: dict[str, Any]) -> bool:
        return self.project is not None and manifest.get("project") == self.project

    def _manifest(self, backup_id: str) -> dict[str, Any] | None:
        """The set's manifest, or None when the bucket has none. Other failures raise."""
        from minio.error import S3Error

        response = None
        try:
            response = self.client.get_object(
                self.config.bucket, self._key(backup_id, MANIFEST_NAME)
            )
            return json.loads(response.read())
        except S3Error as exc:
            if exc.code in ("NoSuchKey", "NoSuchObject"):
                return None
            raise
        finally:
            if response is not None:
                response.close()
                response.release_conn()

    @_unreachable
    def missing_files(self, backup_id: str) -> list[str]:
        """Files of a set that the bucket lacks, or holds in another size than the manifest says.

        The contents are not read: the object store checks those itself.
        """
        prefix = f"{self._key(backup_id)}/"
        found = {
            entry.object_name.removeprefix(prefix): entry.size
            for entry in self.client.list_objects(self.config.bucket, prefix=prefix, recursive=True)
        }
        manifest = self._manifest(backup_id)
        if manifest is None:
            return [MANIFEST_NAME]
        return [
            str(record["path"])
            for record in manifest.get("files") or []
            if found.get(str(record["path"])) != record.get("size")
        ]

    @_unreachable
    def delete(self, backup_id: str) -> str | None:
        """Delete one set, manifest first so it never lists as complete while half gone.

        Returns None when deleted, or the reason it was kept (object-lock retention
        not yet expired), so pruning reports a locked set instead of failing.
        """
        from minio.error import S3Error

        if not _ID_PATTERN.match(backup_id):
            raise RemoteError(f"{backup_id!r} is not a backup id like 20261203T120000Z-abcdef")
        manifest = self._manifest(backup_id)
        if manifest is None:
            raise RemoteError(
                f"no complete backup {backup_id} in {self.config.bucket}/{self.prefix}"
            )
        if not self._is_own(manifest):
            raise RemoteError(
                f"backup {backup_id} is of the project {manifest.get('project')!r}, not of this one"
            )
        relatives = [str(r["path"]) for r in manifest.get("files") or []]
        try:
            for relative in [MANIFEST_NAME, *relatives]:
                self.client.remove_object(self.config.bucket, self._key(backup_id, relative))
        except S3Error as exc:
            if exc.code in ("AccessDenied", "ObjectLocked", "InvalidRequest"):
                return f"kept by the bucket: {exc.code}: {exc.message}"
            raise RemoteError(f"deleting {backup_id} failed: {exc.code}: {exc.message}") from exc
        return None

    @_unreachable
    def download(self, backup_id: str, destination: Path) -> Path:
        """Download a set into ``destination/<id>``; the caller verifies digests."""
        from minio.error import S3Error

        if not _ID_PATTERN.match(backup_id):
            raise RemoteError(f"{backup_id!r} is not a backup id like 20261203T120000Z-abcdef")
        manifest = self._manifest(backup_id)
        if manifest is None:
            raise RemoteError(
                f"no complete backup {backup_id} in {self.config.bucket}/{self.prefix}"
            )
        set_dir = destination / backup_id
        staging = destination / f".{backup_id}.download"
        if staging.exists():
            raise RemoteError(f"{staging} exists from an interrupted download; remove it")
        staging.mkdir(parents=True, mode=0o700)
        try:
            relatives = [str(r["path"]) for r in manifest.get("files") or []]
            for relative in [*relatives, MANIFEST_NAME]:
                target = staging / relative
                if ".." in Path(relative).parts or Path(relative).is_absolute():
                    raise RemoteError(f"unsafe path {relative!r} in the remote manifest")
                target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                self.client.fget_object(
                    self.config.bucket, self._key(backup_id, relative), str(target)
                )
                target.chmod(0o600)
        except S3Error as exc:
            _rmtree(staging)
            raise RemoteError(f"downloading {backup_id} failed: {exc.code}: {exc.message}") from exc
        except BaseException:
            _rmtree(staging)
            raise
        staging.rename(set_dir)
        return set_dir


def _rmtree(path: Path) -> None:
    import shutil

    shutil.rmtree(path, ignore_errors=True)


def load_backup_environment(project_dir: Path) -> dict[str, str]:
    """Where the keys are looked for: the environment and the project's env layers."""
    from phlo.config.env import load_project_env

    return dict(load_project_env(project_dir))


def configured_store(
    project_dir: Path, *, progress: Progress = lambda _message: None
) -> RemoteStore | None:
    """Return the project's remote store, or None when ``backup.remote`` is not set."""
    from phlo.backup.stack import project_name
    from phlo.config.project import load_backup_config

    root = Path(project_dir).resolve()
    remote = load_backup_config(root).remote
    if remote is None:
        return None
    return RemoteStore(
        remote, load_backup_environment(root), project=project_name(root), progress=progress
    )


def require_store(project_dir: Path, *, progress: Progress = lambda _message: None) -> RemoteStore:
    """Like :func:`configured_store`, but raise a clear error when nothing is configured."""
    store = configured_store(project_dir, progress=progress)
    if store is None:
        raise RemoteError(
            "no remote destination is configured; add a backup.remote block "
            "(endpoint, bucket) to phlo.yaml"
        )
    return store


__all__ = [
    "RemoteError",
    "RemoteStore",
    "configured_store",
    "load_backup_environment",
    "parse_endpoint",
    "require_store",
    "resolve_credentials",
    "same_host_warning",
]
