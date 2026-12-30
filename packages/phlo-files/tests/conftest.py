"""Sample files of every built-in format, written into a temporary project."""

from __future__ import annotations

import io
import zipfile
from email.message import EmailMessage
from functools import cache
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from pathlib import Path


@cache
def make_xlsx() -> bytes:
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Orders"
    sheet.append(["id", "when"])
    sheet.append([1, "today"])
    sheet.append([None, None])
    sheet.append([2, "tomorrow"])
    workbook.properties.title = "Order book"
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


@cache
def make_pdf(text: str = "Hello PDF") -> bytes:
    """Return a one-page PDF whose page carries ``text``."""
    content = f"BT /F1 12 Tf 10 50 Td ({text}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 100] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Title (Quarterly report) /Author (Ada) >>",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(f"{number} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        out.write(f"{offset:010d} 00000 n \n".encode())
    out.write(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R /Info 6 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return out.getvalue()


@cache
def make_docx() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body><w:p><w:r><w:t>First </w:t></w:r><w:r><w:t>paragraph</w:t></w:r></w:p>"
            "<w:p/><w:p><w:r><w:t>Second</w:t></w:r></w:p></w:body></w:document>",
        )
        archive.writestr(
            "docProps/core.xml",
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Memo</dc:title>'
            "<dc:creator>Ada</dc:creator></cp:coreProperties>",
        )
    return buffer.getvalue()


@cache
def make_pptx() -> bytes:
    buffer = io.BytesIO()
    ns = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
    with zipfile.ZipFile(buffer, "w") as archive:
        for number, text in ((2, "Second slide"), (1, "Title slide")):
            archive.writestr(
                f"ppt/slides/slide{number}.xml",
                f'<p:sld {ns} xmlns:p="p"><a:p><a:r><a:t>{text}</a:t></a:r></a:p></p:sld>',
            )
    return buffer.getvalue()


@cache
def make_png() -> bytes:
    from PIL import Image

    image = Image.new("RGB", (8, 4))
    exif = Image.Exif()
    exif[0x010F] = "ACME"  # Make
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", exif=exif)
    return buffer.getvalue()


@cache
def make_eml(attachment: bytes = b"id,name\n1,alpha\n") -> bytes:
    message = EmailMessage()
    message["From"] = "ada@example.com"
    message["To"] = "ops@example.com"
    message["Subject"] = "Weekly numbers"
    message.set_content("Numbers attached.")
    message.add_alternative("<p>Numbers <b>attached</b>.</p>", subtype="html")
    message.add_attachment(attachment, maintype="text", subtype="csv", filename="numbers.csv")
    return bytes(message)


@cache
def make_zip() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("docs/readme.txt", "inside the archive")
        archive.writestr("docs/", "")
    return buffer.getvalue()


SAMPLES = {
    "notes.txt": b"line one\nline two\n",
    "app.log": b"2026-12-01T10:00:00Z ERROR disk full\n\ncontinued\n",
    "people.csv": b"id,name\n1,Ada\n\n2,2024-01-01\n",
    "items.json": b'[{"id": 1}, 2]',
    "events.jsonl": b'{"id": 1}\n\n{"id": 2}\n',
    "page.html": b"<html><head><title>Home</title><meta name='author' content='Ada'>"
    b"<script>x()</script></head><body><p>Hello</p><p>World</p></body></html>",
}


@pytest.fixture(autouse=True)
def _no_airflow_secrets(monkeypatch):
    """Keep dlt from asking Airflow about every setting.

    This workspace installs Airflow, so dlt adds it as a secrets provider. Each
    lookup then fails and is logged, which is most of a load's time here.
    """
    monkeypatch.setenv("PROVIDERS__ENABLE_AIRFLOW_SECRETS", "false")


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """A project folder with an ``inbox`` holding one file of every built-in format."""
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (tmp_path / ".phlo").mkdir()
    for name, data in SAMPLES.items():
        (inbox / name).write_bytes(data)
    (inbox / "book.xlsx").write_bytes(make_xlsx())
    (inbox / "report.pdf").write_bytes(make_pdf())
    (inbox / "memo.docx").write_bytes(make_docx())
    (inbox / "deck.pptx").write_bytes(make_pptx())
    (inbox / "photo.png").write_bytes(make_png())
    (inbox / "mail.eml").write_bytes(make_eml())
    (inbox / "bundle.zip").write_bytes(make_zip())
    (inbox / "blob.bin").write_bytes(b"\x00\x01\x02")
    return tmp_path


@pytest.fixture
def samples() -> SimpleNamespace:
    """Sample file builders, for tests that need bytes of a given format."""
    return SimpleNamespace(
        files=SAMPLES,
        xlsx=make_xlsx,
        pdf=make_pdf,
        docx=make_docx,
        pptx=make_pptx,
        png=make_png,
        eml=make_eml,
        zip=make_zip,
    )


@pytest.fixture
def lakehouse(project, monkeypatch):
    """The project's own Iceberg catalogue, which dlt loads into."""
    import dlt
    from phlo.config.env import use_project_root
    from phlo_iceberg.resource import IcebergResource
    from pyiceberg.catalog.sql import SqlCatalog

    from phlo_files.decorator import clear_file_assets

    warehouse = project / "warehouse"
    warehouse.mkdir()
    catalog = SqlCatalog(
        "files", uri=f"sqlite:///{project / 'catalog.db'}", warehouse=warehouse.as_uri()
    )
    for module in ("tables", "resource", "catalog"):
        monkeypatch.setattr(f"phlo_iceberg.{module}.get_catalog", lambda ref: catalog)
    monkeypatch.setattr(
        "phlo_dlt.decorator._resolve_table_store_capability",
        lambda runtime: (IcebergResource(), "iceberg"),
    )

    def setup_pipeline(pipeline_name, dataset_name):
        pipeline = dlt.pipeline(
            pipeline_name=pipeline_name,
            destination=dlt.destinations.filesystem(bucket_url=str(project / "bucket")),
            dataset_name=dataset_name,
            pipelines_dir=str(project / "pipelines"),
        )
        return pipeline, project / "pipelines" / pipeline_name

    monkeypatch.setattr("phlo_dlt.dlt_helpers.setup_dlt_pipeline", setup_pipeline)
    secrets = project / ".phlo" / "secrets"
    secrets.mkdir(parents=True)
    (secrets / ".env").write_text(f"PHLO_PII_HASH_KEY={'k' * 64}\nINBOX=inbox\n")
    clear_file_assets()
    with use_project_root(project):
        yield catalog
    clear_file_assets()
    catalog.engine.dispose()
