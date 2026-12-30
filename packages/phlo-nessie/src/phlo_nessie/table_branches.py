"""Nessie's branches as Observatory's pages and the API ask for them.

Implements :class:`phlo.capabilities.table_branches.TableBranches` over Nessie's HTTP API.
``NessieResource.table_branches()`` returns it, so phlo-api finds it through the project's
catalogue and never talks to Nessie itself.
"""

from __future__ import annotations

import asyncio
import ssl
from collections.abc import Mapping, Sequence
from typing import Any, Literal
from urllib.parse import quote
from weakref import WeakKeyDictionary

import httpx
from phlo.capabilities.table_branches import (
    BranchActionName,
    BranchAnswerUnreadable,
    BranchCommit,
    BranchedTable,
    BranchedTables,
    BranchesUnavailable,
    BranchMissing,
    BranchMoved,
    BranchPoint,
    BranchPoints,
    BranchRefused,
    BranchResult,
    ColumnChoice,
    ColumnDifference,
    PreparedColumns,
    TableChange,
    TableChanges,
    TablePin,
)
from phlo.config.env import project_env_value

from phlo_nessie.branch_columns import ChosenColumns, column_differences, prepare_columns
from phlo_nessie.settings import get_settings

_HISTORY_PAGE = 100
_MOST_POINTS = 10_000

# One pool of connections for each event loop, which is one for the life of a server.
_clients: WeakKeyDictionary[asyncio.AbstractEventLoop, httpx.AsyncClient] = WeakKeyDictionary()


def _client() -> httpx.AsyncClient:
    loop = asyncio.get_running_loop()
    client = _clients.get(loop)
    if client is None or client.is_closed:
        verify = get_settings().nessie_verify()
        client = httpx.AsyncClient(
            verify=ssl.create_default_context(cafile=verify) if isinstance(verify, str) else verify
        )
        _clients[loop] = client
    return client


def _segment(value: str) -> str:
    return quote(value, safe="")


def _at(point: BranchPoint) -> str:
    return f"/api/v2/trees/{_segment(point.name)}@{_segment(point.revision)}"


def as_object(value: Any, message: str) -> dict[str, Any]:
    """Nessie's answer as an object, or a refusal that says what it was."""
    if not isinstance(value, dict):
        raise BranchAnswerUnreadable(message)
    return value


class NessieBranches:
    """The branches of one Nessie server."""

    title = "Nessie"
    actions: frozenset[BranchActionName] = frozenset(
        {"create", "delete", "move", "update", "merge", "compare_columns"}
    )

    def __init__(self, base_url: str) -> None:
        self._default_url = base_url

    def _base_url(self) -> str:
        base = (project_env_value("NESSIE_URL") or self._default_url).rstrip("/")
        return base.removesuffix("/api/v1").removesuffix("/api/v2")

    async def _ask(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, str | int | bool] | None = None,
        body: dict[str, Any] | None = None,
        allow_not_found: bool = False,
    ) -> dict[str, Any] | list[Any] | None:
        try:
            response = await _client().request(
                method, f"{self._base_url()}{path}", params=params, json=body, timeout=20.0
            )
        except (httpx.HTTPError, OSError) as exc:
            raise BranchesUnavailable("Nessie is unavailable.") from exc
        if allow_not_found and response.status_code == 404:
            return None
        if response.status_code == 404:
            raise BranchMissing("Nessie reference was not found.")
        if response.status_code in {409, 412}:
            raise BranchMoved("Nessie reference changed; reload and retry.")
        if response.status_code >= 500:
            raise BranchesUnavailable("Nessie is unavailable.")
        if response.is_error:
            raise BranchRefused("Nessie rejected the branch operation.")
        if response.status_code == 204 or not response.content:
            return {}
        try:
            payload = response.json()
        except ValueError as exc:
            raise BranchAnswerUnreadable("Nessie returned invalid JSON.") from exc
        if isinstance(payload, (dict, list)):
            return payload
        raise BranchAnswerUnreadable("Nessie returned an invalid response.")

    async def points(self) -> BranchPoints:
        payload = as_object(
            await self._ask("GET", "/api/v1/trees", params={"fetch": "ALL"}),
            "Nessie returned an invalid reference list.",
        )
        rows = payload.get("references")
        if not isinstance(rows, list) or len(rows) > _MOST_POINTS:
            raise BranchAnswerUnreadable("Nessie returned an invalid reference list.")
        items = tuple(map(_point, rows))
        if len({item.name for item in items}) != len(items):
            raise BranchAnswerUnreadable("Nessie returned an invalid reference list.")
        return BranchPoints(items, complete=payload.get("hasMore", False) is False)

    async def point(self, name: str) -> BranchPoint | None:
        value = await self._ask("GET", f"/api/v1/trees/tree/{_segment(name)}", allow_not_found=True)
        if value is None:
            return None
        found = _point(value)
        if found.name != name:
            raise BranchAnswerUnreadable("Nessie returned a different reference than requested.")
        return found

    async def history(self, at: BranchPoint, *, limit: int) -> Sequence[BranchCommit]:
        token: str | None = None
        commits: list[BranchCommit] = []
        tokens: set[str] = set()
        seen: set[str] = set()
        while len(commits) < limit:
            params: dict[str, str | int | bool] = {
                "max-records": min(_HISTORY_PAGE, limit - len(commits)),
                "fetch": "ALL",
            }
            if token is not None:
                params["page-token"] = token
            payload = as_object(
                await self._ask("GET", f"{_at(at)}/history", params=params),
                "Nessie returned invalid commit history.",
            )
            rows = payload.get("logEntries")
            if not isinstance(rows, list) or len(rows) > _HISTORY_PAGE:
                raise BranchAnswerUnreadable("Nessie returned invalid commit history.")
            for row in rows:
                commit = _commit(row)
                if commit.revision in seen:
                    raise BranchAnswerUnreadable("Nessie returned invalid commit metadata.")
                seen.add(commit.revision)
                commits.append(commit)
                if len(commits) >= limit:
                    break
            if not payload.get("hasMore"):
                break
            token = payload.get("token")
            if not isinstance(token, str) or not token or len(token) > 4096 or token in tokens:
                raise BranchAnswerUnreadable("Nessie returned an invalid commit cursor.")
            tokens.add(token)
        return commits

    async def tables(self, at: BranchPoint, *, limit: int) -> BranchedTables:
        payload = as_object(
            await self._ask("GET", f"{_at(at)}/entries", params={"max-records": limit + 1}),
            "Nessie returned an invalid table list.",
        )
        rows = payload.get("entries")
        if not isinstance(rows, list):
            raise BranchAnswerUnreadable("Nessie returned an invalid table list.")
        items = []
        for row in rows[:limit]:
            entry = as_object(row, "Nessie returned an invalid table list.")
            if entry.get("type") == "NAMESPACE":
                continue
            items.append(
                BranchedTable(
                    _name(entry.get("name"), "Nessie returned an invalid table name."),
                    is_table=entry.get("type") == "ICEBERG_TABLE",
                )
            )
        return BranchedTables(
            tuple(items), complete=len(rows) <= limit and not payload.get("hasMore")
        )

    async def pin(self, at: BranchPoint, table: str) -> TablePin:
        content = await self.content(at, table)
        if content.get("type") != "ICEBERG_TABLE":
            raise BranchMoved(f"{table} is not an Iceberg table.")
        snapshot, location = content.get("snapshotId"), content.get("metadataLocation")
        return TablePin(
            snapshot if isinstance(snapshot, int) else None,
            location if isinstance(location, str) else None,
        )

    async def changes(self, source: BranchPoint, since: BranchPoint, *, limit: int) -> TableChanges:
        payload = as_object(
            await self._ask(
                "GET",
                f"{_at(source)}/diff/{_segment(since.name)}@{_segment(since.revision)}",
                params={"max-records": limit + 1},
            ),
            "Nessie returned invalid branch differences.",
        )
        rows = payload.get("diffs")
        if not isinstance(rows, list):
            raise BranchAnswerUnreadable("Nessie returned invalid branch differences.")
        return TableChanges(
            tuple(map(_change, rows[:limit])),
            complete=len(rows) <= limit and not payload.get("hasMore"),
        )

    async def create(self, name: str, at: BranchPoint) -> BranchPoint:
        await self._ask(
            "POST",
            "/api/v1/trees/tree",
            body={"name": name, "type": "BRANCH", "hash": at.revision},
        )
        created = await self.point(name)
        if created is None or created.kind != "BRANCH":
            raise BranchesUnavailable("Nessie did not confirm the new branch.")
        return created

    async def delete(self, branch: BranchPoint) -> None:
        await self._ask(
            "DELETE",
            f"/api/v1/trees/branch/{_segment(branch.name)}",
            params={"expectedHash": branch.revision},
        )
        if await self.point(branch.name) is not None:
            raise BranchesUnavailable("Nessie did not confirm the branch deletion.")

    async def move(self, branch: BranchPoint, revision: str) -> None:
        await self._ask(
            "PUT",
            f"/api/v1/trees/branch/{_segment(branch.name)}",
            params={"expectedHash": branch.revision},
            body={"name": branch.name, "type": "BRANCH", "hash": revision},
        )
        moved = await self.point(branch.name)
        if moved is None or moved.revision != revision:
            raise BranchesUnavailable("Nessie did not confirm the new branch head.")

    async def update(
        self, branch: BranchPoint, onto: BranchPoint, *, revisions: Sequence[str], scratch: str
    ) -> BranchResult:
        await self.create(scratch, onto)
        try:
            # Nessie 0.108 dry runs misreport create-then-update transplants. Replay on
            # the scratch branch instead: no branch of a person changes until it all fits.
            report = as_object(
                await self._ask(
                    "POST",
                    f"/api/v2/trees/{_segment(scratch)}@{_segment(onto.revision)}"
                    "/history/transplant",
                    body={
                        "fromRefName": branch.name,
                        "hashesToTransplant": list(revisions),
                        "isDryRun": False,
                        "isReturnConflictAsResult": True,
                        "isFetchAdditionalInfo": True,
                    },
                ),
                "Nessie returned an invalid rebase result.",
            )
            result = _result(report)
            if not (result.succeeded and result.applied):
                return result
            if result.revision is None:
                raise BranchAnswerUnreadable("Nessie rebase response omitted its resulting hash.")
            await self.move(branch, result.revision)
            return result
        finally:
            await self.remove(scratch)

    async def remove(self, scratch: str) -> None:
        """Delete a branch that this package made for itself, wherever it is by now."""
        left = await self.point(scratch)
        if left is not None:
            await self._ask(
                "DELETE",
                f"/api/v1/trees/branch/{_segment(scratch)}",
                params={"expectedHash": left.revision},
            )

    async def merge(
        self,
        source: BranchPoint,
        target: BranchPoint,
        *,
        message: str,
        only_try: bool,
        authors: Sequence[str] = (),
        properties: Mapping[str, str] | None = None,
        columns: PreparedColumns | None = None,
    ) -> BranchResult:
        body: dict[str, Any] = {
            "fromRefName": source.name,
            "fromHash": source.revision,
            "message": message,
            "isDryRun": only_try,
            "isReturnConflictAsResult": True,
            "isFetchAdditionalInfo": True,
        }
        if authors or properties:
            # The commit says who merged, and under which signature.
            body["commitMeta"] = {
                "message": message,
                "authors": list(authors),
                "properties": dict(properties or {}),
            }
        chosen = columns if isinstance(columns, ChosenColumns) else None
        if chosen is not None:
            body["keyMergeModes"] = list(chosen.key_merge_modes)
        report = as_object(
            await self._ask("POST", f"{_at(target)}/history/merge", body=body),
            "Nessie returned an invalid merge result.",
        )
        result = _result(report)
        if chosen is not None and result.succeeded and result.applied and result.revision:
            await chosen.confirm(BranchPoint(target.name, result.revision))
        return result

    async def compare_columns(
        self, source: BranchPoint, target: BranchPoint, table: str
    ) -> Sequence[ColumnDifference]:
        return await column_differences(self, source, target, table)

    async def prepare_columns(
        self, source: BranchPoint, target: BranchPoint, choices: Sequence[ColumnChoice]
    ) -> ChosenColumns:
        return await prepare_columns(self, source, target, choices)

    async def content(self, at: BranchPoint, table: str) -> dict[str, Any]:
        """What Nessie keeps about one table at a revision: its id, snapshot and metadata file."""
        message = "Nessie returned invalid table content."
        payload = as_object(
            await self._ask("GET", f"{_at(at)}/contents/{_segment(table)}"), message
        )
        return as_object(payload.get("content", payload), message)


def _point(value: Any) -> BranchPoint:
    raw = as_object(value, "Nessie returned an invalid reference.")
    name, kind, revision = raw.get("name"), raw.get("type"), raw.get("hash")
    if (
        not isinstance(name, str)
        or kind not in {"BRANCH", "TAG"}
        or not isinstance(revision, str)
        or not revision
    ):
        raise BranchAnswerUnreadable("Nessie returned an invalid reference.")
    return BranchPoint(name, revision, kind)


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _commit(row: Any) -> BranchCommit:
    entry = as_object(row, "Nessie returned invalid commit history.")
    meta = as_object(entry.get("commitMeta"), "Nessie returned invalid commit metadata.")
    revision = _text(meta.get("hash"))
    if revision is None:
        raise BranchAnswerUnreadable("Nessie returned invalid commit metadata.")
    parents = meta.get("parentCommitHashes")
    if parents is None:
        parent = _text(entry.get("parentCommitHash"))
        parents = [parent] if parent else []
    if not isinstance(parents, list) or not all(isinstance(parent, str) for parent in parents):
        raise BranchAnswerUnreadable("Nessie returned invalid commit ancestry.")
    # Nessie's second API gives a list of authors, and its first one name.
    authors = meta.get("authors")
    return BranchCommit(
        revision=revision,
        parents=tuple(parents),
        message=meta.get("message") if isinstance(meta.get("message"), str) else None,
        author=_text(authors[0] if isinstance(authors, list) and authors else meta.get("author")),
        committer=meta.get("committer") if isinstance(meta.get("committer"), str) else None,
        committed_at=meta.get("commitTime") if isinstance(meta.get("commitTime"), str) else None,
    )


def _name(key: Any, message: str) -> str:
    elements = key.get("elements") if isinstance(key, dict) else None
    if (
        not isinstance(elements, list)
        or not elements
        or not all(isinstance(part, str) and part for part in elements)
    ):
        raise BranchAnswerUnreadable(message)
    return ".".join(elements)


def _content_id(value: Any) -> str | None:
    if value is None:
        return None
    return _text(as_object(value, "Nessie returned invalid content metadata.").get("id"))


def _change(row: Any) -> TableChange:
    item = as_object(row, "Nessie returned an invalid branch difference.")
    # Nessie's "from" side is the source branch. The status says what the source
    # changes on the target: a table only the source has is added.
    on_source, on_target = item.get("from"), item.get("to")
    status: Literal["added", "modified", "deleted"] = (
        "added" if on_target is None else "deleted" if on_source is None else "modified"
    )
    return TableChange(
        _name(item.get("key"), "Nessie returned an invalid branch key."),
        status,
        source_id=_content_id(on_source),
        target_id=_content_id(on_target),
    )


def _conflicts(report: Mapping[str, Any]) -> tuple[str, ...]:
    """The tables that both sides changed."""
    details = report.get("details")
    if not isinstance(details, list):
        return ()
    return tuple(
        sorted(
            {
                _name(
                    item["conflict"].get("key", item.get("key")),
                    "Nessie returned an invalid merge conflict key.",
                )
                for item in details
                if isinstance(item, dict) and isinstance(item.get("conflict"), dict)
            }
        )
    )


def _result(report: Mapping[str, Any]) -> BranchResult:
    return BranchResult(
        succeeded=report.get("wasSuccessful") is True,
        applied=report.get("wasApplied") is True,
        revision=_text(report.get("resultantTargetHash")),
        conflicts=_conflicts(report),
        report=report,
    )
