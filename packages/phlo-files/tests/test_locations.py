"""Locations validate early, keep credentials out of logs and read mailboxes read-only."""

from __future__ import annotations

from datetime import UTC

import pytest
from phlo.exceptions import PhloConfigError

from phlo_files.locations import (
    FsspecLocation,
    ImapLocation,
    _dlt_credentials,
    matches,
    media_type_for,
    open_location,
    redact,
    scheme_of,
    validate_location,
)
from phlo_files.secrets import SecretLookup, references


def test_schemes_and_validation():
    assert scheme_of("inbox/incoming") == "file"
    assert scheme_of("/data/x") == "file"
    assert scheme_of("S3://bucket/x") == "s3"
    assert validate_location("imaps://me@mail.example.com/INBOX") == "imaps"
    with pytest.raises(PhloConfigError, match="unsupported"):
        validate_location("ftp://host/x")


def test_redact_drops_password_and_query():
    assert redact("sftp://me:pw@host:2222/in?x=1") == "sftp://me@host:2222/in"
    assert redact("inbox") == "inbox"


def test_include_and_exclude_globs():
    assert matches("a/b/report.pdf", ("*.pdf",), ())
    assert matches("a/b/report.pdf", ("a/**/*.pdf",), ())
    assert matches("report.pdf", ("**/*.pdf",), ())
    assert not matches("a/report.pdf", ("*.csv",), ())
    assert not matches("a/tmp/report.pdf", (), ("a/tmp/*",))
    assert matches("anything", (), ())


def test_media_types():
    assert media_type_for("x.pdf") == "application/pdf"
    assert media_type_for("mail.eml") == "message/rfc822"
    assert media_type_for("noext") == "application/octet-stream"


def test_credentials_map_short_names_and_refuse_unknown_ones():
    aws = _dlt_credentials("s3", {"access_key_id": "a", "secret_access_key": "b"}, "s3://x")
    assert (aws.aws_access_key_id, aws.aws_secret_access_key) == ("a", "b")
    sftp = _dlt_credentials("sftp", {"password": "p"}, "sftp://me@host:2222/in")
    assert (sftp.sftp_username, sftp.sftp_port, sftp.sftp_password) == ("me", 2222, "p")
    gcs = _dlt_credentials(
        "gs", {"service_account_json": '{"project_id": "p", "client_email": "e"}'}, "gs://b"
    )
    assert gcs.project_id == "p"
    assert _dlt_credentials("file", {}, "inbox") is None
    with pytest.raises(PhloConfigError, match="unknown credential 'token'"):
        _dlt_credentials("s3", {"token": "x"}, "s3://x")


def test_secret_references_come_from_env_then_project(tmp_path, monkeypatch):
    secrets = tmp_path / ".phlo" / "secrets"
    secrets.mkdir(parents=True)
    (secrets / ".env").write_text("FROM_FILE=file-value\n")
    monkeypatch.setenv("FROM_ENV", "env-value")
    lookup = SecretLookup(tmp_path)
    assert lookup.expand("${FROM_ENV}/${FROM_FILE}", what="x") == "env-value/file-value"
    with pytest.raises(PhloConfigError, match="phlo secrets set MISSING"):
        lookup.expand("${MISSING}", what="x")
    assert references("a ${ONE} ${TWO}") == ["ONE", "TWO"]


def test_folder_location_lists_and_reads(tmp_path):
    (tmp_path / "in" / "sub").mkdir(parents=True)
    (tmp_path / "in" / "sub" / "a.txt").write_text("hi")
    location = open_location("in", None, None, SecretLookup(tmp_path), tmp_path)
    assert isinstance(location, FsspecLocation)
    [item] = list(location.list())
    assert (item.path, item.name, item.size) == ("sub/a.txt", "a.txt", 2)
    assert item.modified_at is not None and item.modified_at.tzinfo is not None
    assert location.read("sub/a.txt") == b"hi"
    absolute = open_location(str(tmp_path / "in"), None, None, SecretLookup(tmp_path))
    assert [file.path for file in absolute.list()] == ["sub/a.txt"]


@pytest.mark.parametrize("protocol", ["file", "a bucket"])
def test_the_lock_file_of_an_open_workbook_is_no_file(tmp_path, monkeypatch, protocol):
    for name in ("ana.xlsx", "~$ana.xlsx"):
        (tmp_path / name).write_text("x")
    location = open_location(str(tmp_path), None, None, SecretLookup(tmp_path))
    # Anything but "file" is listed as a bucket is.
    monkeypatch.setattr(location, "protocol", protocol)
    assert [file.name for file in location.list()] == ["ana.xlsx"]


def test_missing_extra_names_the_package_to_install(monkeypatch):
    from dlt.common.exceptions import MissingDependencyException

    def missing(*args, **kwargs):
        raise MissingDependencyException("filesystem", ["dlt[az]"])

    import sys

    module = sys.modules["dlt.common.storages.fsspec_filesystem"]
    monkeypatch.setattr(module, "fsspec_from_config", missing)
    with pytest.raises(PhloConfigError, match=r"phlo-files\[az\]"):
        FsspecLocation("az://container/x", {}, {})


def test_remote_locations_open_the_filesystem_their_scheme_names():
    s3 = FsspecLocation(
        "s3://landing/incoming",
        {"access_key_id": "key", "secret_access_key": "secret", "endpoint_url": "http://s3:9000"},
        {},
    )
    assert "s3" in s3.fs.protocol
    assert s3._full_path("a/b.pdf") == "landing/incoming/a/b.pdf"


class FakeImap:
    """Enough of imaplib.IMAP4 to list and read two messages."""

    capabilities = ("IMAP4REV1",)

    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def uid(self, command, *args):
        self.calls.append((command, *args))
        if command == "SEARCH":
            return "OK", [b"4 7"]
        if args[1].startswith("(UID"):
            return "OK", [
                b'1 (UID 4 RFC822.SIZE 120 INTERNALDATE "17-Jul-2026 02:44:25 -0700")',
                b'2 (UID 7 RFC822.SIZE 99 INTERNALDATE " 1-Aug-2026 10:00:00 +0000")',
            ]
        return "OK", [(b"1 (UID 4 BODY[] {5}", b"hello"), b")"]

    def logout(self):
        self.calls.append(("LOGOUT",))


def test_imap_lists_messages_by_uid_and_reads_without_marking_them_read():
    location = ImapLocation("imaps://me@mail.example.com/Reports", {"password": "pw"}, {})
    fake = FakeImap()
    location._client = fake  # type: ignore[assignment]  # reason: inject the fake connection
    location._uidvalidity = "11"
    first, second = list(location.list())
    assert (first.path, first.size, first.fingerprint) == ("Reports/11.4.eml", 120, "11.4:120")
    assert first.modified_at.tzinfo == UTC
    assert first.modified_at.hour == 9
    assert second.path == "Reports/11.7.eml"
    assert location.read(first.path) == b"hello"
    assert ("FETCH", "4", "(BODY.PEEK[])") in fake.calls
    location.close()
    assert fake.calls[-1] == ("LOGOUT",)
    assert location.display == "imaps://me@mail.example.com/Reports"


def test_imap_needs_credentials_and_known_tls_mode():
    with pytest.raises(PhloConfigError, match="username and a password"):
        ImapLocation("imaps://mail.example.com", {}, {})
    with pytest.raises(PhloConfigError, match="unknown IMAP credential"):
        ImapLocation("imaps://me@mail.example.com", {"password": "p", "token": "t"}, {})
    with pytest.raises(PhloConfigError, match="tls"):
        ImapLocation("imap://me@mail.example.com", {"password": "p"}, {"tls": "maybe"})
    plain = ImapLocation("imap://me@mail.example.com", {"password": "p"}, {"tls": "none"})
    assert (plain.port, plain.mailbox) == (143, "INBOX")


def test_imap_refuses_a_server_without_starttls(monkeypatch):
    class NoTls(FakeImap):
        def __init__(self, host, port):
            super().__init__()

    monkeypatch.setattr("imaplib.IMAP4", NoTls)
    location = ImapLocation("imap://me@mail.example.com", {"password": "p"}, {})
    with pytest.raises(PhloConfigError, match="STARTTLS"):
        list(location.list())


def test_folder_paths_with_spaces_and_secret_options(tmp_path, monkeypatch):
    (tmp_path / "in box").mkdir()
    (tmp_path / "in box" / "a b.txt").write_text("hi")
    location = open_location("in box", None, None, SecretLookup(tmp_path), tmp_path)
    assert location.read("a b.txt") == b"hi"

    monkeypatch.setenv("MAIL_TLS", "none")
    imap = open_location(
        "imap://reports@mail.example.com/INBOX",
        {"password": "x"},
        {"tls": "${MAIL_TLS}"},
        SecretLookup(tmp_path),
    )
    assert isinstance(imap, ImapLocation)
    assert imap.tls == "none"


def test_sftp_passes_only_what_paramiko_accepts(monkeypatch):
    import fsspec.implementations.sftp as sftp

    opened = {}

    def fake(host, **kwargs):
        opened.update(host=host, **kwargs)
        return object()

    monkeypatch.setattr(sftp, "SFTPFileSystem", fake)
    FsspecLocation("sftp://partner@sftp.example.com:2222/out", {"password": "pw"}, {})
    assert opened["host"] == "sftp.example.com"
    assert opened["skip_instance_cache"] is True  # Never a connection an earlier run lost.
    assert (opened["username"], opened["password"], opened["port"]) == ("partner", "pw", 2222)
    assert not any(key.startswith("gss_") for key in opened)


def test_a_folder_may_have_brackets_in_its_name(tmp_path):
    """Read as a glob pattern, "scans [2026]" names a folder that does not exist."""
    folder = tmp_path / "scans [2026]" / "a"
    folder.mkdir(parents=True)
    (folder / "one.txt").write_text("1")
    (folder / ".part").write_text("half of a download")
    location = FsspecLocation("scans [2026]", {}, {}, root=tmp_path)
    assert [item.path for item in location.list()] == ["a/one.txt"]
    assert location.read("a/one.txt") == b"1"
