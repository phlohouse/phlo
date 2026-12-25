"""Built-in parsers read each common format, and parser choice follows declarations."""

from __future__ import annotations

import gzip
import json
from dataclasses import dataclass
from email.message import EmailMessage

import pytest

from phlo_files.locations import media_type_for
from phlo_files.parsers import builtin_parsers, decode_text, plain, text_chunks
from phlo_files.parsing import (
    FileInfo,
    Parsed,
    ParserError,
    ParserRegistry,
    Part,
    iter_parts,
)


def parse(name: str, data: bytes) -> tuple[str, Parsed, list[Part]]:
    registry = ParserRegistry(builtin_parsers())
    info = FileInfo(path=name, name=name, media_type=media_type_for(name), size=len(data))
    parser = registry.choose(info)
    assert parser is not None, name
    parsed = parser.parse(data, info)
    return parser.name, parsed, list(parsed.parts)


def test_text_is_split_at_line_boundaries(samples):
    name, parsed, parts = parse("notes.txt", samples.files["notes.txt"])
    assert name == "text"
    assert parsed.metadata["characters"] == 18
    assert [part.text for part in parts] == ["line one\nline two"]
    chunks = list(text_chunks("a" * 10 + "\n" + "b" * 25, "text", limit=10))
    assert [len(part.text or "") for part in chunks] == [10, 10, 10, 5]
    assert [part.position for part in chunks] == [1, 2, 3, 4]


def test_log_lines_carry_timestamp_and_level(samples):
    name, parsed, parts = parse("app.log", samples.files["app.log"])
    assert name == "log"
    assert parsed.metadata == {"lines": 3}
    assert parts[0].record == {"timestamp": "2026-12-01T10:00:00Z", "level": "ERROR"}
    assert (parts[1].position, parts[1].text, parts[1].record) == (3, "continued", None)


def test_csv_rows_become_records_keyed_by_header(samples):
    name, parsed, parts = parse("people.csv", samples.files["people.csv"])
    assert name == "delimited"
    assert parsed.metadata["columns"] == ["id", "name"]
    assert [part.record for part in parts] == [
        {"id": "1", "name": "Ada"},
        {"id": "2", "name": "2024-01-01"},
    ]
    assert {part.section for part in parts} == {"rows"}


def test_tsv_and_extra_cells_and_duplicate_headers():
    _, parsed, parts = parse("t.tsv", b"a\ta\n1\t2\t3\n")
    assert parsed.metadata["columns"] == ["a", "a_2"]
    assert parts[0].record == {"a": "1", "a_2": "2", "column_3": "3"}


def test_json_lists_objects_and_lines(samples):
    _, parsed, parts = parse("items.json", samples.files["items.json"])
    assert parsed.metadata == {"format": "json", "items": 2}
    assert [part.record for part in parts] == [{"id": 1}, {"value": 2}]
    _, parsed, parts = parse("doc.json", b'{"b": 1, "a": {"c": true}}')
    assert parsed.metadata["keys"] == ["a", "b"]
    assert parts[0].section == "document"
    _, _, parts = parse("events.jsonl", samples.files["events.jsonl"])
    assert [(part.position, part.record) for part in parts] == [(1, {"id": 1}), (3, {"id": 2})]


def test_html_drops_scripts_and_reads_title_and_meta(samples):
    name, parsed, parts = parse("page.html", samples.files["page.html"])
    assert name == "html"
    assert parsed.metadata == {"title": "Home", "author": "Ada"}
    assert [part.text for part in parts] == ["Hello\nWorld"]


def test_pdf_pages_and_document_information(samples):
    name, parsed, parts = parse("report.pdf", samples.pdf())
    assert name == "pdf"
    assert parsed.metadata["pages"] == 1
    assert parsed.metadata["title"] == "Quarterly report"
    assert parsed.metadata["author"] == "Ada"
    assert [(part.section, part.position, part.text) for part in parts] == [
        ("page", 1, "Hello PDF")
    ]


def test_spreadsheet_rows_per_sheet_skip_blank_rows(samples):
    name, parsed, parts = parse("book.xlsx", samples.xlsx())
    assert name == "spreadsheet"
    assert parsed.metadata["sheets"] == ["Orders"]
    assert parsed.metadata["title"] == "Order book"
    assert [(part.section, part.position, part.record) for part in parts] == [
        ("sheet:Orders", 2, {"id": 1, "when": "today"}),
        ("sheet:Orders", 4, {"id": 2, "when": "tomorrow"}),
    ]


def test_word_paragraphs_and_properties(samples):
    name, parsed, parts = parse("memo.docx", samples.docx())
    assert name == "word"
    assert parsed.metadata == {"title": "Memo", "creator": "Ada"}
    assert [part.text for part in parts] == ["First paragraph", "Second"]


def test_slides_in_slide_order(samples):
    name, parsed, parts = parse("deck.pptx", samples.pptx())
    assert name == "slides"
    assert parsed.metadata["slides"] == 2
    assert [(part.position, part.text) for part in parts] == [
        (1, "Title slide"),
        (2, "Second slide"),
    ]


def test_image_size_and_exif(samples):
    name, parsed, parts = parse("photo.png", samples.png())
    assert name == "image"
    assert (parsed.metadata["width"], parsed.metadata["height"]) == (8, 4)
    assert parsed.metadata["exif.Make"] == "ACME"
    assert parts == []


def test_email_headers_body_and_attachments(samples):
    name, parsed, parts = parse("mail.eml", samples.eml())
    assert name == "email"
    assert parsed.metadata["subject"] == "Weekly numbers"
    assert parsed.metadata["attachments"] == 1
    assert [part.text for part in parts] == ["Numbers attached."]
    [child] = parsed.children
    assert (child.name, child.media_type, child.data) == (
        "numbers.csv",
        "text/csv",
        b"id,name\n1,alpha\n",
    )


def test_html_only_email_body_is_converted_to_text():
    from email.message import EmailMessage

    message = EmailMessage()
    message["Subject"] = "html"
    message.set_content("<p>Only <b>html</b></p>", subtype="html")
    _, _, parts = parse("m.eml", bytes(message))
    assert [part.text for part in parts] == ["Only html"]


def test_zip_members_become_children(samples):
    name, parsed, parts = parse("bundle.zip", samples.zip())
    assert name == "zip"
    assert parsed.metadata == {"members": 1, "skipped_members": 0}
    assert [(child.name, child.data) for child in parsed.children] == [
        ("docs/readme.txt", b"inside the archive")
    ]
    assert parts == []


def test_unknown_binary_has_no_parser():
    registry = ParserRegistry(builtin_parsers())
    info = FileInfo("blob.bin", "blob.bin", media_type_for("blob.bin"))
    assert registry.choose(info) is None


@dataclass(frozen=True)
class FancyCsv:
    name: str = "fancy-csv"
    version: str = "1"
    extensions: frozenset[str] = frozenset({".csv"})
    media_types: frozenset[str] = frozenset()
    priority: int = 10

    def parse(self, data: bytes, file: FileInfo) -> Parsed:
        return Parsed(metadata={"fancy": True})


def test_higher_priority_package_parser_wins_and_overrides_win_over_both():
    registry = ParserRegistry([*builtin_parsers(), FancyCsv()])
    info = FileInfo("a/people.csv", "people.csv", "text/csv")
    assert registry.choose(info).name == "fancy-csv"
    assert registry.choose(info, {"a/*.csv": "delimited"}).name == "delimited"
    assert registry.choose(info, {"people.*": "text"}).name == "text"
    with pytest.raises(ParserError, match="No file parser named 'nope'"):
        registry.choose(info, {"*.csv": "nope"})


def test_extension_match_beats_media_type_match_at_equal_priority():
    registry = ParserRegistry(builtin_parsers())
    info = FileInfo("x.log", "x.log", "text/plain")
    assert registry.choose(info).name == "log"


def test_duplicate_and_invalid_parsers_are_refused():
    with pytest.raises(ParserError, match="Two file parsers"):
        ParserRegistry([FancyCsv(), FancyCsv()])

    from phlo_files.parsing import _validate

    with pytest.raises(ParserError, match="missing"):
        _validate(object(), "test")


def test_installed_registry_loads_builtin_entry_point():
    names = ParserRegistry.installed().names()
    assert {"text", "pdf", "spreadsheet", "email", "zip", "image"} <= set(names)


def test_parts_are_capped():
    parts = (Part("text", "t", index) for index in range(10))
    assert len(list(iter_parts(parts, 3))) == 3
    assert len(list(iter_parts(iter([]), None))) == 0


def test_helpers_decode_and_make_values_json_safe():
    assert decode_text("café".encode("latin-1")) == "café"
    assert decode_text("Le café était fermé à Noël.".encode("latin-1")) == (
        "Le café était fermé à Noël."
    )
    assert decode_text("Привет, как дела? Это тест.".encode("cp1251")) == (
        "Привет, как дела? Это тест."
    )
    polish = "Zażółć gęślą jaźń, to jest zdanie po polsku."
    assert decode_text(polish.encode("cp1250")) == polish
    assert decode_text("これは日本語のテキストです。".encode("shift_jis")) == (
        "これは日本語のテキストです。"
    )
    import datetime as dt

    value = plain({"d": dt.date(2026, 1, 2), "b": b"x", "n": [1, None], 3: object})
    assert json.dumps(value)
    assert value["d"] == "2026-01-02" and value["b"] is None and value["n"] == [1, None]


def test_text_parts_use_newlines_whatever_the_line_endings():
    parts = list(text_chunks("one\r\ntwo\rthree\n", "body"))
    assert [part.text for part in parts] == ["one\ntwo\nthree"]


def test_parser_classes_from_entry_points_are_instantiated(monkeypatch):
    from phlo_files import parsing

    class EntryPoint:
        name = "acme"

        def load(self):
            return FancyCsv

    [parser] = parsing._load_entry_point(EntryPoint())
    assert isinstance(parser, FancyCsv)


def test_values_keep_the_characters_that_look_like_line_ends():
    _, _, parts = parse("events.jsonl", '{"note": "a\u2028b"}\r\n{"note": "c\x85d"}\n'.encode())
    assert [part.record for part in parts] == [{"note": "a\u2028b"}, {"note": "c\x85d"}]


def test_not_a_number_becomes_null_in_a_record():
    _, _, parts = parse("events.jsonl", b'{"litres": NaN, "all": [Infinity, 1.5]}\n')
    assert [part.record for part in parts] == [{"litres": None, "all": [None, 1.5]}]


def test_csv_with_long_cells_and_old_mac_line_endings():
    _, _, parts = parse("long.csv", b"id,note\n1," + b"x" * 200_000)
    assert len((parts[0].record or {})["note"]) == 200_000
    _, _, parts = parse("mac.csv", b"id,note\r1,a\r2,b\r")
    assert [part.record for part in parts] == [{"id": "1", "note": "a"}, {"id": "2", "note": "b"}]


def test_a_gzip_file_is_read_as_what_it_holds():
    name, parsed, parts = parse("people.csv.gz", gzip.compress(b"id\n1\n"))
    assert (name, parts) == ("gzip", [])
    assert [(child.name, child.data) for child in parsed.children] == [("people.csv", b"id\n1\n")]


def test_a_forwarded_message_is_a_child_file():
    inner = EmailMessage()
    inner["Subject"] = "the original"
    inner.set_content("hello")
    outer = EmailMessage()
    outer.set_content("see below")
    outer.add_attachment(inner)
    _, parsed, _ = parse("forward.eml", bytes(outer))
    (child,) = parsed.children
    name, original, parts = parse(child.name, child.data)
    assert (name, original.metadata["subject"], parts[0].text) == ("email", "the original", "hello")


def test_a_message_in_an_unknown_encoding_is_still_read():
    raw = b"Subject: x\r\nContent-Type: text/plain; charset=made-up\r\n\r\nhello\r\n"
    assert [part.text for part in parse("odd.eml", raw)[2]] == ["hello"]
