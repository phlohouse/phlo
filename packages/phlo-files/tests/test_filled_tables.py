"""A parser named in ``parsers=`` fills tables of its own, whole and all or nothing."""

from __future__ import annotations

import io
import zipfile
from types import SimpleNamespace
from typing import ClassVar

import phlo
import pyarrow as pa
import pytest
from phlo.capabilities.specs import MaterializeResult
from phlo.exceptions import PhloConfigError
from phlo.logging import get_logger

from phlo_files import FilledTable, Parsed
from phlo_files.decorator import clear_file_assets, get_file_assets
from phlo_files.parsers import builtin_parsers
from phlo_files.parsing import ParserRegistry


class Tills:
    """Reads ``item=amount`` lines into the table ``tills``, or the one of a chosen shop."""

    extensions: frozenset[str] = frozenset()
    media_types: frozenset[str] = frozenset()
    priority = 0
    version = "1"
    also: ClassVar[dict[str, str]] = {}

    def __init__(self, table: str = "tills", columns: tuple[str, str] = ("item", "amount")) -> None:
        self.name = "tills" if table == "tills" else f"tills:{table}"
        self.columns = columns
        schema = pa.schema(
            [(columns[0], pa.string()), (columns[1], pa.int64())]
            + [(name, pa.string()) for name in self.also]
        )
        self.tables = (FilledTable(table, schema),)

    def choose(self, table: str) -> Tills:
        return Tills(table)

    def parse(self, data: bytes, file) -> Parsed:
        lines = [line.split("=") for line in data.decode().split()]
        found = [
            dict(zip(self.columns, (item, int(n)), strict=True)) | self.also for item, n in lines
        ]
        return Parsed(tables={self.tables[0].name: found})


@pytest.fixture
def shop(lakehouse, project, monkeypatch):
    """A lakehouse whose inbox holds the takings of two days."""
    monkeypatch.setattr(
        ParserRegistry, "installed", lambda: ParserRegistry([*builtin_parsers(), Tills()])
    )
    for path in (project / "inbox").iterdir():
        path.unlink()
    inbox = project / "inbox"
    (inbox / "mon.till").write_text("tea=3 cake=5")
    (inbox / "tue.till").write_text("tea=4")
    return SimpleNamespace(catalog=lakehouse, inbox=inbox)


def declare(name: str = "shop", **options):
    options = {"parsers": {"*.till": "tills"}, "include": ["*.till"], **options}
    phlo.ingest.files(name=name, location="inbox", **options)(lambda: None)


def load() -> str:
    for key in ("files_shop", "files_tills"):
        [spec] = [spec for spec in get_file_assets() if spec.key == key]
        runtime = SimpleNamespace(
            run_id=f"run-{key}",
            partition_key=None,
            tags={"phlo/ref": "main", "phlo/project_id": "files-test"},
            resources={},
            logger=get_logger("files-test"),
        )
        [result] = [r for r in spec.run.fn(runtime) if isinstance(r, MaterializeResult)]
    return result.status


def rows(shop, table: str) -> list[dict]:
    namespace = next(iter(shop.catalog.list_namespaces()))[0]
    return shop.catalog.load_table(f"{namespace}.{table}").scan().to_arrow().to_pylist()


def takings(shop) -> list[tuple]:
    found = rows(shop, "tills")
    return sorted((row["file_path"], row["file_row"], row["item"], row["amount"]) for row in found)


def changed() -> bool:
    return get_file_assets()[0].run.watch.fn() is not None


def test_the_table_holds_what_the_files_say_now(shop):
    declare()
    assert load() == "success"
    assert takings(shop) == [
        ("mon.till", 1, "tea", 3),
        ("mon.till", 2, "cake", 5),
        ("tue.till", 1, "tea", 4),
    ]
    assert not changed()

    (shop.inbox / "mon.till").write_text("tea=30")
    (shop.inbox / "tue.till").unlink()
    (shop.inbox / "wed.till").write_text("bun=1")
    assert changed()
    load()
    assert takings(shop) == [("mon.till", 1, "tea", 30), ("wed.till", 1, "bun", 1)]
    assert not changed()


def test_a_row_names_the_version_of_its_file_in_the_catalogue(shop):
    declare()
    load()
    versions = {row["path"]: row["version"] for row in rows(shop, "shop_files")}
    for row in rows(shop, "tills"):
        assert row["file_version"].startswith(versions[row["file_path"]].split("-")[0])


def test_one_file_that_cannot_be_read_leaves_the_table_as_it_was(shop):
    declare()
    load()
    before = takings(shop)
    (shop.inbox / "mon.till").write_text("tea=lots")
    (shop.inbox / "wed.till").write_text("bun=1")
    with pytest.raises(PhloConfigError, match="tills was not loaded: mon.till: .*'lots'"):
        load()
    assert takings(shop) == before
    (shop.inbox / "mon.till").write_text("tea=9")
    load()
    assert takings(shop) == [
        ("mon.till", 1, "tea", 9),
        ("tue.till", 1, "tea", 4),
        ("wed.till", 1, "bun", 1),
    ]


def test_files_without_rows_empty_the_table_and_no_files_leave_it(shop):
    declare()
    load()
    for path in shop.inbox.iterdir():
        path.write_text("")
    load()
    assert takings(shop) == []
    for path in shop.inbox.iterdir():
        path.unlink()
    with pytest.raises(PhloConfigError, match="none of its files are left"):
        load()


def test_a_column_that_the_parser_gains_is_added_to_the_table(shop):
    declare()
    load()
    clear_file_assets()
    Tills.also = {"till": "one"}
    try:
        declare()
        status = load()
    finally:
        Tills.also = {}
    assert status == "success"
    assert {row["till"] for row in rows(shop, "tills")} == {"one"}


def test_an_empty_folder_loads_nothing(shop):
    for path in shop.inbox.iterdir():
        path.unlink()
    declare()
    assert load() == "no_data"


def test_files_in_an_archive_fill_the_table_too(shop):
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as out:
        out.writestr("thu.till", "pie=2")
        out.writestr("fri.till", "pie=6")
    (shop.inbox / "late.zip").write_bytes(archive.getvalue())
    declare(include=["*.till", "*.zip"])
    load()
    assert [row for row in takings(shop) if row[2] == "pie"] == [
        ("late.zip#fri.till", 1, "pie", 6),
        ("late.zip#thu.till", 1, "pie", 2),
    ]


def test_the_content_asset_is_there_only_while_something_can_fill_it(shop):
    declare()
    declare("mixed", parsers={"*.till": "tills:market"}, include=["*"])
    by_key = {spec.key: spec for spec in get_file_assets()}
    assert set(by_key) == {
        "files_shop",
        "files_tills",
        "files_mixed",
        "files_mixed_content",
        "files_market",
    }
    assert by_key["files_shop"].run.watch.with_assets == ("files_tills",)
    assert by_key["files_market"].deps == ["files_mixed"]
    assert by_key["files_market"].metadata["table_name"] == "market"


def test_pii_is_hidden_in_a_table_that_a_parser_fills(shop):
    declare(pii={"item": "redact"})
    load()
    assert {row["item"] for row in rows(shop, "tills")} == {"[REDACTED]"}


@pytest.mark.parametrize(
    ("parsers", "message"),
    [
        ({"*.a": "tills:market", "*.b": "tills:shop_files"}, "fill the table shop_files twice"),
        ({"*.a": "nothing:x"}, "No file parser named 'nothing:x'"),
        ({"*.a": "delimited:x"}, "No file parser named 'delimited:x'"),
    ],
)
def test_tables_that_cannot_be_filled_are_refused(shop, parsers, message):
    with pytest.raises(PhloConfigError, match=message):
        declare(parsers=parsers)


def test_a_column_that_phlo_fills_is_refused(shop, monkeypatch):
    monkeypatch.setattr(
        ParserRegistry, "installed", lambda: ParserRegistry([Tills("tills", ("file_path", "n"))])
    )
    with pytest.raises(PhloConfigError, match="tills cannot have a column 'file_path'"):
        declare()


def test_two_sources_cannot_have_the_same_asset(shop):
    declare()
    declare()
    with pytest.raises(PhloConfigError, match="other and shop both have the asset files_tills"):
        declare("other")
    with pytest.raises(PhloConfigError, match="tills and shop both have the asset files_tills"):
        declare("tills", parsers={"*.till": "tills:market"})
