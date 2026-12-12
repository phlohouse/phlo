"""Folder, bucket and SFTP export destinations: settings checks and commit order."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from phlo_core.exports.local import FolderDestination
from phlo_core.exports.provider import ExportDestinationsProvider
from phlo_core.exports.s3 import BucketDestination, _BucketWriter
from phlo_core.exports.sftp import SftpDestination, _host_keys, _server, _SftpWriter

from phlo.capabilities.export_destinations import (
    DeliveryFile,
    ExportDelivery,
    ExportDeliveryError,
    ExportTarget,
)

HOST_KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIFZTInujxTIoCbk7tXUrvuESPs5fWiSNInX+6u24BrA2"


def delivery(tmp_path: Path) -> ExportDelivery:
    run_dir = tmp_path / "local" / "runs" / "abc"
    run_dir.mkdir(parents=True)
    (run_dir / "a.csv").write_text("x\n1\n")
    files = (DeliveryFile("a", "a.csv", run_dir / "a.csv", 4, "h"),)
    return ExportDelivery("survey", "run-1", "abc", files, {"name": "survey", "artifacts": []})


def test_provider_registers_three_destinations() -> None:
    names = {spec.name for spec in ExportDestinationsProvider().get_export_destinations()}
    assert names == {"folder", "bucket", "sftp"}


def test_each_destination_claims_only_its_scheme() -> None:
    folder, bucket, sftp = FolderDestination(), BucketDestination(), SftpDestination()
    assert folder.match("file:///x") and not folder.match("s3://x")
    assert bucket.match("s3://x/y") and not bucket.match("sftp://x")
    assert sftp.match("sftp://u@h/x") and not sftp.match("file:///x")


def test_folder_destination_writes_a_complete_set_and_probes(tmp_path: Path) -> None:
    share = tmp_path / "share"
    share.mkdir()
    target = ExportTarget("share", f"file://{share}")
    destination = FolderDestination()
    destination.check(target)
    assert "writable" in destination.probe(target)
    receipt = destination.deliver(target, delivery(tmp_path))
    assert (share / "survey/runs/abc/a.csv").read_text() == "x\n1\n"
    pointer = json.loads((share / "survey/current.json").read_text())
    assert pointer == {"manifest": "runs/abc/manifest.json"}
    assert not receipt.already_delivered
    assert destination.deliver(target, delivery(tmp_path / "again")).already_delivered
    assert not [path for path in share.rglob(".*") if path.is_file()]


@pytest.mark.parametrize(
    ("url", "options", "message"),
    [
        ("file://host/x", {}, "local path"),
        ("file:///x", {"extra": 1}, "unknown setting"),
    ],
)
def test_folder_destination_rejects(url: str, options: dict, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        FolderDestination().check(ExportTarget("x", url, options=options))


def test_folder_probe_reports_a_missing_folder(tmp_path: Path) -> None:
    with pytest.raises(ExportDeliveryError, match="does not exist"):
        FolderDestination().probe(ExportTarget("x", f"file://{tmp_path}/missing"))


KEYS = {"access_key": "AK", "secret_key": "SK"}


@pytest.mark.parametrize(
    ("url", "options", "message"),
    [
        ("s3://user:pw@bucket/x", KEYS, "put credentials in access_key"),
        ("s3://Bucket/x", KEYS, "lower-case"),
        ("s3://bucket/x", {}, "set access_key and secret_key"),
        ("s3://bucket/x", {"access_key": "AK"}, "set access_key and secret_key"),
        ("s3://bucket/x", {**KEYS, "credentials": "environment"}, "either access_key"),
        ("s3://bucket/x", {"credentials": "instance"}, "must be 'environment'"),
        ("s3://bucket/x", {**KEYS, "endpoint": "ftp://h"}, "endpoint must be"),
        ("s3://bucket/x", {**KEYS, "endpoint": "https://h/path"}, "must not include a path"),
        ("s3://bucket/x", {**KEYS, "encryption": "sse-kms"}, "kms_key_id goes with"),
        (
            "s3://bucket/x",
            {**KEYS, "encryption": "sse-kms", "kms_key_id": "k", "endpoint": "http://h"},
            "needs an https",
        ),
        ("s3://bucket/x", {**KEYS, "region": "x", "colour": "blue"}, "unknown setting"),
    ],
)
def test_bucket_destination_rejects(url: str, options: dict, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        BucketDestination().check(ExportTarget("x", url, options=options))


def test_bucket_destination_accepts_explicit_keys_or_the_environment() -> None:
    BucketDestination().check(ExportTarget("x", "s3://bucket/prefix", options=KEYS))
    BucketDestination().check(
        ExportTarget("x", "s3://bucket", options={"credentials": "environment"})
    )


class FakeObjects:
    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], bytes] = {}
        self.sse: list[object] = []

    def fput_object(self, bucket: str, key: str, path: str, sse=None) -> None:
        self.objects[(bucket, key)] = Path(path).read_bytes()
        self.sse.append(sse)

    def put_object(self, bucket, key, data, length, content_type=None, sse=None) -> None:
        self.objects[(bucket, key)] = data.read()
        self.sse.append(sse)

    def get_object(self, bucket: str, key: str):
        from minio.error import S3Error

        if (bucket, key) not in self.objects:
            raise S3Error(None, "NoSuchKey", "missing", key, "req", "host")
        body = io.BytesIO(self.objects[(bucket, key)])
        body.release_conn = lambda: None  # type: ignore[attr-defined]  # reason: urllib3 response stand-in
        return body


def test_bucket_writer_prefixes_keys_and_reads_back() -> None:
    client = FakeObjects()
    writer = _BucketWriter(client, "bucket", "drop/phlo", sse="SSE")
    writer.put_bytes("survey/manifest.json", b"{}")
    assert client.objects == {("bucket", "drop/phlo/survey/manifest.json"): b"{}"}
    assert writer.get_bytes("survey/manifest.json") == b"{}"
    assert writer.get_bytes("survey/missing.json") is None
    assert client.sse == ["SSE"]


@pytest.mark.parametrize(
    ("url", "user", "root"),
    [
        ("sftp://acme@h/upload", "acme", "/upload"),
        ("sftp://acme@h:2222/upload/", "acme", "/upload"),
        ("sftp://acme@h/~/drop", "acme", "drop"),
        ("sftp://acme@h", "acme", "/"),
    ],
)
def test_sftp_url_forms(url: str, user: str, root: str) -> None:
    server = _server(ExportTarget("x", url))
    assert (server.user, server.root) == (user, root)


@pytest.mark.parametrize(
    ("url", "options", "message"),
    [
        ("sftp://h/x", {"password": "p", "host_key": HOST_KEY}, "name the login"),
        ("sftp://u:p@h/x", {"host_key": HOST_KEY}, "password setting"),
        ("sftp://u@h/x", {"host_key": HOST_KEY}, "set password or private_key"),
        ("sftp://u@h/x", {"password": "p"}, "set host_key"),
        ("sftp://u@h/x", {"password": "p", "host_key": "nonsense"}, "host_key lines"),
        ("sftp://u@h/x", {"password": "p", "verify_host_key": "no"}, "true or false"),
        ("sftp://u@h/x", {"password": "p", "host_key": HOST_KEY, "port": 1}, "unknown setting"),
    ],
)
def test_sftp_destination_rejects(url: str, options: dict, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        SftpDestination().check(ExportTarget("x", url, options=options))


def test_sftp_skipping_host_key_checks_is_an_explicit_choice() -> None:
    SftpDestination().check(
        ExportTarget("x", "sftp://u@h/x", options={"password": "p", "verify_host_key": False})
    )


def test_host_keys_accept_keyscan_and_known_hosts_lines() -> None:
    assert _host_keys(f"[h]:2222 {HOST_KEY} comment\n# note\n{HOST_KEY}") == [
        ("ssh-ed25519", HOST_KEY.split()[1]),
        ("ssh-ed25519", HOST_KEY.split()[1]),
    ]


class FakeSftp:
    """An SFTP client over a dict, with a server that refuses posix-rename."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.dirs = {"/", "/upload"}

    def stat(self, path: str):
        import stat as stat_module
        from types import SimpleNamespace

        if path in self.dirs:
            return SimpleNamespace(st_mode=stat_module.S_IFDIR)
        if path in self.files:
            return SimpleNamespace(st_mode=stat_module.S_IFREG)
        raise FileNotFoundError(path)

    def mkdir(self, path: str) -> None:
        self.dirs.add(path)

    def putfo(self, handle, path: str, confirm: bool = True) -> None:
        assert path.rsplit("/", 1)[0] in self.dirs
        self.files[path] = handle.read()

    def put(self, local: str, path: str, confirm: bool = True) -> None:
        self.putfo(io.BytesIO(Path(local).read_bytes()), path)

    def posix_rename(self, old: str, new: str) -> None:
        raise OSError("unsupported")

    def remove(self, path: str) -> None:
        if path not in self.files:
            raise FileNotFoundError(path)
        del self.files[path]

    def rename(self, old: str, new: str) -> None:
        assert new not in self.files
        self.files[new] = self.files.pop(old)

    def getfo(self, path: str, handle) -> None:
        if path not in self.files:
            raise FileNotFoundError(path)
        handle.write(self.files[path])


def test_sftp_writer_renames_into_place_and_makes_folders() -> None:
    sftp = FakeSftp()
    writer = _SftpWriter(sftp, "/upload")
    writer.put_bytes("survey/runs/abc/manifest.json", b"{}")
    writer.put_bytes("survey/runs/abc/manifest.json", b"{1}")
    assert sftp.files == {"/upload/survey/runs/abc/manifest.json": b"{1}"}
    assert "/upload/survey/runs" in sftp.dirs
    assert writer.get_bytes("survey/runs/abc/manifest.json") == b"{1}"
    assert writer.get_bytes("survey/nothing") is None
