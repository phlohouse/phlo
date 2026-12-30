"""A table made from the CSV files in one folder, described in one readable file.

``domains/files/ingest/<table>.yml`` says which folder, what each column is and what
must always be true. Every load reads all the files, checks every row, and only
then writes, so the table always says exactly what the files say. The API and
the ingestion package read the files through this module, so a page can show the
row that stopped a load without asking the orchestrator.
"""

from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from phlo.operations.csv_upload import csv_value, inspect_csv_columns, parse_csv
from phlo.project_layout import INGEST, part_of
from phlo.yaml_reader import load_yaml
from phlo.yaml_writer import dump_yaml

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Mapping, Sequence

FOLDER = part_of("files", INGEST)
ROW_KEY = "source_row"
MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_FILES = 2_000
MAX_ROWS = 1_000_000
MAX_PROBLEMS = 100

ColumnType = Literal["string", "integer", "number", "boolean", "date"]
DateFormat = Literal["iso", "day_first", "month_first"]
Rule = Literal["file", "column", "type", "required", "unique", "minimum", "maximum", "one_of"]

_NAME = r"^[a-z_][a-z0-9_]{0,62}$"
_WHOLE = re.compile(r"^[+-]?(?:0|[1-9]\d{0,14})$")
_DECIMAL = re.compile(r"^[+-]?(?:(?:0|[1-9]\d*)(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")


class CsvColumn(BaseModel):
    """One column: where it comes from, what it is and what must be true of it."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    name: str = Field(pattern=_NAME)
    source: str = Field(alias="from", min_length=1, max_length=256)
    type: ColumnType
    dates: DateFormat | None = None
    required: bool = False
    unique: bool = False
    minimum: float | None = Field(default=None, allow_inf_nan=False)
    maximum: float | None = Field(default=None, allow_inf_nan=False)
    one_of: list[str] | None = Field(default=None, min_length=1, max_length=50)

    @model_validator(mode="after")
    def _rules_fit(self) -> CsvColumn:
        if (self.type == "date") != (self.dates is not None):
            raise ValueError(f"{self.name}: say how dates are written on a date column only.")
        if self.type not in {"integer", "number"} and (
            self.minimum is not None or self.maximum is not None
        ):
            raise ValueError(f"{self.name}: only a number can have a lowest or highest value.")
        if self.minimum is not None and self.maximum is not None and self.minimum > self.maximum:
            raise ValueError(f"{self.name}: the lowest value is above the highest.")
        if self.one_of is not None and self.type != "string":
            raise ValueError(f"{self.name}: only text can be limited to a list.")
        return self


class SetAside(BaseModel):
    """A row left out of the table until its file is corrected."""

    model_config = ConfigDict(extra="forbid")

    file: str = Field(min_length=1, max_length=255)
    row: int = Field(ge=2)
    # The row as it was. A corrected file no longer matches, so the row counts again.
    digest: str = Field(pattern=r"^[a-f0-9]{16}$")


class CsvTable(BaseModel):
    """What ``domains/files/ingest/<table>.yml`` holds."""

    model_config = ConfigDict(extra="forbid")

    table: str = Field(pattern=r"^[a-z][a-z0-9_]{0,62}$")
    folder: str = Field(min_length=1, max_length=500)
    owner: str | None = None
    schedule: str | None = None
    # A new file is due this often. Alerts say so when none arrives.
    expect_within_hours: int | None = Field(default=None, ge=1, le=24 * 366)
    columns: list[CsvColumn] = Field(min_length=1, max_length=100)
    left_out: list[str] = Field(default_factory=list, max_length=100)
    set_aside: list[SetAside] = Field(default_factory=list, max_length=1000)

    @model_validator(mode="after")
    def _columns_are_distinct(self) -> CsvTable:
        names = [column.name for column in self.columns]
        sources = [column.source for column in self.columns] + self.left_out
        if len(set(names)) != len(names) or len(set(sources)) != len(sources):
            raise ValueError("Every column needs a name of its own.")
        if any(name == ROW_KEY or name.startswith(("_phlo_", "_dlt_")) for name in names):
            raise ValueError(f"phlo keeps the names {ROW_KEY}, _phlo_* and _dlt_* for itself.")
        return self


@dataclass(frozen=True, slots=True)
class Problem:
    """One thing that stops the files from being loaded."""

    file: str
    row: int | None
    column: str | None
    rule: Rule
    message: str
    values: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class CsvFile:
    """One file in the folder, as it was read."""

    name: str
    byte_count: int
    checksum: str
    modified: float
    rows: int
    new_columns: tuple[str, ...] = ()


@dataclass(slots=True)
class CsvContents:
    """Everything the folder holds: typed rows, and whatever stops them loading."""

    files: list[CsvFile] = field(default_factory=list)
    rows: list[dict[str, Any]] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)
    problem_count: int = 0
    # Rows with something wrong, each counted once however many things are wrong with it.
    bad_rows: set[tuple[str, int]] = field(default_factory=set)
    set_aside: int = 0

    def add(self, problem: Problem) -> None:
        self.problem_count += 1
        if problem.row is not None:
            self.bad_rows.add((problem.file, problem.row))
        if len(self.problems) < MAX_PROBLEMS:
            self.problems.append(problem)


class CsvTableError(ValueError):
    """The files break a rule, so nothing was written."""


def contract_path(table: str) -> Path:
    """Where a table's description lives, relative to the project."""
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,62}", table):
        raise ValueError("A table name starts with a letter and has only a-z, 0-9 and _.")
    return FOLDER / f"{table}.yml"


def read_contract(path: Path) -> CsvTable:
    """Read a table's description."""
    return CsvTable.model_validate(load_yaml(path.read_text(encoding="utf-8")))


def contract_text(spec: CsvTable) -> str:
    """The description as it is written to the project: only what someone chose."""
    value = spec.model_dump(by_alias=True, exclude_defaults=True, mode="json")
    for column in value["columns"]:
        for name in ("minimum", "maximum"):
            if name in column and float(column[name]).is_integer():
                column[name] = int(column[name])
    return dump_yaml(value)


def folder_path(root: Path, spec: CsvTable) -> Path:
    """The folder the files are in; it has to be inside the project."""
    folder = root / spec.folder
    if Path(spec.folder).is_absolute() or not folder.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"The folder {spec.folder} is outside the project.")
    return folder


def _paths(root: Path, spec: CsvTable) -> list[Path]:
    folder = folder_path(root, spec)
    if not folder.is_dir():
        return []
    found = sorted(
        path
        for path in folder.iterdir()
        if path.suffix.lower() == ".csv" and not path.name.startswith(".") and path.is_file()
    )
    for path in found:
        if not path.resolve().is_relative_to(folder.resolve()):
            raise ValueError(f"{path.name} points outside {spec.folder}.")
    if len(found) > MAX_FILES:
        raise ValueError(f"{spec.folder} holds more than {MAX_FILES:,} files.")
    return found


@dataclass(frozen=True, slots=True)
class FilesLate:
    """No new file arrived in the time that someone expects one."""

    # When the newest file was saved, or the table was described if it has none.
    since: datetime
    has_files: bool


def files_late(root: Path, spec: CsvTable, now: datetime) -> FilesLate | None:
    """Whether a new file is overdue. Reads no file, only when each was saved."""
    if spec.expect_within_hours is None:
        return None
    saved = [path.stat().st_mtime for path in _paths(root, spec)]
    newest = max(saved) if saved else (root / contract_path(spec.table)).stat().st_mtime
    since = datetime.fromtimestamp(newest, UTC)
    if now - since < timedelta(hours=spec.expect_within_hours):
        return None
    return FilesLate(since, bool(saved))


def row_digest(values: Sequence[str]) -> str:
    """Tell a row that was set aside from the corrected one."""
    return hashlib.sha256("\x1f".join(values).encode()).hexdigest()[:16]


def _number(value: float) -> str:
    return f"{int(value):,}" if float(value).is_integer() else f"{value:,}"


def _broken_rules(column: CsvColumn, value: Any) -> Iterator[tuple[Rule, str]]:
    if value is None:
        if column.required:
            yield "required", f"{column.name} is empty."
        return
    if column.minimum is not None and value < column.minimum:
        yield "minimum", f"{column.name} is {value}, below {_number(column.minimum)}."
    if column.maximum is not None and value > column.maximum:
        yield "maximum", f"{column.name} is {value}, above {_number(column.maximum)}."
    if column.one_of is not None and value not in column.one_of:
        yield "one_of", f"{column.name} is {value!r}, which is not one of the values it may be."


def _typed(column: CsvColumn, text: str) -> Any:
    choice = {"type": column.type, "nullable": True, "date_format": column.dates or "iso"}
    value = csv_value(text, choice)
    return date.fromisoformat(value) if column.type == "date" and value else value


class _Reader:
    def __init__(self, spec: CsvTable) -> None:
        self.spec = spec
        self.contents = CsvContents()
        self._seen: dict[str, dict[Any, tuple[str, int]]] = {
            column.name: {} for column in spec.columns if column.unique
        }
        self._aside = {(item.file, item.row): item.digest for item in spec.set_aside}

    def read(self, path: Path) -> None:
        info = path.stat()
        if info.st_size > MAX_FILE_BYTES:
            size = MAX_FILE_BYTES // 1024 // 1024
            self._file(path.name, info, b"", 0)
            self.contents.add(
                Problem(path.name, None, None, "file", f"The file is bigger than {size} MB.")
            )
            return
        data = path.read_bytes()
        header, records, errors = parse_csv(data)
        known = {column.source for column in self.spec.columns}
        new = tuple(name for name in header if name not in known | set(self.spec.left_out))
        self._file(path.name, info, data, len(records), new)
        for error in errors:
            self.contents.add(Problem(path.name, None, None, "file", error))
        missing = [column for column in self.spec.columns if column.source not in header]
        for column in missing if not errors else ():
            self.contents.add(
                Problem(
                    path.name,
                    None,
                    column.name,
                    "column",
                    f"The file has no column called {column.source}.",
                )
            )
        if errors or missing:
            return
        if len(self.contents.rows) + len(records) > MAX_ROWS:
            raise ValueError(f"The files hold more than {MAX_ROWS:,} rows.")
        places = [(column, header.index(column.source)) for column in self.spec.columns]
        for number, record in enumerate(records, start=2):
            if (digest := self._aside.get((path.name, number))) and digest == row_digest(record):
                self.contents.set_aside += 1
                continue
            self._row(path.name, number, record, places)

    def _file(
        self, name: str, info: Any, data: bytes, rows: int, new: tuple[str, ...] = ()
    ) -> None:
        checksum = hashlib.sha256(data).hexdigest()
        self.contents.files.append(CsvFile(name, info.st_size, checksum, info.st_mtime, rows, new))

    def _row(
        self, file: str, number: int, record: list[str], places: list[tuple[CsvColumn, int]]
    ) -> None:
        row: dict[str, Any] = {}
        broken: list[tuple[str, Rule, str]] = []
        for column, index in places:
            try:
                value = _typed(column, record[index])
            except ValueError as exc:
                broken.append((column.name, "type", f"{column.name} is {record[index]!r}. {exc}"))
                continue
            row[column.name] = value
            broken += [(column.name, *rule) for rule in _broken_rules(column, value)]
            if column.unique and value is not None:
                first = self._seen[column.name].setdefault(value, (file, number))
                if first != (file, number):
                    where = f"row {first[1]}" + (f" of {first[0]}" if first[0] != file else "")
                    broken.append(
                        (column.name, "unique", f"{column.name} {value} is also on {where}.")
                    )
        if broken:
            values = {column.name: record[index] for column, index in places}
            for name, rule, message in broken:
                self.contents.add(Problem(file, number, name, rule, message, values))
            return
        row[ROW_KEY] = f"{file}:{number}"
        self.contents.rows.append(row)


def read_csv_table(root: Path, spec: CsvTable) -> CsvContents:
    """Read every file of the table and check every row, writing nothing."""
    reader = _Reader(spec)
    for path in _paths(root, spec):
        reader.read(path)
    return reader.contents


def rows_to_load(root: Path, spec: CsvTable) -> list[dict[str, Any]]:
    """The rows to write, or an error that names the first row that broke a rule."""
    contents = read_csv_table(root, spec)
    if not contents.problem_count:
        if not contents.rows:
            # Emptying the table without a word would look like the data was lost.
            raise CsvTableError(f"{spec.folder}: there are no rows to load. Nothing was saved.")
        return contents.rows
    first = contents.problems[0]
    where = first.file if first.row is None else f"{first.file}, row {first.row}"
    more = contents.problem_count - 1
    also = "" if not more else f" There {'is' if more == 1 else 'are'} {more:,} more like it."
    raise CsvTableError(f"{where}: {first.message}{also} Nothing was saved.")


# -- Working out what a file holds ---------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Question:
    """Something about a file only a person can say."""

    kind: Literal["date_order", "empty_column"]
    column: str
    example: str | None = None
    day_first: str | None = None
    month_first: str | None = None
    likely: DateFormat | None = None


def _name(source: str, index: int, used: set[str]) -> str:
    name = re.sub(r"[^a-z0-9_]+", "_", source.casefold()).strip("_")[:60]
    base = name if name and not name[0].isdigit() else f"column_{index + 1}"
    name, number = base, 1
    while name in used or name == ROW_KEY:
        name, number = f"{base}_{number}", number + 1
    return name


def _likely_order(values: Iterable[str]) -> DateFormat:
    """Dates in one file sit close together, so the reading that spreads them less is likelier."""
    spans = {}
    texts = list(values)
    for order in ("day_first", "month_first"):
        days = [
            date.fromisoformat(csv_value(text, _choice("date", order))).toordinal()
            for text in texts
        ]
        spans[order] = max(days) - min(days)
    return "month_first" if spans["month_first"] < spans["day_first"] else "day_first"


def _which_order(column: str, values: Sequence[str], likely: DateFormat | None) -> Question | None:
    """Ask with a date the two readings disagree on; 02/02 is the same day in both."""
    for text in values:
        first = csv_value(text, _choice("date", "day_first"))
        second = csv_value(text, _choice("date", "month_first"))
        if first != second:
            return Question("date_order", column, text, first, second, likely)
    return None


def _choice(kind: ColumnType, dates: str = "iso") -> dict[str, Any]:
    return {"type": kind, "nullable": True, "date_format": dates}


def _date_order(seen: Mapping[str, Any] | None) -> DateFormat | Literal["ambiguous"] | None:
    if seen is None or seen["invalid"]:
        return None
    if seen["day_first"] and seen["month_first"]:
        return None
    if seen["day_first"]:
        return "day_first"
    if seen["month_first"]:
        return "month_first"
    return "ambiguous" if seen["ambiguous"] else "iso"


def _is_number(value: str) -> bool:
    """Whether a number keeps every digit of ``value``; it holds about fifteen."""
    digits = re.sub(r"[eE].*|\D", "", value)
    return bool(_DECIMAL.fullmatch(value)) and len(digits) <= 15 and math.isfinite(float(value))


def _plain_type(values: Sequence[str]) -> ColumnType:
    if all(_WHOLE.fullmatch(value) for value in values):
        return "integer"
    if all(_is_number(value) for value in values):
        return "number"
    if all(value.casefold() in {"true", "false"} for value in values):
        return "boolean"
    return "string"


def suggest_columns(
    header: Sequence[str], rows: Sequence[Sequence[str]]
) -> tuple[list[CsvColumn], list[Question]]:
    """Work out each column's name and type, and what has to be asked.

    A column is only given a type every one of its values fits. Numbers written
    with a leading zero, such as phone numbers and codes, stay text.
    """
    seen = {
        item["column"]: item["dates"]
        for item in inspect_csv_columns(list(header), [list(row) for row in rows])
    }
    columns: list[CsvColumn] = []
    questions: list[Question] = []
    for index, source in enumerate(header):
        values = [row[index] for row in rows if row[index]]
        name = _name(source, index, {column.name for column in columns})
        kind: ColumnType = "string"
        order: DateFormat | None = None
        if not values:
            questions.append(Question("empty_column", source))
        elif found := _date_order(seen.get(source)):
            kind, order = "date", found if found != "ambiguous" else _likely_order(values)
            if found == "ambiguous" and (question := _which_order(source, values, order)):
                questions.append(question)
        else:
            kind = _plain_type(values)
        columns.append(CsvColumn(name=name, source=source, type=kind, dates=order))
    return columns, questions


# -- Checks worth having -------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CheckIdea:
    """A rule the rows keep today, with what was seen in them."""

    column: str
    rule: Rule
    value: float | list[str] | None
    worth_it: bool
    rows: int
    seen: float | int | None = None


def _round_above(value: float) -> float:
    """A round number comfortably above ``value``: 299.10 gives 500."""
    if value <= 0:
        return 0
    size = 10 ** math.floor(math.log10(value))
    for step in (1, 2, 5, 10, 20):
        if step * size >= value * 1.2:
            return float(step * size)
    return float(20 * size)


def _is_key(column: CsvColumn, values: Sequence[Any], position: int) -> bool:
    if column.type not in {"integer", "string"} or len(set(values)) != len(values):
        return False
    return position == 0 or column.name == "id" or column.name.endswith(("_id", "_number", "_ref"))


def suggest_checks(spec: CsvTable, rows: Sequence[Mapping[str, Any]]) -> list[CheckIdea]:
    """Suggest rules that are true of every row now, the most telling first."""
    if not rows:
        return []
    count = len(rows)
    ideas: list[CheckIdea] = []
    limits: list[CheckIdea] = []
    keys: list[CheckIdea] = []
    for position, column in enumerate(spec.columns):
        values = [row[column.name] for row in rows if row[column.name] is not None]
        if len(values) == count and _is_key(column, values, position):
            keys.append(CheckIdea(column.name, "unique", None, not keys, count, count))
            continue
        if len(values) == count:
            ideas.append(CheckIdea(column.name, "required", None, True, count, count))
        if not values:
            continue
        if column.type in {"integer", "number"} and min(values) >= 0:
            ideas.append(CheckIdea(column.name, "minimum", 0, True, count, min(values)))
            limits.append(
                CheckIdea(
                    column.name, "maximum", _round_above(max(values)), False, count, max(values)
                )
            )
        if column.type == "string":
            kinds = sorted(set(values))
            if 2 <= len(kinds) <= 12 and len(kinds) * 5 <= count:
                limits.append(CheckIdea(column.name, "one_of", kinds, False, count, len(kinds)))
    return [*keys, *ideas, *limits]
