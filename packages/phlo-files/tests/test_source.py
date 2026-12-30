"""The catalogue and content stages load only what changed, and keep lineage."""

from __future__ import annotations

import json
import os
from typing import TYPE_CHECKING

import pytest

from phlo_files.locations import FsspecLocation
from phlo_files.parsers import builtin_parsers
from phlo_files.parsing import Parsed, ParserRegistry, Part
from phlo_files.source import (
    CATALOGUE_SCHEMA,
    CONTENT_SCHEMA,
    DELETED,
    PARSED,
    TOO_LARGE,
    UNPARSED,
    FilesSource,
    FilesSourceConfig,
    file_id,
)

if TYPE_CHECKING:
    from pathlib import Path


def source(project: Path, **options) -> FilesSource:
    config = FilesSourceConfig(name="docs", location="inbox", **options)
    return FilesSource(config, registry=ParserRegistry(builtin_parsers()), root=project)


def catalogue(src: FilesSource, **kwargs) -> dict[str, dict]:
    rows = {row["path"]: row for row in src.catalogue_rows(**kwargs)}
    src.commit("catalogue")
    return rows


def content(src: FilesSource, **kwargs) -> list[dict]:
    rows = list(src.content_rows(**kwargs))
    src.commit("content")
    return rows


def test_first_run_catalogues_every_file_and_child(project):
    rows = catalogue(source(project))
    assert set(rows) == {
        "app.log",
        "blob.bin",
        "book.xlsx",
        "bundle.zip",
        "bundle.zip#docs/readme.txt",
        "deck.pptx",
        "events.jsonl",
        "items.json",
        "mail.eml",
        "mail.eml#numbers.csv",
        "memo.docx",
        "notes.txt",
        "page.html",
        "people.csv",
        "photo.png",
        "report.pdf",
    }
    assert rows["blob.bin"]["status"] == UNPARSED and rows["blob.bin"]["parser"] is None
    child = rows["mail.eml#numbers.csv"]
    assert child["parent_file_id"] == rows["mail.eml"]["file_id"]
    assert child["parser"] == "delimited"
    assert json.loads(rows["report.pdf"]["metadata"])["title"] == "Quarterly report"
    assert rows["notes.txt"]["location"] == str(project / "inbox")
    for row in rows.values():
        assert set(row) == set(CATALOGUE_SCHEMA.names)
        assert row["file_id"] == file_id("docs", row["path"])


def test_content_rows_trace_back_to_the_file_version(project):
    src = source(project)
    files = catalogue(src)
    rows = content(src)
    assert {row["path"] for row in rows} >= {"report.pdf", "mail.eml#numbers.csv", "notes.txt"}
    assert "blob.bin" not in {row["path"] for row in rows}
    pdf = next(row for row in rows if row["path"] == "report.pdf")
    assert pdf["file_id"] == files["report.pdf"]["file_id"]
    assert pdf["file_version"] == files["report.pdf"]["version"]
    assert (pdf["kind"], pdf["section"], pdf["position"], pdf["text"]) == (
        "text",
        "page",
        1,
        "Hello PDF",
    )
    attachment = [row for row in rows if row["path"] == "mail.eml#numbers.csv"]
    assert json.loads(attachment[0]["record"]) == {"id": "1", "name": "alpha"}
    assert len({row["content_id"] for row in rows}) == len(rows)
    for row in rows:
        assert set(row) == set(CONTENT_SCHEMA.names)


def test_nothing_changed_means_nothing_to_load_and_no_watch_key(project):
    src = source(project)
    catalogue(src)
    content(src)
    assert src.change_key() is None
    assert catalogue(src) == {}
    assert content(src) == []


def test_changed_added_deleted_and_touched_files(project):
    src = source(project)
    catalogue(src)
    content(src)
    inbox = project / "inbox"
    (inbox / "people.csv").write_text("id,name\n1,Grace\n")
    (inbox / "new.txt").write_text("brand new")
    (inbox / "photo.png").unlink()
    os.utime(inbox / "notes.txt", (1, 1))  # touched, same bytes
    key = src.change_key()
    assert key is not None
    rows = catalogue(src)
    assert {path: row["status"] for path, row in rows.items()} == {
        "people.csv": PARSED,
        "new.txt": PARSED,
        "photo.png": DELETED,
    }
    assert rows["photo.png"]["deleted_at"] is not None
    assert src.change_key() is not None  # content is behind the catalogue
    loaded = content(src)
    assert {row["path"] for row in loaded} == {"people.csv", "new.txt"}
    assert json.loads(loaded[0]["record"] or "{}") in ({"id": "1", "name": "Grace"}, {})
    assert src.change_key() is None


def test_a_changed_container_replaces_its_children(project, samples):
    src = source(project)
    catalogue(src)
    content(src)
    (project / "inbox" / "mail.eml").write_bytes(samples.eml(b"id\n9\n"))
    rows = catalogue(src)
    assert rows["mail.eml#numbers.csv"]["status"] == PARSED
    loaded = content(src)
    assert {row["path"] for row in loaded} == {"mail.eml", "mail.eml#numbers.csv"}
    (project / "inbox" / "mail.eml").unlink()
    rows = catalogue(src)
    assert {path: row["status"] for path, row in rows.items()} == {
        "mail.eml": DELETED,
        "mail.eml#numbers.csv": DELETED,
    }


def test_failed_write_keeps_the_old_state_so_the_run_is_tried_again(project):
    src = source(project)
    first = list(src.catalogue_rows())
    src.discard("catalogue")
    again = list(src.catalogue_rows())
    assert len(again) == len(first)


def test_full_refresh_reads_every_file_again(project):
    src = source(project)
    catalogue(src)
    content(src)
    assert len(catalogue(src, full_refresh=True)) == 16
    assert content(src, full_refresh=True)


def test_include_exclude_large_files_and_part_limit(project):
    src = source(
        project,
        include=("*.csv", "*.log", "*.txt"),
        exclude=("notes.*",),
        max_file_bytes=40,
        max_parts_per_file=1,
    )
    rows = catalogue(src)
    assert set(rows) == {"people.csv", "app.log"}
    assert rows["app.log"]["status"] == TOO_LARGE
    assert "max_file_bytes" in rows["app.log"]["error"]
    loaded = content(src)
    assert [row["path"] for row in loaded] == ["people.csv"]


def test_parse_errors_are_recorded_not_fatal(project):
    (project / "inbox" / "broken.json").write_text("{not json")
    src = source(project, include=("broken.json",))
    rows = catalogue(src)
    assert rows["broken.json"]["status"] == "error"
    assert "JSONDecodeError" in rows["broken.json"]["error"]
    assert content(src) == []


def test_extraction_failure_becomes_an_error_row(project, monkeypatch):
    src = source(project, include=("notes.txt",))
    catalogue(src)
    parser = src.registry.get("text")
    monkeypatch.setattr(type(parser), "parse", lambda self, data, info: 1 / 0)
    [row] = content(src)
    assert (row["kind"], row["section"]) == ("error", "error")
    assert "ZeroDivisionError" in row["text"]


def test_hook_adds_metadata_and_hook_failure_is_recorded(project):
    def hook(file, metadata):
        return {"customer": file.path.split(".")[0]} if file.name == "notes.txt" else None

    rows = catalogue(source(project, include=("notes.txt", "people.csv"), hook=hook))
    assert json.loads(rows["notes.txt"]["metadata"])["customer"] == "notes"

    def broken(file, metadata):
        return ["not", "a", "mapping"]

    rows = catalogue(source(project, include=("notes.txt",), hook=broken), full_refresh=True)
    assert rows["notes.txt"]["status"] == "error"

    def no_arguments():
        raise AssertionError("never called")

    rows = catalogue(source(project, include=("people.csv",), hook=no_arguments), full_refresh=True)
    assert rows["people.csv"]["status"] == PARSED


def test_a_deleted_then_restored_file_is_catalogued_again(project):
    src = source(project, include=("notes.txt",))
    catalogue(src)
    data = (project / "inbox" / "notes.txt").read_bytes()
    (project / "inbox" / "notes.txt").unlink()
    assert catalogue(src)["notes.txt"]["status"] == DELETED
    assert catalogue(src) == {}
    (project / "inbox" / "notes.txt").write_bytes(data)
    assert catalogue(src)["notes.txt"]["status"] == PARSED


def test_missing_folder_fails_clearly(tmp_path):
    from phlo.exceptions import PhloConfigError

    src = FilesSource(FilesSourceConfig(name="x", location="nowhere"), root=tmp_path)
    with pytest.raises(PhloConfigError, match="does not exist"):
        list(src.catalogue_rows())


class _Blob:
    """A parser another package adds for a format nothing read before."""

    name = "blob"
    extensions = frozenset({".bin"})
    media_types: frozenset[str] = frozenset()
    priority = 0

    def __init__(self, version: str) -> None:
        self.version = version

    def parse(self, data, file):
        return Parsed(parts=[Part("text", "body", 1, text=f"read by {self.version}")])


def test_files_are_read_again_when_another_parser_reads_them(project):
    def with_parser(version: str) -> FilesSource:
        config = FilesSourceConfig(name="docs", location="inbox")
        registry = ParserRegistry([*builtin_parsers(), _Blob(version)])
        return FilesSource(config, registry=registry, root=project)

    before = source(project)
    catalogue(before), content(before)
    assert before.change_key() is None
    for version in ("1", "2"):
        now = with_parser(version)
        assert now.change_key() is not None
        assert set(catalogue(now)) == {"blob.bin"}
        assert [row["text"] for row in content(now)] == [f"read by {version}"]
        assert now.change_key() is None


def test_rows_only_an_older_parser_made_are_of_an_earlier_version(project):
    class Pages(_Blob):
        def parse(self, data, file):
            pages = 3 if self.version == "1" else 1
            return Parsed(parts=[Part("text", "page", n, text="x") for n in range(pages)])

    table: dict[str, dict] = {}
    for version in ("1", "2"):
        config = FilesSourceConfig(name="docs", location="inbox", include=("blob.bin",))
        registry = ParserRegistry([Pages(version)])
        src = FilesSource(config, registry=registry, root=project)
        current = catalogue(src)["blob.bin"]["version"]
        table |= {row["content_id"]: row for row in content(src)}
    assert len(table) == 4
    assert [row["position"] for row in table.values() if row["file_version"] == current] == [0]
    # Reading every file again changes no version, so no row is written twice.
    assert {row["version"] for row in src.catalogue_rows(full_refresh=True)} == {current}


def test_files_of_a_run_that_was_not_published_are_loaded_again(project):
    src = source(project, include=["notes.txt"])
    src.ref = "pipeline-run-a"
    first = catalogue(src), content(src)
    assert all(first)
    assert (catalogue(src), content(src)) == ({}, [])
    src.ref = "pipeline-run-b"
    assert set(catalogue(src)) == set(first[0])
    assert len(content(src)) == len(first[1])
    assert src.change_key() is not None

    reports = project / ".phlo" / "wap-reports"
    reports.mkdir(parents=True)
    (reports / "b.json").write_text(json.dumps({"status": "promoted"}))
    assert src.change_key() is None
    src.ref = None
    assert (catalogue(src), content(src)) == ({}, [])


def test_a_file_that_was_too_large_is_read_once_the_limit_allows_it(project):
    small = source(project, max_file_bytes=5, include=["notes.txt"])
    assert catalogue(small)["notes.txt"]["status"] == TOO_LARGE
    assert small.change_key() is None
    larger = source(project, include=["notes.txt"])
    assert larger.change_key() is not None
    assert catalogue(larger)["notes.txt"]["status"] == PARSED


def test_one_closed_file_does_not_keep_the_others_out(project, monkeypatch):
    read = FsspecLocation.read
    closed = {"notes.txt"}

    def guarded(self, path):
        if path in closed:
            raise PermissionError(path)
        return read(self, path)

    monkeypatch.setattr(FsspecLocation, "read", guarded)
    src = source(project, include=["notes.txt", "app.log"])
    rows = catalogue(src)
    assert (rows["notes.txt"]["status"], rows["app.log"]["status"]) == ("error", PARSED)
    assert catalogue(src) == {}
    content(src)
    # A watcher starts a run once the file opens, though its time and size stay the same.
    assert src.change_key() is None
    closed.clear()
    assert src.change_key() is not None
    assert catalogue(src)["notes.txt"]["status"] == PARSED


def test_a_file_that_goes_away_during_the_run_is_left_out(project, monkeypatch):
    def gone(self, path):
        raise FileNotFoundError(path)

    monkeypatch.setattr(FsspecLocation, "read", gone)
    assert catalogue(source(project, include=["notes.txt"])) == {}


def test_state_from_before_parser_versions_is_read_by_the_newer_parsers(project):
    src = source(project, include=["people.csv", "notes.txt"])
    catalogue(src), content(src)
    state = src._state("catalogue")
    entries = state.load()
    for entry in entries.values():
        del entry["parser_version"]
    state.save(entries)
    assert set(catalogue(src)) == {"people.csv"}
