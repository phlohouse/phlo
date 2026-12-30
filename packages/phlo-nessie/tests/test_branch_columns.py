"""The columns that somebody chose reach the merge exactly as chosen, or not at all."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from phlo.capabilities.table_branches import (
    BranchedColumn,
    BranchMoved,
    BranchPoint,
    BranchRefused,
    ColumnChoice,
    ColumnDifference,
    TableDifference,
)

from phlo_nessie import branch_columns
from phlo_nessie.table_branches import NessieBranches

pytestmark = pytest.mark.anyio

SOURCE = BranchPoint("staging-source", "source-hash", "BRANCH")
TARGET = BranchPoint("staging-target", "target-hash", "BRANCH")


class FakeType:
    is_primitive = True

    def __init__(self, name: str) -> None:
        self.name = name

    def __str__(self) -> str:
        return self.name


def field(field_id: int, name: str, type_name: str) -> SimpleNamespace:
    return SimpleNamespace(
        field_id=field_id,
        name=name,
        field_type=FakeType(type_name),
        required=False,
        doc=None,
    )


class FakeUpdate:
    def __init__(self, table: FakeTable) -> None:
        self.table = table

    def __enter__(self) -> FakeUpdate:
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def delete_column(self, name: str) -> None:
        self.table.fields = [item for item in self.table.fields if item.name != name]

    def add_column(self, name: str, field_type: FakeType, **kwargs: object) -> None:
        next_id = max((item.field_id for item in self.table.fields), default=0) + 1
        self.table.fields.append(
            SimpleNamespace(
                field_id=next_id,
                name=name,
                field_type=field_type,
                required=kwargs.get("required", False),
                doc=kwargs.get("doc"),
            )
        )

    def update_column(self, name: str, **kwargs: object) -> None:
        item = next(item for item in self.table.fields if item.name == name)
        for attribute, value in kwargs.items():
            if value is not None:
                setattr(item, attribute, value)

    def make_column_optional(self, name: str) -> None:
        self.update_column(name, required=False)


class FakeTable:
    def __init__(self, fields: list[SimpleNamespace]) -> None:
        self.fields = fields
        self.metadata_location = ""

    def schema(self) -> SimpleNamespace:
        return SimpleNamespace(fields=self.fields)

    def update_schema(self, **_kwargs: object) -> FakeUpdate:
        return FakeUpdate(self)


def content(*, content_id: str = "table-id", snapshot: int = 7) -> dict[str, object]:
    return {
        "type": "ICEBERG_TABLE",
        "id": content_id,
        "snapshotId": snapshot,
        "metadataLocation": "s3://warehouse/metadata.json",
    }


class FakeNessie:
    """Answers for two branches, and for the scratch branches made from them."""

    def __init__(
        self, *, on_source: dict[str, Any] | None = None, on_target: dict[str, Any] | None = None
    ) -> None:
        self.on_source = on_source or content()
        self.on_target = on_target or content()
        self.resolved = {**self.on_target, "metadataLocation": "s3://warehouse/resolved.json"}
        self.merged = self.resolved
        self.scratch: dict[str, str] = {}
        self.deleted: list[str] = []
        self.paths: list[str] = []

    async def __call__(self, method: str, path: str, *, body: Any = None, **_kwargs: Any) -> Any:
        self.paths.append(path)
        if "/contents/" in path:
            if "staging-source@" in path:
                return {"content": self.on_source}
            if "@merged-hash" in path:
                return {"content": self.merged}
            return {"content": self.on_target if "staging-target@" in path else self.resolved}
        if method == "POST":
            self.scratch[body["name"]] = body["hash"]
            return {}
        name = path.rsplit("/", 1)[1]
        if method == "DELETE":
            self.deleted.append(name)
            del self.scratch[name]
            return {}
        if name not in self.scratch:
            return None
        return {"name": name, "type": "BRANCH", "hash": "resolved-hash"}


@pytest.fixture
def branches() -> NessieBranches:
    return NessieBranches("http://nessie.invalid")


def answer_with(monkeypatch: pytest.MonkeyPatch, nessie: FakeNessie) -> FakeNessie:
    monkeypatch.setattr(NessieBranches, "_ask", staticmethod(nessie))
    return nessie


def install_tables(monkeypatch: pytest.MonkeyPatch) -> FakeTable:
    ours = FakeTable([field(1, "id", "long"), field(2, "status", "string")])
    theirs = FakeTable([field(1, "id", "long"), field(2, "status", "long")])
    both = iter((ours, theirs))

    def load(ref: str, names: Any) -> dict[str, FakeTable]:
        assert ref.startswith("phlo-schema-resolution-")
        return dict.fromkeys(names, next(both))

    monkeypatch.setattr(branch_columns, "_load", load)
    return theirs


def choice(**columns: Any) -> list[ColumnChoice]:
    return [ColumnChoice("sales.orders", columns)]


@pytest.mark.parametrize("columns", [{}, {"status": "source", "extra": "target"}])
async def test_every_different_column_needs_one_choice(monkeypatch, branches, columns) -> None:
    install_tables(monkeypatch)
    nessie = answer_with(monkeypatch, FakeNessie())
    with pytest.raises(BranchRefused, match="exactly match"):
        await branches.prepare_columns(SOURCE, TARGET, choice(**columns))
    # The branches for the choice are gone again.
    assert nessie.scratch == {} and len(nessie.deleted) == 2


@pytest.mark.parametrize("choices", [[], choice() * 2], ids=["none", "twice"])
async def test_a_table_is_chosen_once(branches, choices) -> None:
    with pytest.raises(BranchRefused, match="unique"):
        await branches.prepare_columns(SOURCE, TARGET, choices)


@pytest.mark.parametrize(
    ("on_source", "on_target"),
    [
        (content(content_id="one"), content(content_id="two")),
        (content(snapshot=7), content(snapshot=8)),
    ],
    ids=["another table", "other rows"],
)
async def test_only_a_table_with_the_same_rows_can_mix_columns(
    monkeypatch, branches, on_source, on_target
) -> None:
    answer_with(monkeypatch, FakeNessie(on_source=on_source, on_target=on_target))
    with pytest.raises(BranchMoved):
        await branches.prepare_columns(SOURCE, TARGET, choice(status="source"))


async def test_the_chosen_columns_go_to_nessie_as_content(monkeypatch, branches) -> None:
    chosen = install_tables(monkeypatch)
    nessie = answer_with(monkeypatch, FakeNessie())

    prepared = await branches.prepare_columns(SOURCE, TARGET, choice(status="source"))

    assert [str(item.field_type) for item in chosen.fields] == ["long", "string"]
    assert prepared.key_merge_modes == (
        {
            "key": {"elements": ["sales", "orders"]},
            "mergeBehavior": "NORMAL",
            "expectedTargetContent": nessie.on_target,
            "resolvedContent": nessie.resolved,
        },
    )
    assert set(nessie.scratch) == set(prepared.scratch)
    await prepared.close()
    assert nessie.scratch == {} and len(nessie.deleted) == 2


async def test_the_merged_branch_is_read_to_see_that_it_took_the_columns(
    monkeypatch, branches
) -> None:
    install_tables(monkeypatch)
    nessie = answer_with(monkeypatch, FakeNessie())
    prepared = await branches.prepare_columns(SOURCE, TARGET, choice(status="source"))
    merged = BranchPoint(TARGET.name, "merged-hash", "BRANCH")

    await prepared.confirm(merged)
    assert nessie.paths[-1].endswith("staging-target@merged-hash/contents/sales.orders")

    nessie.merged = {**nessie.on_target, "metadataLocation": "s3://warehouse/other.json"}
    with pytest.raises(BranchMoved, match="did not apply"):
        await prepared.confirm(merged)


@pytest.mark.parametrize("name", ["", "gold.", ".orders", "gold..orders"])
async def test_a_table_name_has_no_empty_parts(branches, name) -> None:
    with pytest.raises(BranchRefused):
        await branches.compare_columns(SOURCE, TARGET, name)


async def test_only_the_columns_that_differ_are_listed(monkeypatch, branches) -> None:
    answer_with(monkeypatch, FakeNessie())
    sample, potency = field(1, "sample_id", "string"), field(2, "potency", "double")

    def load(ref: str, names: Any) -> dict[str, FakeTable]:
        table = FakeTable([sample, potency] if ref == SOURCE.name else [sample])
        table.metadata_location = "s3://warehouse/metadata.json"
        return dict.fromkeys(names, table)

    monkeypatch.setattr(branch_columns, "_load", load)
    found = (ColumnDifference("potency", BranchedColumn(2, "potency", "double", False), None),)
    assert await branches.compare_columns(SOURCE, TARGET, "silver.results") == TableDifference(
        found, same_rows=True
    )
    # Two tables of one name can share a snapshot's number, and still have rows of their own.
    answer_with(monkeypatch, FakeNessie(on_target=content(content_id="another")))
    assert await branches.compare_columns(SOURCE, TARGET, "silver.results") == TableDifference(
        found, same_rows=False
    )


def test_columns_are_read_from_exactly_the_file_that_nessie_names(monkeypatch) -> None:
    table = FakeTable([field(1, "potency", "double")])
    table.metadata_location = "s3://warehouse/pinned.json"
    monkeypatch.setattr(branch_columns, "_load", lambda _ref, names: dict.fromkeys(names, table))

    def read(**content: str) -> Any:
        return branch_columns._columns_at("prod-feature", "silver.results", content)

    found = read(type="ICEBERG_TABLE", metadataLocation="s3://warehouse/pinned.json")
    assert found["potency"]["field_id"] == 1
    with pytest.raises(BranchMoved, match="no longer matches"):
        read(type="ICEBERG_TABLE", metadataLocation="s3://warehouse/other.json")
    with pytest.raises(BranchMoved, match="location is unavailable"):
        read(type="ICEBERG_TABLE")
    with pytest.raises(BranchMoved, match="requires Iceberg"):
        read(type="ICEBERG_VIEW")
