"""Why runs fail, one reason at a time.

One broken thing usually fails many runs: a source that stops answering fails
every table that reads from it. A list of runs shows that as dozens of
separate failures. Here each failure's recorded error is reduced to the
reason behind it, so failures that share a reason can be shown, and fixed, as
one.

Two failures share a reason when their errors say the same thing once the
names, ids and numbers that differ from run to run are taken out. For an
error about something the run could not reach, the thing it could not reach is
the reason, whatever words each client used for it.

Nothing here names an engine, a source or a service.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from phlo.runs import normal

if TYPE_CHECKING:
    from collections.abc import Iterable

    from phlo.runs.tree import Cause, RunTree

ReasonKind = Literal[
    "unreachable",
    "refused",
    "stopped",
    "table",
    "column",
    "new_column",
    "file",
    "check",
    "row",
    "code",
    "error",
]

_TITLE_LENGTH = 120
_DETAIL_LENGTH = 2000

_LOST = re.compile(
    r"connection (?:refused|reset|aborted|timed out|error)|failed to (?:connect|establish)"
    r"|could not connect|cannot connect|can't connect|unable to connect|max retries exceeded"
    r"|name resolution|name or service not known|nodename nor servname|could not translate host"
    r"|no route to host|network is unreachable|connect(?:ion)?[ -]?time(?:d ?)?out|broken pipe"
    r"|remote end closed|server closed the connection|\b50[234] (?:bad gateway|service|gateway)",
    re.IGNORECASE,
)
_REFUSED = re.compile(
    r"permission denied|access ?denied|not authori[sz]ed|unauthori[sz]ed|forbidden"
    r"|authentication failed|invalid (?:credentials|password|api key)|\b40[13] (?:client|error)",
    re.IGNORECASE,
)
_HOST = r"(?P<host>[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?)"
# Where an error names what it was talking to, most specific first.
_HOSTS = tuple(
    re.compile(pattern)
    for pattern in (
        rf"host=['\"]{_HOST}['\"]",
        rf"host(?: name)? ['\"]{_HOST}['\"]",
        rf"server at ['\"]{_HOST}['\"]",
        rf"[a-z][a-z0-9+.-]*://(?:[^\s/@]*@)?{_HOST}(?::\d+)?",
        rf"\b{_HOST}:\d{{2,5}}\b",
    )
)
_COLUMN = re.compile(
    r"column (?:named )?[\"'`]?(?P<a>[\w.]+)[\"'`]? "
    r"(?:not in|is missing|not found|does not exist|cannot be resolved|is not (?:present|in))"
    r"|(?:unknown|missing|no such|unresolved|cannot resolve|did not find) column:? "
    r"[\"'`]?(?P<b>[\w.]+)"
    r"|column_in_dataframe[^\n]*?[\"'](?P<c>[\w.]+)[\"']"
    r"|column [\"'`]?(?P<d>[\w.]+)[\"'`]? of (?:table|relation) \S+ does not exist"
    r"|does not have a column named [\"'`]?(?P<e>[\w.]+)",
    re.IGNORECASE,
)
_TABLE = re.compile(
    r"\b(?:table|relation|view)(?: with name)? [\"'`]?(?:\"[^\"\n]+\"\.)?(?P<a>[\w.$-]*\w)[\"'`]? "
    r"(?:is missing|(?:was |could )?not (?:be )?found|does not exist)"
    r"|\b(?:no such|unknown|missing) (?:table|relation|view|source):? [\"'`]?(?P<b>[\w.$-]*\w)"
    r"|\btable (?:does not exist|not found): [\"'`]?(?P<c>[\w.$-]*\w)",
    re.IGNORECASE,
)
# What Python says about a file or folder that it was to open.
_FILE = re.compile(r"\bNo such file or directory: [\"'](?P<file>[^\"'\n]+)[\"']")
# What a table store, or a load that keeps to its schema, says about columns it does not know.
_NEW_COLUMNS = re.compile(
    r"\bUnexpected columns for \S+: \[(?P<listed>[^\]\n]+)\]"
    r"|\(on_schema_change='\w+'\): (?:new column|Can't add table column) `(?P<one>[^`\n]+)`"
)
_QUOTED = re.compile(r"\"[^\"\n]{1,200}\"|'[^'\n]{1,200}'|`[^`\n]{1,200}`")
# "SomeError: what happened": tools often put the type in the message.
_TYPED = re.compile(r"^(?:[\w]+\.)*(?P<type>\w*(?:Error|Exception|Failure))\s*:\s*")
# A first line that says only where: "Database Error in model orders (models/orders.sql)".
_WHERE = re.compile(r"^[\w ]*Error in \w+ \S+ \((?P<file>[^()\s]+\.\w+)\)$")
# An error printed as the call that made it: SomeError(name=..., message="what happened", ...).
_CALLED = re.compile(
    r"^(?:\w+\.)*(?P<type>\w*(?:Error|Exception))\([^\n]*?\bmessage=(?P<q>[\"'])(?P<said>.*?)(?P=q)[,)]"
)
# What a load of files says when a row broke a rule (phlo.operations.csv_table).
_ROW = re.compile(
    r"^(?P<where>[^\n:]+): (?P<what>[^\n]+?)\.(?: There (?:is|are) [^\n]*)? Nothing was saved\.$"
)
_POSITION = re.compile(r"^line \d+(?::\d+)?: ")
# What a check says around the part that matters.
_AROUND_CHECK = re.compile(
    r"^(?:\w+ )*(?:contract |schema )?validation failed:\s*|\s+\(\d+\)(?=\s|$)",
    re.IGNORECASE,
)
# Why phlo did not try again, which a run says after what went wrong.
_NOT_RETRIED = re.compile(r"\s*\(not retried:[^)]*\)")
_CHECKS = re.compile(r"schema|validat|contract|check|expectation|quality", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class Reason:
    """What made a run fail, in a form that is the same for every run it failed.

    ``subject`` is the thing at fault when the error names one: a host, a
    service, a column, a file, a row of a file, or the file the code is in.
    """

    id: str
    kind: ReasonKind
    title: str
    detail: str
    subject: str | None = None
    error_type: str | None = None
    file: str | None = None
    line: int | None = None
    stage: str | None = None
    attempts: int = 1

    def to_dict(self) -> dict[str, Any]:
        """Plain-data form."""
        return {name: getattr(self, name) for name in self.__slots__}


def _identity(*parts: str) -> str:
    return hashlib.sha1("\x1f".join(parts).encode(), usedforsecurity=False).hexdigest()[:12]


def _first_line(text: str) -> str:
    return next((line.strip() for line in text.splitlines() if line.strip()), "")


def _sentence(text: str, length: int = _TITLE_LENGTH) -> str:
    line = " ".join(_first_line(text).split())
    return line if len(line) <= length else line[: length - 1].rstrip() + "…"


def _without_names(text: str, names: Iterable[str]) -> str:
    """``text`` with the tables it is about taken out, longest name first."""
    for name in sorted({n for n in names if n}, key=len, reverse=True):
        text = re.sub(rf"(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9])", "TABLE", text)
    return text


def _names(assets: Iterable[str]) -> set[str]:
    """The ways an error may spell the tables: whole key, last part, and without a prefix."""
    found: set[str] = set()
    for asset in assets:
        last = re.split(r"[/.]", asset)[-1]
        found |= {asset, last}
        _prefix, joined, rest = last.partition("_")
        if joined and len(rest) > 3:
            found.add(rest)
    return found


def unreachable_host(text: str) -> str | None:
    """The host an error says it was talking to."""
    for pattern in _HOSTS:
        match = pattern.search(text)
        if match:
            host = match["host"]
            # A file and line ("loader.py:42") or a time reads like a host and port.
            if not re.search(r"\.(?:py|sql|ya?ml|json|csv)$", host) and re.search("[A-Za-z]", host):
                return host
    return None


def missing_column(text: str) -> str | None:
    """The column that an error says is not there."""
    match = _COLUMN.search(text)
    if match is None:
        return None
    return match["a"] or match["b"] or match["c"] or match["d"] or match["e"]


def _missing_table(text: str) -> str | None:
    match = _TABLE.search(text)
    if match is None:
        return None
    return match["a"] or match["b"] or match["c"]


def _new_columns(text: str) -> list[str]:
    """The columns that the source has and the table does not."""
    match = _NEW_COLUMNS.search(text)
    if match is None:
        return []
    if match["one"]:
        return [match["one"]]
    return [name.strip().strip("'\"") for name in match["listed"].split(",")]


def _heart(message: str) -> tuple[str, str | None, str | None]:
    """What went wrong, with the type and file that a tool printed around it."""
    file = None
    first, _, rest = message.strip().partition("\n")
    if rest.strip() and (where := _WHERE.match(first.strip())):
        file, message = where["file"], rest.strip()
    if called := _CALLED.match(message):
        return _POSITION.sub("", called["said"]), called["type"], file
    return message, None, file


def reason_for(cause: Cause, assets: Iterable[str] = ()) -> Reason:
    """The reason behind one failure's recorded error.

    ``assets`` are the tables the failure is about; their names are not part
    of the reason.
    """
    assets = list(assets)
    # Whether phlo tried again is no part of what went wrong.
    message = _NOT_RETRIED.sub("", cause.message or "")
    error_type = cause.error_type or ""
    if typed := _TYPED.match(message):
        error_type = error_type or typed["type"]
        message = message[typed.end() :]
    detail = message
    message, inner_type, inner_file = _heart(message)
    error_type, file = inner_type or error_type, cause.file or inner_file
    said = f"{error_type} {message}"
    kind: ReasonKind = "error"
    subject: str | None = None
    title = _sentence(message) or error_type or "The run failed without an error"
    if error_type in {"OutOfMemory", "ContainerStopped"}:
        kind, key = "stopped", normal.reduce(message)[0]
    elif error_type == "CsvTableError" and (row := _ROW.match(message.strip())):
        # The file is where it goes wrong, and only its own table reads it.
        kind, subject, title = "row", row["where"], _sentence(f"{row['what']} in {row['where']}")
        # The rows of one file are put right together, the next file is another matter.
        file = row["where"].partition(", row ")[0]
        key = f"{','.join(sorted(assets))}:{file}:{template(row['what'], assets)}"
    elif _LOST.search(said):
        kind, subject = "unreachable", unreachable_host(message)
        title = f"{subject} did not answer" if subject else title
        key = subject or normal.reduce(message)[0]
    elif _REFUSED.search(said):
        kind, subject = "refused", unreachable_host(message)
        title = f"{subject} refused access" if subject else title
        key = subject or template(message, assets)
    elif new := _new_columns(message):
        kind, subject = "new_column", ", ".join(new)
        named = f"a new column, {subject}" if len(new) == 1 else f"new columns: {subject}"
        title = _sentence(f"The source has {named}")
        # The same new column in another table is put right in that table's own code.
        key = f"{','.join(sorted(assets))}:{','.join(sorted(new))}"
    elif (column := missing_column(said)) is not None:
        kind, subject = "column", column
        title = f"The column {column} is missing"
        key = column
    elif (table := _missing_table(_first_line(message))) is not None:
        kind, subject, key = "table", table, table
        title = f"The table {table} is not there"
    elif missing := _FILE.search(message):
        # A file for each day is one reason: whoever delivers them has stopped.
        kind, subject = "file", missing["file"]
        title = _sentence(f"The file {subject} is not there")
        key = normal.reduce(subject)[0]
    elif _CHECKS.search(f"{error_type} {cause.stage or ''}"):
        kind = "check"
        title = _sentence(_AROUND_CHECK.sub("", _first_line(message))) or title
        key = template(message, assets)
    elif file:
        kind, subject = "code", file
        key = f"{file}:{cause.function or ''}:{error_type}:{template(message, assets)}"
    else:
        key = f"{error_type}:{template(message, assets)}"
    return Reason(
        id=_identity(kind, key),
        kind=kind,
        title=title,
        detail=detail[:_DETAIL_LENGTH] or error_type,
        subject=subject,
        error_type=error_type or None,
        file=file,
        line=cause.line,
        stage=cause.stage,
        attempts=cause.attempts,
    )


def template(message: str, assets: Iterable[str]) -> str:
    """What a message says, without the names and values that differ between runs."""
    shape = normal.reduce(_without_names(_first_line(message), _names(assets)))[0]
    return _QUOTED.sub("VALUE", shape)


def run_reasons(tree: RunTree) -> dict[str, Reason]:
    """The reason each failed table of a run failed, by table.

    A run cut off before any table reported has one reason, for all of the
    tables it was meant to build.
    """
    found: dict[str, Reason] = {}
    for step in tree.steps:
        if not step.failed:
            continue
        for asset in step.assets:
            part = step.about(asset)
            if part is None or not part.failed:
                continue
            cause = tree.only({asset}).cause(asset)
            if cause is not None:
                found[asset] = reason_for(cause, [asset])
    if not found and tree.failed:
        cause = tree.cause()
        if cause is not None:
            reason = reason_for(cause, tree.assets)
            found = dict.fromkeys(tree.assets or [cause.step], reason)
    return found
