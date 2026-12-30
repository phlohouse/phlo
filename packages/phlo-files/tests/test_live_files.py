"""Live test: files dropped into a fresh lakehouse become queryable tables.

Creates a project with ``phlo init``, adds phlo-files and one declaration,
starts the stack and proves, through the query engine, that:

- a folder inside the project is catalogued and its content extracted;
- the change sensor runs the source again when a file is added, changed or
  deleted, with nobody starting a run;
- an SFTP server, the stack's own object store and an IMAP mailbox work as
  locations, with credentials from project secrets.
"""

from __future__ import annotations

import io
import smtplib
import subprocess
import time
import uuid
import zipfile
from email.message import EmailMessage
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from collections.abc import Iterator

    from phlo_testing.live import LiveProject

pytestmark = [pytest.mark.integration, pytest.mark.live]

PIPELINE = '''"""Files dropped into the project, an SFTP site, the object store and a mailbox."""

import phlo


@phlo.ingest.files(name="inbox", location="inbox", watch=10)
def inbox(file, metadata):
    """Files dropped into the project's inbox folder."""
    return {{"folder": file.path.split("/")[0]}} if "/" in file.path else None


@phlo.ingest.files(
    name="partner",
    location="sftp://partner@{sftp}/upload",
    credentials={{"password": "${{PARTNER_SFTP_PASSWORD}}"}},
    watch=False,
)
def partner():
    """Files a partner uploads over SFTP."""


@phlo.ingest.files(
    name="landing",
    location="s3://landing/incoming",
    credentials={{
        "access_key_id": "${{MINIO_ROOT_USER}}",
        "secret_access_key": "${{MINIO_ROOT_PASSWORD}}",
        "endpoint_url": "http://minio:9000",
    }},
    watch=False,
)
def landing():
    """Files landed in the lakehouse's own object store."""


@phlo.ingest.files(
    name="mail",
    location="imap://reports@{imap}:3143/INBOX",
    credentials={{"password": "${{REPORTS_MAIL_PASSWORD}}"}},
    options={{"tls": "none"}},
    watch=False,
)
def mail():
    """Messages and attachments sent to the reports mailbox."""
'''


def _docker(*args: str) -> str:
    return subprocess.run(
        ["docker", *args], check=True, capture_output=True, text=True, timeout=300
    ).stdout.strip()


def _network(project: LiveProject) -> str:
    return _docker(
        "inspect",
        "-f",
        "{{range $name, $_ := .NetworkSettings.Networks}}{{$name}} {{end}}",
        f"{project.name}-postgres-1",
    ).split()[0]


@pytest.fixture(scope="module")
def project() -> Iterator[LiveProject]:
    from phlo_testing.live import live_project

    suffix = uuid.uuid4().hex[:6]
    sftp, imap = f"files-sftp-{suffix}", f"files-imap-{suffix}"
    with live_project("files", dev=True, packages=["phlo-files"]) as project:
        project.write(
            "domains/files_sources/ingest/files_sources.py", PIPELINE.format(sftp=sftp, imap=imap)
        )
        project.write("inbox/notes.txt", "first note\n")
        project.write("inbox/people.csv", "id,name\n1,Ada\n2,Grace\n")
        project.write("inbox/reports/q1.log", "2026-12-01T10:00:00Z ERROR disk full\n")
        project.phlo("secrets", "set", "PARTNER_SFTP_PASSWORD", "--stdin", stdin="partner-pass\n")
        project.phlo("secrets", "set", "REPORTS_MAIL_PASSWORD", "--stdin", stdin="mail-pass\n")
        project.start(ready_timeout=900)
        network = _network(project)
        _docker(
            "run",
            "-d",
            "--name",
            sftp,
            "--network",
            network,
            "atmoz/sftp:alpine",
            "partner:partner-pass:::upload",
        )
        _docker(
            "run",
            "-d",
            "--name",
            imap,
            "--network",
            network,
            "-p",
            "127.0.0.1::3025",
            "-e",
            "GREENMAIL_OPTS=-Dgreenmail.setup.test.all -Dgreenmail.hostname=0.0.0.0 "
            "-Dgreenmail.users=reports:mail-pass@example.com",
            "greenmail/standalone:2.1.2",
        )
        try:
            yield project
        finally:
            subprocess.run(["docker", "rm", "-f", sftp, imap], check=False, capture_output=True)


def _query(project: LiveProject, sql: str) -> list[list[str]]:
    result = project.phlo("trino", "--", "--output-format", "TSV", "--execute", sql)
    return [line.split("\t") for line in result.stdout.strip().splitlines() if line]


def _scalar(project: LiveProject, sql: str) -> str:
    return _query(project, sql)[0][0]


def test_folder_files_are_catalogued_and_extracted(project: LiveProject) -> None:
    project.phlo("run", "--select", "files_inbox+", timeout=900)
    files = {
        row[0]: row[1:]
        for row in _query(
            project,
            "select path, status, parser, json_extract_scalar(metadata, '$.folder') "
            "from iceberg.raw.inbox_files order by path",
        )
    }
    assert files == {
        "notes.txt": ["parsed", "text", ""],
        "people.csv": ["parsed", "delimited", ""],
        "reports/q1.log": ["parsed", "log", "reports"],
    }
    assert (
        _scalar(
            project,
            "select json_extract_scalar(record, '$.name') from iceberg.raw.inbox_file_content "
            "where path = 'people.csv' and position = 2",
        )
        == "Grace"
    )
    joined = _scalar(
        project,
        "select count(*) from iceberg.raw.inbox_file_content c "
        "join iceberg.raw.inbox_files f on c.file_id = f.file_id and c.file_version = f.version",
    )
    assert joined == "4"


def test_the_sensor_reloads_changed_files_without_anyone_running_them(project: LiveProject) -> None:
    project.write("inbox/notes.txt", "second note\n")
    (project.directory / "inbox" / "people.csv").unlink()
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("inner/readme.md", "zipped text")
    (project.directory / "inbox" / "bundle.zip").write_bytes(buffer.getvalue())

    def reloaded() -> bool:
        rows = _query(
            project,
            "select count_if(path = 'people.csv' and status = 'deleted'), "
            "count_if(path = 'bundle.zip#inner/readme.md') from iceberg.raw.inbox_files",
        )
        texts = _query(
            project,
            "select count(*) from iceberg.raw.inbox_file_content where text = 'second note'",
        )
        return rows == [["1", "1"]] and texts == [["1"]]

    from phlo_testing.live import wait_until

    wait_until(reloaded, timeout=300, interval=10, describe="the sensor reloading the inbox")


def test_sftp_location_with_a_secret_password(project: LiveProject) -> None:
    sftp = next(
        name for name in _docker("ps", "--format", "{{.Names}}").split() if "files-sftp" in name
    )
    _docker("exec", sftp, "sh", "-c", "printf 'id\\n7\\n' > /home/partner/upload/batch.csv")
    project.phlo("run", "--select", "files_partner+", timeout=900)
    assert _query(project, "select path, status from iceberg.raw.partner_files") == [
        ["batch.csv", "parsed"]
    ]
    assert _scalar(project, "select record from iceberg.raw.partner_file_content") == '{"id": "7"}'


def test_object_store_location(project: LiveProject) -> None:
    import s3fs

    store = s3fs.S3FileSystem(
        key=project.exec("minio", "printenv", "MINIO_ROOT_USER").stdout.strip(),
        secret=project.secret("MINIO_ROOT_PASSWORD"),
        client_kwargs={"endpoint_url": project.url("minio", container_port=9000)},
    )
    if not store.exists("landing"):
        store.mkdir("landing")
    store.pipe("landing/incoming/hello.txt", b"hello object store\n")
    project.phlo("run", "--select", "files_landing+", timeout=900)
    assert (
        _scalar(project, "select text from iceberg.raw.landing_file_content")
        == "hello object store"
    )


def test_imap_mailbox_messages_and_attachments(project: LiveProject) -> None:
    imap = next(
        name for name in _docker("ps", "--format", "{{.Names}}").split() if "files-imap" in name
    )
    port = int(_docker("port", imap, "3025").rsplit(":", 1)[1])
    message = EmailMessage()
    message["From"] = "lab@example.com"
    message["To"] = "reports@example.com"
    message["Subject"] = "Weekly numbers"
    message.set_content("Numbers attached.")
    message.add_attachment(b"id\n1\n", maintype="text", subtype="csv", filename="numbers.csv")
    deadline = time.time() + 60
    while True:
        try:
            with smtplib.SMTP("127.0.0.1", port, timeout=10) as smtp:
                smtp.send_message(message)
            break
        except OSError:
            if time.time() > deadline:
                raise
            time.sleep(2)
    project.phlo("run", "--select", "files_mail+", timeout=900)
    rows = _query(
        project,
        "select name, parser, json_extract_scalar(metadata, '$.subject'), parent_file_id is null "
        "from iceberg.raw.mail_files order by parent_file_id nulls first",
    )
    assert rows[0][1:] == ["email", "Weekly numbers", "true"]
    assert rows[1][:2] == ["numbers.csv", "delimited"]
    assert (
        _scalar(project, "select text from iceberg.raw.mail_file_content where section = 'body'")
        == "Numbers attached."
    )
