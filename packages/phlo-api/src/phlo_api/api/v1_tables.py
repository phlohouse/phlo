"""Finding tables, the lists people keep of them, and the map of what is built from what.

A lakehouse has hundreds of tables, so every answer here is worked out for all
of them at once and only the part someone looks at is sent.
"""

from __future__ import annotations

import asyncio
import json
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query, Request
from phlo.domains import same_domain
from phlo.logging import get_logger
from phlo.plugins.observatory_settings import StorageCorruptionError
from pydantic import AwareDatetime, Field, ValidationError, field_validator

from phlo_api import activity, engine_columns, lookup
from phlo_api.activity import (
    LOADS_HOURS,
    AssetKind,
    Layer,
    RunState,
    Scene,
    SeenRun,
    Table,
    TableLoad,
    TableStanding,
    domain_order,
    downstream,
    latest_loads,
    read_scene,
)
from phlo_api.api.operation_controls import audit_operation, project_root
from phlo_api.api.v1 import _target
from phlo_api.api.v1_activity import next_load
from phlo_api.api.v1_assets import LimitPlace
from phlo_api.api.v1_query import _actor
from phlo_api.errors import NotFoundError
from phlo_api.observatory_api.observatory_durable_state import load_collection, mutate_collection
from phlo_api.table_revisions import list_snapshots, load_table
from phlo_api.v1_contract import Environment, WireModel

logger = get_logger(__name__)
router = APIRouter(tags=["v1 tables"])

_HOURS = 24
_LATEST_RUNS = 50
_COLUMNS_WAIT = 6.0
_LISTS = "v1_table_lists"
_MOST_LISTS = 50
_MOST_LISTED = 1000
_VERSIONS = 200
_VERSIONS_SECONDS = 5.0
_SHOWN = 4
_SHOWN_BACK = 6
_SHOWN_DOMAINS = 7
_NAMED = 200

Sort = Literal["used", "name", "updated"]
Standing = Literal["attention", "ready", "never_loaded", "off"]
STANDINGS: Mapping[Standing, frozenset[TableStanding]] = {
    "attention": frozenset({"stopped", "late"}),
    "ready": frozenset({"up_to_date"}),
    "never_loaded": frozenset({"never_loaded"}),
    "off": frozenset({"off"}),
}


class ListedTable(WireModel):
    asset_id: str
    kind: AssetKind
    # The table's name in the lakehouse, as ``schema.table``.
    relation: str | None
    domain: str
    owner: str | None
    description: str | None
    layer: Layer | None
    state: TableStanding
    updated_at: AwareDatetime | None
    # It is late after this long without a load, and where that is written.
    late_after_seconds: float | None
    late_after_from: LimitPlace | None
    # Times it was queried or opened in Observatory in the last seven days.
    uses: int = Field(ge=0)
    # Its latest tries in the last seven days, oldest first.
    loads: list[TableLoad]
    # The column that a search found it by, when its name and description do not say why.
    column: str | None = None


class StoppedBy(WireModel):
    """Why a table is not loading."""

    reason_id: str
    title: str
    run_id: str
    retrying: bool


class TableRun(WireModel):
    """One try at loading a table."""

    run_id: str
    job_id: str
    # How it went for this table, which can differ from how the run ended.
    state: RunState
    at: AwareDatetime
    duration_seconds: float | None = Field(ge=0)
    partition: str | None
    reason_id: str | None
    reason: str | None


class AboutTable(WireModel):
    env: Environment
    observed_at: AwareDatetime
    table: ListedTable
    stopped_by: StoppedBy | None
    # The runs that tried to load it in the last seven days, newest first.
    runs: list[TableRun]
    # When a schedule loads it again, if one does.
    next_at: AwareDatetime | None


class DomainOfTables(WireModel):
    domain: str
    tables: int = Field(ge=0)
    attention: int = Field(ge=0)
    # Those that were asked for, whichever domain was asked for.
    matched: int = Field(ge=0)


class LayerOfTables(WireModel):
    layer: Layer
    tables: int = Field(ge=1)


class TablePage(WireModel):
    env: Environment
    observed_at: AwareDatetime
    # Every table in the environment, and how they are doing.
    total: int = Field(ge=0)
    attention: int = Field(ge=0)
    never_loaded: int = Field(ge=0)
    # Tables and exports that someone turned off.
    off: int = Field(ge=0)
    # How many exports there are, which none of the other numbers count.
    files: int = Field(ge=0)
    domains: list[DomainOfTables]
    layers: list[LayerOfTables]
    # What was asked for.
    matched: int = Field(ge=0)
    offset: int = Field(ge=0)
    items: list[ListedTable]
    # False while the column names of some tables are not known.
    columns_searched: bool
    did_you_mean: str | None = None


class MapTable(WireModel):
    asset_id: str
    kind: AssetKind
    # False for a file or system outside the lakehouse.
    inside: bool
    domain: str
    owner: str | None
    description: str | None
    layer: Layer | None
    state: TableStanding | None
    updated_at: AwareDatetime | None
    uses: int = Field(ge=0)


class MapGroup(WireModel):
    """Tables, exported files or reports that are shown as one because there are many."""

    id: str
    kind: Literal["more", "domain", "domains", "files", "reports"]
    domain: str | None = None
    count: int = Field(ge=1)
    # The most used first, up to a limit.
    names: list[str]


class MapColumn(WireModel):
    tables: list[MapTable]
    groups: list[MapGroup]


class MapEdge(WireModel):
    source: str
    target: str


class TableMap(WireModel):
    env: Environment
    observed_at: AwareDatetime
    total: int = Field(ge=0)
    centre: MapTable
    # What the centre is built from, one step back first.
    built_from: list[MapColumn]
    # Whether there is a step before the last one of ``built_from``.
    more_back: bool
    direct: MapColumn
    further: MapColumn
    edges: list[MapEdge]
    # Everything built from the centre, however far on, with declared reports.
    depends: int = Field(ge=0)
    # How many exported files are made from it, however far on.
    files: int = Field(ge=0)
    # Domains that would see old numbers if the centre broke, and the table most looked at.
    domains: list[str]
    first_to_notice: MapTable | None


class TableList(WireModel):
    id: str
    name: str
    tables: list[str]


class TableLists(WireModel):
    env: Environment
    items: list[TableList]


class _KeptList(WireModel):
    id: str
    env: Environment
    owner: str
    name: str
    tables: list[str]
    updated_at: AwareDatetime


class TableListChange(WireModel):
    name: str = Field(min_length=1, max_length=80)
    tables: list[Annotated[str, Field(min_length=1, max_length=512)]] = Field(
        max_length=_MOST_LISTED
    )

    @field_validator("name")
    @classmethod
    def _named(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("A list needs a name.")
        return value.strip()

    @field_validator("tables")
    @classmethod
    def _once(cls, value: list[str]) -> list[str]:
        return list(dict.fromkeys(value))


# -- finding ------------------------------------------------------------------------------


def _listed(
    scene: Scene,
    uses: Counter[str],
    loads: Mapping[str, list[TableLoad]],
    asset: str,
    column: str | None = None,
) -> ListedTable:
    table = scene.tables[asset]
    return ListedTable(
        asset_id=asset,
        kind=table.kind,
        relation=table.relation,
        domain=table.domain,
        owner=table.owner,
        description=table.description,
        layer=table.layer,
        state=scene.standing(asset),
        updated_at=scene.updated_at(asset),
        late_after_seconds=table.late_after_seconds,
        late_after_from=table.late_after_from,
        uses=uses[asset],
        loads=loads.get(asset, []),
        column=column,
    )


def _order(
    scene: Scene, uses: Counter[str], sort: Sort, needle: str
) -> Callable[[str], tuple[Any, ...]]:
    def called(asset: str) -> bool:
        return needle not in asset.lower().rsplit("/", 1)[-1]

    def order(asset: str) -> tuple[Any, ...]:
        if sort == "name":
            return (asset.lower(),)
        if sort == "updated":
            updated = scene.updated_at(asset)
            return (-updated.timestamp() if updated else 0.0, asset)
        # A table called what someone typed comes before one that only mentions it.
        return (called(asset), -uses[asset], -len(scene.tables[asset].feeds), asset)

    return order


def _domains(scene: Scene, found: Iterable[str]) -> list[DomainOfTables]:
    counts: dict[str, Counter[str]] = defaultdict(Counter)
    for asset, table in scene.only_tables().items():
        counts[table.domain][scene.standing(asset)] += 1
    matched = Counter(scene.domain(asset) for asset in found)
    return [
        DomainOfTables(
            domain=domain,
            tables=states.total(),
            attention=sum(states[state] for state in STANDINGS["attention"]),
            matched=matched[domain],
        )
        # Exported files are counted nowhere else, and can be all that was asked for.
        for domain in sorted({*counts, *matched}, key=domain_order)
        for states in [counts[domain]]
    ]


def _sayings(tables: Mapping[str, Table], columns: Iterable[tuple[str, ...]]) -> Iterator[str]:
    """Every word that a search could have meant."""
    for asset, table in tables.items():
        yield asset.rsplit("/", 1)[-1]
        yield table.domain
        yield from (word.strip(".,:;()") for word in (table.description or "").split())
    for names in columns:
        yield from names


@router.get("/tables", response_model=TablePage)
async def v1_tables(
    request: Request,
    env: Environment = Query(),
    q: Annotated[str, Query(max_length=200)] = "",
    kind: AssetKind | None = None,
    domain: Annotated[str | None, Query(max_length=512)] = None,
    state: Standing | None = None,
    layer: Layer | None = None,
    list_id: Annotated[str | None, Query(alias="list", max_length=64)] = None,
    sort: Sort = "used",
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
    limit: Annotated[int, Query(ge=1, le=1000)] = 25,
) -> TablePage:
    """Search every table by name, column and description, and narrow them by domain and state.

    ``domains`` says how many of the tables that were asked for are in each domain, also
    when ``domain`` asks for one of them.

    Exported files are found as well, unless ``kind`` asks for tables only.
    """
    allowed = frozenset(
        {"env", "q", "kind", "domain", "state", "layer", "list", "sort", "offset", "limit"}
    )
    target = _target(request, env, allowed_query=allowed)
    scene = await read_scene(request, env, target, _HOURS, allowed)
    uses, loads = await asyncio.gather(lookup.uses(scene.tables, env, target), latest_loads(target))
    words = q.lower().split()
    columns: dict[str, tuple[str, ...]] = {}
    complete = True
    if words:
        columns, complete = await lookup.all_columns(scene.tables, env, target, wait=_COLUMNS_WAIT)
    elif any(table.relation and not table.columns for table in scene.tables.values()):
        # Reading the columns takes a while, so it begins before someone searches.
        engine_columns.read_columns(env, target)
    kept = set(_mine(request, env, list_id).tables) if list_id else None
    found: dict[str, str | None] = {}
    for asset, table in scene.tables.items():
        if (
            (kind is not None and table.kind != kind)
            or (layer is not None and table.layer != layer)
            or (state is not None and scene.standing(asset) not in STANDINGS[state])
            or (kept is not None and asset not in kept)
        ):
            continue
        match = lookup.where_found(words, asset, table, columns.get(asset, ()))
        if match is not None:
            found[asset] = match.column
    domains, only_tables = _domains(scene, found), scene.only_tables()
    if domain is not None:
        found = {
            asset: column
            for asset, column in found.items()
            if same_domain(domain, scene.domain(asset))
        }
    ordered = sorted(found, key=_order(scene, uses, sort, words[0] if words else ""))
    return TablePage(
        env=env,
        observed_at=scene.observed_at,
        total=len(only_tables),
        attention=sum(row.attention for row in domains),
        never_loaded=sum(scene.standing(asset) == "never_loaded" for asset in only_tables),
        off=sum(table.turned_off for table in scene.tables.values()),
        files=len(scene.tables) - len(only_tables),
        domains=domains,
        layers=[
            LayerOfTables(layer=name, tables=count)
            for name, count in Counter(
                table.layer for table in only_tables.values() if table.layer
            ).items()
        ],
        matched=len(ordered),
        offset=offset,
        items=[
            _listed(scene, uses, loads, asset, found[asset])
            for asset in ordered[offset : offset + limit]
        ],
        columns_searched=complete,
        did_you_mean=lookup.did_you_mean(q, _sayings(scene.tables, columns.values()))
        if words and not ordered
        else None,
    )


def _table_run(seen: SeenRun, asset: str) -> TableRun:
    reason = seen.reasons.get(asset) or seen.held.get(asset) or seen.job_reason
    loaded = seen.record is not None and any(
        table.asset == asset and table.status == "ok" for table in seen.record.tables
    )
    worked = loaded and reason is None and seen.state in {"failed", "cancelled"}
    return TableRun(
        run_id=seen.run.run_id,
        job_id=seen.run.job_id,
        state="worked" if worked else seen.state,
        at=seen.moment,
        duration_seconds=seen.run.duration_seconds,
        partition=seen.partition,
        reason_id=reason.id if reason else None,
        reason=reason.title if reason else None,
    )


@router.get("/tables/about", response_model=AboutTable)
async def v1_table_about(
    request: Request,
    env: Environment = Query(),
    table: str = Query(min_length=1, max_length=512),
) -> AboutTable:
    """How one table is doing: whether it is up to date, what stopped it, and its latest runs."""
    allowed = frozenset({"env", "table"})
    target = _target(request, env, allowed_query=allowed)
    scene, next_at = await asyncio.gather(
        read_scene(request, env, target, LOADS_HOURS, allowed),
        next_load(request, env, {table}, allowed),
    )
    if table not in scene.tables:
        # It may be newer than the list of tables that is kept between requests.
        activity.forget_tables()
        scene = await read_scene(request, env, target, LOADS_HOURS, allowed)
    if table not in scene.tables:
        raise NotFoundError("Table was not found.")
    uses, loads = await asyncio.gather(lookup.uses(scene.tables, env, target), latest_loads(target))
    found = _listed(scene, uses, loads, table)
    found.loads = await _with_table_rows(found, target.nessie_ref, scene.runs)
    stop = scene.stops.get(table)
    tried = [seen for seen in scene.runs if table in seen.tables]
    tried.sort(key=lambda seen: seen.moment, reverse=True)
    return AboutTable(
        env=env,
        observed_at=scene.observed_at,
        table=found,
        stopped_by=StoppedBy(
            reason_id=stop.reason.id,
            title=stop.reason.title,
            run_id=stop.seen.run.run_id,
            retrying=stop.state == "retrying",
        )
        if stop is not None and stop.state not in activity.OVER
        else None,
        runs=[_table_run(seen, table) for seen in tried[:_LATEST_RUNS]],
        next_at=None if scene.tables[table].turned_off else next_at,
    )


async def _with_table_rows(
    listed: ListedTable, ref: str, runs: Iterable[SeenRun]
) -> list[TableLoad]:
    """Its loads, with how many rows the table had after those that did not count them.

    A table built with SQL is one of these. Its versions say it: the last one
    from before the end of the run is what the load left. A load that changed
    nothing makes no version.
    """
    ended_at = {seen.run.run_id: seen.run.ended_at for seen in runs}
    unsaid = {
        load.run_id
        for load in listed.loads
        if load.state == "worked" and load.rows is None and load.rows_after is None
    }
    if not unsaid or listed.relation is None:
        return listed.loads
    try:
        versions = await asyncio.wait_for(
            asyncio.to_thread(_rows_by_version, listed.relation, ref), timeout=_VERSIONS_SECONDS
        )
    except Exception:  # reason: the page is about more than this, and says that it is not known
        logger.info("table_rows_not_read", table=listed.asset_id, exc_info=True)
        return listed.loads

    def rows_after(load: TableLoad) -> int | None:
        ended = ended_at.get(load.run_id)
        if ended is None:
            return None
        return next((rows for at, rows in versions if at <= ended), None)

    return [
        load.model_copy(update={"rows_after": rows_after(load)}) if load.run_id in unsaid else load
        for load in listed.loads
    ]


def _rows_by_version(relation: str, ref: str) -> list[tuple[datetime, int | None]]:
    """When each of a table's latest versions was made and its rows, the newest first."""
    found: list[tuple[datetime, int | None]] = []
    for version in list_snapshots(load_table(relation, ref), relation, ref, _VERSIONS):
        summary = getattr(version.summary, "additional_properties", None) or {}
        exact = all(
            summary.get(name, "0") == "0"
            for name in ("total-position-deletes", "total-equality-deletes")
        )
        rows = summary.get("total-records")
        found.append(
            (
                datetime.fromtimestamp(version.timestamp_ms / 1000, UTC),
                int(rows) if exact and rows is not None else None,
            )
        )
    return found


# -- the map --------------------------------------------------------------------------------


class _Atlas:
    """What is built from what, for drawing the part around one table."""

    def __init__(self, scene: Scene, uses: Counter[str]) -> None:
        self.scene, self.uses, self.tables = scene, uses, scene.tables
        self.outside: dict[str, list[str]] = defaultdict(list)
        for asset, table in self.tables.items():
            for parent in table.built_from:
                if parent not in self.tables:
                    self.outside[parent].append(asset)

    def knows(self, asset: str) -> bool:
        return asset in self.tables or asset in self.outside

    def feeds(self, asset: str) -> list[str]:
        return self.tables[asset].feeds if asset in self.tables else self.outside[asset]

    def built_from(self, asset: str) -> list[str]:
        return self.tables[asset].built_from if asset in self.tables else []

    def everything_from(self, asset: str) -> set[str]:
        direct = set(self.feeds(asset))
        return (direct | downstream(self.tables, direct)) - {asset}

    def ordered(self, assets: Iterable[str]) -> list[str]:
        """The most used first, then those that the most is built from."""
        return sorted(
            assets,
            key=lambda asset: (-self.uses[asset], -len(self.feeds(asset)), asset),
        )

    def table(self, asset: str) -> MapTable:
        table: Table | None = self.tables.get(asset)
        return MapTable(
            asset_id=asset,
            kind=self.scene.kind(asset),
            inside=table is not None,
            domain=self.scene.domain(asset),
            owner=table.owner if table else None,
            description=table.description if table else None,
            layer=table.layer if table else None,
            state=self.scene.standing(asset) if table else None,
            updated_at=self.scene.updated_at(asset) if table else None,
            uses=self.uses[asset],
        )

    def column(self, assets: Iterable[str], group: str, shown: int) -> MapColumn:
        ordered = self.ordered(assets)
        # One left over is shown as itself: a group of one says less.
        first = ordered if len(ordered) <= shown + 1 else ordered[:shown]
        rest = ordered[len(first) :]
        return MapColumn(
            tables=[self.table(asset) for asset in first],
            groups=[MapGroup(id=group, kind="more", count=len(rest), names=rest)] if rest else [],
        )


def _places(columns: Iterable[MapColumn]) -> dict[str, str]:
    """Where each table is drawn: as itself, or in a group."""
    places: dict[str, str] = {}
    for column in columns:
        places.update({table.asset_id: table.asset_id for table in column.tables})
        for group in column.groups:
            if group.kind != "reports":
                places.update(dict.fromkeys(group.names, group.id))
    return places


def _by_domain(atlas: _Atlas, assets: Iterable[str], reports: list[str]) -> MapColumn:
    domains: dict[str, list[str]] = defaultdict(list)
    ordered_assets = atlas.ordered(assets)
    files = [asset for asset in ordered_assets if atlas.scene.kind(asset) == "file"]
    for asset in ordered_assets:
        if asset not in files:
            domains[atlas.scene.domain(asset)].append(asset)
    ordered = sorted(domains.items(), key=lambda item: (-len(item[1]), item[0]))
    first = ordered if len(ordered) <= _SHOWN_DOMAINS + 1 else ordered[:_SHOWN_DOMAINS]
    groups = [
        MapGroup(id=f"domain:{domain}", kind="domain", domain=domain, count=len(names), names=names)
        for domain, names in first
    ]
    if rest := [asset for _, names in ordered[len(first) :] for asset in names]:
        groups.append(
            MapGroup(id="domains", kind="domains", count=len(rest), names=atlas.ordered(rest))
        )
    if files:
        groups.append(MapGroup(id="files", kind="files", count=len(files), names=files))
    if reports:
        groups.append(MapGroup(id="reports", kind="reports", count=len(reports), names=reports))
    return MapColumn(tables=[], groups=groups)


def _edges(
    atlas: _Atlas, places: Mapping[str, str], reports: Mapping[str, set[str]]
) -> list[MapEdge]:
    found = {
        (places[parent], place)
        for asset, place in places.items()
        for parent in atlas.built_from(asset)
        if parent in places and places[parent] != place
    } | {(places[asset], "reports") for asset in reports if asset in places}
    return [MapEdge(source=source, target=target) for source, target in sorted(found)]


def _shortened(column: MapColumn) -> MapColumn:
    return column.model_copy(
        update={
            "groups": [
                group.model_copy(update={"names": group.names[:_NAMED]}) for group in column.groups
            ]
        }
    )


@router.get("/tables/map", response_model=TableMap)
async def v1_table_map(
    request: Request,
    env: Environment = Query(),
    table: Annotated[str | None, Query(max_length=512)] = None,
    back: Annotated[int, Query(ge=1, le=10)] = 1,
) -> TableMap:
    """What one table is built from and what is built from it, grouped so that it stays readable.

    Without ``table`` the map is of the table that the most is built from.
    """
    allowed = frozenset({"env", "table", "back"})
    target = _target(request, env, allowed_query=allowed)
    scene = await read_scene(request, env, target, _HOURS, allowed)
    if not scene.tables:
        raise NotFoundError("There are no tables to map yet.")
    atlas = _Atlas(scene, await lookup.uses(scene.tables, env, target))
    centre = table or max(
        sorted(scene.tables), key=lambda asset: len(downstream(scene.tables, {asset}))
    )
    if not atlas.knows(centre):
        raise NotFoundError("Table was not found.")
    everything = atlas.everything_from(centre)
    direct = set(atlas.feeds(centre)) - {centre}
    reports = {
        asset: set(scene.tables[asset].reports)
        for asset in everything | {centre}
        if asset in scene.tables and scene.tables[asset].reports
    }
    seen = {centre} | everything
    built_from: list[MapColumn] = []
    level = {centre}
    for step in range(back):
        level = {parent for asset in level for parent in atlas.built_from(asset)} - seen
        if not level:
            break
        seen |= level
        built_from.append(atlas.column(level, f"back:{step + 1}", _SHOWN_BACK))
    using = atlas.column(direct, "direct", _SHOWN)
    names = sorted({name for declared in reports.values() for name in declared})
    further = _by_domain(atlas, everything - direct, names)
    places = {centre: centre} | _places([*built_from, using, further])
    noticed = [asset for asset in atlas.ordered(everything) if scene.kind(asset) == "table"]
    return TableMap(
        env=env,
        observed_at=scene.observed_at,
        total=len(scene.only_tables()),
        centre=atlas.table(centre),
        built_from=[_shortened(column) for column in built_from],
        more_back=any(parent not in seen for asset in level for parent in atlas.built_from(asset)),
        direct=_shortened(using),
        further=_shortened(further),
        edges=_edges(atlas, places, reports),
        depends=len(everything) + len(names),
        files=scene.files(everything),
        domains=sorted(
            {scene.domain(asset) for asset in everything if scene.kind(asset) == "table"},
            key=domain_order,
        ),
        first_to_notice=atlas.table(noticed[0]) if noticed else None,
    )


# -- lists ------------------------------------------------------------------------------------


def _lists(items: list[dict[str, Any]]) -> list[_KeptList]:
    try:
        return [_KeptList.model_validate_json(json.dumps(item)) for item in items]
    except ValidationError as exc:
        raise StorageCorruptionError("The lists of tables could not be read.") from exc


def _is_mine(kept: _KeptList, env: Environment, owner: str) -> bool:
    return kept.env == env and kept.owner == owner


def _mine(request: Request, env: Environment, list_id: str) -> _KeptList:
    owner = _actor(request)
    for kept in _lists(load_collection(project_root(), _LISTS)):
        if kept.id == list_id and _is_mine(kept, env, owner):
            return kept
    raise NotFoundError("That list is not there any more.")


def _shown(kept: _KeptList) -> TableList:
    return TableList(id=kept.id, name=kept.name, tables=kept.tables)


def _change(
    request: Request,
    env: Environment,
    operation: str,
    list_id: str,
    change: Callable[[list[_KeptList]], list[_KeptList]],
) -> None:
    mutate_collection(
        project_root(),
        _LISTS,
        lambda items: [kept.model_dump(mode="json") for kept in change(_lists(items))],
    )
    audit_operation(
        operation=operation,
        target=f"{env}:table_lists:{list_id}",
        dry_run=False,
        auth={"subject": _actor(request), "scopes": []},
        payload={"env": env, "list_id": list_id},
        result={"changed": True},
    )


def _name_is_free(lists: list[_KeptList], mine: _KeptList) -> None:
    if any(
        kept.id != mine.id
        and _is_mine(kept, mine.env, mine.owner)
        and kept.name.casefold() == mine.name.casefold()
        for kept in lists
    ):
        raise HTTPException(status_code=409, detail=f"You already have a list called {mine.name}.")


@router.get("/table-lists", response_model=TableLists)
def v1_table_lists(request: Request, env: Environment = Query()) -> TableLists:
    """The lists of tables that the person asking keeps."""
    _target(request, env, allowed_query=frozenset({"env"}))
    owner = _actor(request)
    mine = [
        kept
        for kept in _lists(load_collection(project_root(), _LISTS))
        if _is_mine(kept, env, owner)
    ]
    return TableLists(
        env=env, items=[_shown(kept) for kept in sorted(mine, key=lambda kept: kept.name.lower())]
    )


@router.post("/table-lists", response_model=TableList, status_code=201)
def v1_table_list_create(
    request: Request, payload: TableListChange, env: Environment = Query()
) -> TableList:
    """Keep a list of tables, for the person asking only."""
    _target(request, env, allowed_query=frozenset({"env"}))
    new = _KeptList(
        id=uuid4().hex,
        env=env,
        owner=_actor(request),
        name=payload.name,
        tables=payload.tables,
        updated_at=datetime.now(UTC),
    )

    def add(lists: list[_KeptList]) -> list[_KeptList]:
        _name_is_free(lists, new)
        if sum(_is_mine(kept, env, new.owner) for kept in lists) >= _MOST_LISTS:
            raise HTTPException(status_code=409, detail=f"You can keep {_MOST_LISTS} lists.")
        return [*lists, new]

    _change(request, env, "table_list.create", new.id, add)
    return _shown(new)


@router.put("/table-lists/{list_id}", response_model=TableList)
def v1_table_list_update(
    request: Request, list_id: str, payload: TableListChange, env: Environment = Query()
) -> TableList:
    """Rename one of your lists, or change which tables are on it."""
    _target(request, env, allowed_query=frozenset({"env"}))
    changed = _mine(request, env, list_id).model_copy(
        update={
            "name": payload.name,
            "tables": payload.tables,
            "updated_at": datetime.now(UTC),
        }
    )

    def replace(lists: list[_KeptList]) -> list[_KeptList]:
        _name_is_free(lists, changed)
        return [changed if kept.id == list_id else kept for kept in lists]

    _change(request, env, "table_list.update", list_id, replace)
    return _shown(changed)


@router.delete("/table-lists/{list_id}", response_model=TableLists)
def v1_table_list_delete(request: Request, list_id: str, env: Environment = Query()) -> TableLists:
    """Forget one of your lists, and say which are left. Its tables stay as they are."""
    _target(request, env, allowed_query=frozenset({"env"}))
    _mine(request, env, list_id)
    _change(
        request,
        env,
        "table_list.delete",
        list_id,
        lambda lists: [kept for kept in lists if kept.id != list_id],
    )
    return v1_table_lists(request, env)
