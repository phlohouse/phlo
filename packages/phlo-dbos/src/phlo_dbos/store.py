"""phlo's own record of launches, runs and the assets they built.

DBOS keeps the checkpoints that let a launch resume. These tables, in the same
database, hold what phlo needs to know before and after that: the sealed plan
of each launch, what every run did to every asset (with the write's metadata
and check results), and small cursors for schedules, watches and alerts.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

import sqlalchemy as sa
from sqlalchemy import event
from sqlalchemy.dialects import postgresql, sqlite

if TYPE_CHECKING:
    from collections.abc import Generator, Iterable, Mapping, Sequence

UNFINISHED = ("waiting", "running")
SCHEMA = "phlo_dbos"

metadata = sa.MetaData(schema=SCHEMA)

launches = sa.Table(
    "launches",
    metadata,
    sa.Column("launch_id", sa.Text, primary_key=True),
    # What started it: cli, schedule, watch or observatory.
    sa.Column("origin", sa.Text, nullable=False),
    # The schedule or watch it belongs to, so the next one waits for it.
    sa.Column("source", sa.Text),
    sa.Column("plan", sa.JSON, nullable=False),
    sa.Column("state", sa.Text, nullable=False, index=True),
    sa.Column("created_at", sa.Float, nullable=False),
    sa.Column("finished_at", sa.Float),
    # How often a runner started it: more than once means it was resumed.
    sa.Column("starts", sa.Integer, nullable=False, default=0),
    # How often one stopped because it was asked to, which is no sign of trouble.
    sa.Column("stops", sa.Integer, nullable=False, default=0),
    sa.Column("host", sa.Text),
    sa.Column("pid", sa.Integer),
    # Set by whoever wants it cancelled; the process running it looks for this.
    sa.Column("cancel_requested", sa.Text),
    sa.Column("error", sa.Text),
)

runs = sa.Table(
    "runs",
    metadata,
    sa.Column("run_id", sa.Text, primary_key=True),
    sa.Column("launch_id", sa.Text, nullable=False, index=True),
    sa.Column("position", sa.Integer, nullable=False),
    sa.Column("job", sa.Text, nullable=False),
    sa.Column("partition_key", sa.Text),
    sa.Column("state", sa.Text, nullable=False),
    sa.Column("started_at", sa.Float),
    sa.Column("finished_at", sa.Float),
)

asset_runs = sa.Table(
    "asset_runs",
    metadata,
    sa.Column("run_id", sa.Text, primary_key=True),
    sa.Column("asset", sa.Text, primary_key=True),
    sa.Column("launch_id", sa.Text, nullable=False, index=True),
    sa.Column("unit", sa.Integer, nullable=False),
    sa.Column("partition_key", sa.Text),
    # waiting, running, success, failed, skipped or cancelled.
    sa.Column("state", sa.Text, nullable=False),
    # How often building it was tried, by every process that ran the launch.
    sa.Column("tries", sa.Integer, nullable=False, default=0),
    sa.Column("started_at", sa.Float),
    sa.Column("finished_at", sa.Float),
    # When the asset's data was written; checks may fail after it.
    sa.Column("materialized_at", sa.Float),
    sa.Column("error", sa.Text),
    sa.Column("result", sa.JSON),
    sa.Index("asset_runs_by_asset", "asset", "started_at"),
)

# The newest write of each asset and partition, which outlives the record of the run
# that made it: a day that looks unloaded would be loaded, and appended, twice.
loads = sa.Table(
    "loads",
    metadata,
    sa.Column("asset", sa.Text, primary_key=True),
    # Empty for an asset without partitions: a key cannot hold NULL.
    sa.Column("partition_key", sa.Text, primary_key=True),
    sa.Column("loaded_at", sa.Float, nullable=False),
    # Another orchestrator's when the load was taken over (phlo migrate history).
    sa.Column("run_id", sa.Text),
)

cursors = sa.Table(
    "cursors",
    metadata,
    sa.Column("name", sa.Text, primary_key=True),
    sa.Column("value", sa.Text, nullable=False),
)


def _schema_part(project: str) -> str:
    """A project's name as part of a schema name; no two names give the same one."""
    plain = re.sub(r"[^a-z0-9]+", "_", project.lower()).strip("_")
    if plain == project and len(plain) <= 40:
        return plain
    return f"{plain[:40]}_{hashlib.sha256(project.encode()).hexdigest()[:8]}"


def has_database(url: str) -> bool:
    """Whether a run database can be there; only a missing SQLite file says no."""
    parsed = sa.engine.make_url(url)
    if parsed.get_backend_name() != "sqlite":
        return True
    return bool(parsed.database) and Path(str(parsed.database)).is_file()


def _row(row: Any) -> dict[str, Any]:
    return dict(row._mapping)


class Store:
    """The run database."""

    def __init__(self, url: str, project: str = "") -> None:
        self.url = url
        # On a shared Postgres every project's records are in a schema of their
        # own. DBOS's tables are shared: their rows are named by launch.
        self.schema = f"{SCHEMA}_{_schema_part(project)}" if project else SCHEMA
        parsed = sa.engine.make_url(url)
        self.is_sqlite = parsed.get_backend_name() == "sqlite"
        if self.is_sqlite:
            if parsed.database:
                Path(parsed.database).parent.mkdir(parents=True, exist_ok=True)
            self._insert: Any = sqlite.insert
            self.engine = sa.create_engine(url, connect_args={"timeout": 30})
            options: dict[str, Any] = {"schema_translate_map": {SCHEMA: None}}
        else:
            self._insert = postgresql.insert
            self.engine = sa.create_engine(url, pool_pre_ping=True)
            options = {"schema_translate_map": {SCHEMA: self.schema}}
        self._db = self.engine.execution_options(**options)
        self._closed = False
        event.listen(self.engine, "checkin", self._close_late_one)  # codespell:ignore checkin

    def create(self) -> None:
        """Create the tables that are missing."""
        if not self.is_sqlite:
            with self._creating() as db:
                db.execute(sa.text(f"CREATE SCHEMA IF NOT EXISTS {self.schema}"))
        # CREATE INDEX waits for a table's writers even when the index is there. A
        # transaction over several tables would deadlock with a run that writes to
        # the same ones in another order.
        for table in metadata.sorted_tables:
            with self._creating() as db:
                db.execute(sa.schema.CreateTable(table, if_not_exists=True))
                for index in table.indexes:
                    db.execute(sa.schema.CreateIndex(index, if_not_exists=True))

    @contextmanager
    def _creating(self) -> Generator[sa.Connection]:
        """A transaction in which no other process creates tables."""
        with self._db.begin() as db:
            if not self.is_sqlite:
                # Two processes starting on an empty database would race to create.
                db.execute(sa.text("SELECT pg_advisory_xact_lock(7450318)"))
            yield db

    def close(self) -> None:
        """Close the store's connections."""
        self._closed = True
        self.engine.dispose()

    def _close_late_one(self, _connection: Any, record: Any) -> None:
        """Close what a thread still used when the store closed, or it would stay open."""
        if self._closed:
            record.invalidate()

    # Launches

    def add_launch(
        self, launch_id: str, plan: Mapping[str, Any], *, origin: str, source: str | None = None
    ) -> bool:
        """Record a launch and everything it will run; False when it was already recorded."""
        with self._db.begin() as db:
            added = db.execute(
                self._insert(launches)
                .values(
                    launch_id=launch_id,
                    origin=origin,
                    source=source,
                    plan=dict(plan),
                    state="waiting",
                    created_at=time.time(),
                    starts=0,
                    stops=0,
                )
                .on_conflict_do_nothing()
            ).rowcount
            if not added:
                return False
            for position, run in enumerate(plan["runs"]):
                db.execute(
                    sa.insert(runs).values(
                        run_id=run["run_id"],
                        launch_id=launch_id,
                        position=position,
                        job=plan["job"],
                        partition_key=run["partition"],
                        state="waiting",
                    )
                )
                db.execute(
                    sa.insert(asset_runs),
                    [
                        {
                            "run_id": run["run_id"],
                            "asset": asset,
                            "launch_id": launch_id,
                            "unit": number,
                            "partition_key": unit["partition"],
                            "state": "waiting",
                        }
                        for number, unit in enumerate(run["units"])
                        for asset in unit["assets"]
                    ],
                )
            return True

    def launch(self, launch_id: str) -> dict[str, Any] | None:
        """One launch."""
        with self._db.connect() as db:
            row = db.execute(
                sa.select(launches).where(launches.c.launch_id == launch_id)
            ).one_or_none()
        return _row(row) if row is not None else None

    def unfinished(self, source: str | None = None) -> list[dict[str, Any]]:
        """Launches that have not ended, oldest first (of one schedule or watch, if given)."""
        query = sa.select(launches).where(launches.c.state.in_(UNFINISHED))
        if source is not None:
            query = query.where(launches.c.source == source)
        with self._db.connect() as db:
            return [_row(row) for row in db.execute(query.order_by(launches.c.created_at))]

    def ended_after(self, moment: float) -> list[dict[str, Any]]:
        """Launches that ended after ``moment``, oldest first."""
        query = sa.select(launches).where(launches.c.finished_at > moment)
        with self._db.connect() as db:
            return [_row(row) for row in db.execute(query.order_by(launches.c.finished_at))]

    def set_tags(self, launch_id: str, tags: Mapping[str, str]) -> None:
        """Replace the tags a launch's runs carry."""
        this = launches.c.launch_id == launch_id
        with self._db.begin() as db:
            plan = db.execute(sa.select(launches.c.plan).where(this)).scalar_one()
            db.execute(sa.update(launches).where(this).values(plan={**plan, "tags": dict(tags)}))

    def start_launch(self, launch_id: str, *, host: str, pid: int) -> int:
        """Note a runner taking the launch; returns how many have, this one included."""
        with self._db.begin() as db:
            db.execute(
                sa.update(launches)
                .where(launches.c.launch_id == launch_id)
                .values(state="running", host=host, pid=pid, starts=launches.c.starts + 1)
            )
            return int(
                db.execute(
                    sa.select(launches.c.starts).where(launches.c.launch_id == launch_id)
                ).scalar_one()
            )

    def note_stop(self, launch_id: str) -> None:
        """Note that the launch's runner is ending because it was asked to."""
        with self._db.begin() as db:
            db.execute(
                sa.update(launches)
                .where(launches.c.launch_id == launch_id)
                .values(stops=launches.c.stops + 1)
            )

    def request_cancel(self, launch_id: str, reason: str) -> bool:
        """Ask for a launch to be cancelled; False when it had ended."""
        with self._db.begin() as db:
            asked = db.execute(
                sa.update(launches)
                .where(launches.c.launch_id == launch_id, launches.c.state.in_(UNFINISHED))
                .values(cancel_requested=sa.func.coalesce(launches.c.cancel_requested, reason))
            )
        return bool(asked.rowcount)

    def cancel_requested(self, launch_id: str) -> str | None:
        """Why the launch is to be cancelled, when someone asked for that."""
        with self._db.connect() as db:
            return db.execute(
                sa.select(launches.c.cancel_requested).where(launches.c.launch_id == launch_id)
            ).scalar_one_or_none()

    def finish_launch(self, launch_id: str, state: str, error: str | None = None) -> None:
        """End a launch; anything in it that never ended ends the same way."""
        now = time.time()
        left = "cancelled" if state == "cancelled" else "skipped"
        with self._db.begin() as db:
            db.execute(
                sa.update(launches)
                .where(launches.c.launch_id == launch_id, launches.c.state.in_(UNFINISHED))
                .values(state=state, finished_at=now, error=error)
            )
            for table in (runs, asset_runs):
                ended = sa.case(
                    (table.c.state == "running", "failed" if state == "failed" else left),
                    else_=left,
                )
                db.execute(
                    sa.update(table)
                    .where(table.c.launch_id == launch_id, table.c.state.in_(UNFINISHED))
                    .values(state=ended, finished_at=now)
                )

    def fail_launch(
        self, launch_id: str, message: str
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """End a launch nothing will run any more: everything left in it failed for ``message``.

        Returns the runs and the assets this ended; those that had ended before
        are left as they were.
        """
        now = time.time()
        with self._db.begin() as db:
            left = {
                table: {
                    tuple(row)
                    for row in db.execute(
                        sa.select(*key).where(
                            table.c.launch_id == launch_id, table.c.state.in_(UNFINISHED)
                        )
                    )
                }
                for table, key in (
                    (runs, [runs.c.run_id]),
                    (asset_runs, [asset_runs.c.run_id, asset_runs.c.asset]),
                )
            }
            for table in (asset_runs, runs):
                values: dict[str, Any] = {"state": "failed", "finished_at": now}
                if table is asset_runs:
                    values["error"] = message
                db.execute(
                    sa.update(table)
                    .where(table.c.launch_id == launch_id, table.c.state.in_(UNFINISHED))
                    .values(**values)
                )
        self.finish_launch(launch_id, "failed", message)
        return (
            [run for run in self.runs_of(launch_id) if (run["run_id"],) in left[runs]],
            [
                row
                for row in self.assets_of(launch_id)
                if (row["run_id"], row["asset"]) in left[asset_runs]
            ],
        )

    # Runs and assets

    def start_run(self, run_id: str) -> bool:
        """Mark a run started; False when it ended already.

        A resumed launch goes through its runs from the first one again; a run
        an earlier process finished keeps its result, and one it started keeps
        its start time.
        """
        with self._db.begin() as db:
            started = db.execute(
                sa.update(runs)
                .where(runs.c.run_id == run_id, runs.c.state.in_(UNFINISHED))
                .values(
                    state="running", started_at=sa.func.coalesce(runs.c.started_at, time.time())
                )
            )
        return bool(started.rowcount)

    def finish_run(self, run_id: str, state: str) -> dict[str, Any]:
        """Mark a run ended and return it."""
        with self._db.begin() as db:
            db.execute(
                sa.update(runs)
                .where(runs.c.run_id == run_id)
                .values(state=state, finished_at=sa.func.coalesce(runs.c.finished_at, time.time()))
            )
            return _row(db.execute(sa.select(runs).where(runs.c.run_id == run_id)).one())

    def list_runs(
        self,
        *,
        limit: int,
        offset: int = 0,
        job: str | None = None,
        states: Sequence[str] = (),
        cancelling: bool | None = None,
        run_ids: Sequence[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Runs newest first, each with its launch's ``created_at``, ``tags`` and ``cancelling``.

        ``cancelling`` keeps only runs whose launch was (or was not) asked to cancel.
        """
        query = sa.select(
            runs,
            launches.c.created_at,
            # Not the whole plan: it names every run of the launch, and each of them is a row here.
            launches.c.plan["tags"].label("tags"),
            launches.c.cancel_requested,
        ).join(launches, launches.c.launch_id == runs.c.launch_id)
        if job is not None:
            query = query.where(runs.c.job == job)
        if states:
            query = query.where(runs.c.state.in_(states))
        if cancelling is not None:
            asked = launches.c.cancel_requested
            query = query.where(asked.is_not(None) if cancelling else asked.is_(None))
        if run_ids is not None:
            query = query.where(runs.c.run_id.in_(run_ids))
        query = query.order_by(
            launches.c.created_at.desc(), launches.c.launch_id, runs.c.position.desc()
        )
        with self._db.connect() as db:
            return [_row(row) for row in db.execute(query.limit(limit).offset(offset))]

    def partitions_of(self, launch_ids: Sequence[str]) -> dict[str, list[str]]:
        """The partitions that each launch builds."""
        found: dict[str, list[str]] = {launch_id: [] for launch_id in launch_ids}
        query = (
            sa.select(runs.c.launch_id, runs.c.partition_key)
            .where(runs.c.launch_id.in_(launch_ids), runs.c.partition_key.is_not(None))
            .distinct()
        )
        with self._db.connect() as db:
            for launch_id, partition in db.execute(query):
                found[launch_id].append(partition)
        return found

    def assets_in(self, run_ids: Sequence[str]) -> dict[str, list[dict[str, Any]]]:
        """What each of the runs did to its assets, in the order it built them."""
        found: dict[str, list[dict[str, Any]]] = {run_id: [] for run_id in run_ids}
        query = (
            sa.select(asset_runs)
            .where(asset_runs.c.run_id.in_(run_ids))
            .order_by(asset_runs.c.unit, asset_runs.c.asset)
        )
        with self._db.connect() as db:
            for row in db.execute(query):
                found[row.run_id].append(_row(row))
        return found

    def writes(self, assets: Sequence[str], *, per_asset: int) -> list[dict[str, Any]]:
        """The newest ``per_asset`` writes of each asset, newest first."""
        return self._newest(assets, asset_runs.c.materialized_at, per_asset)

    def ended_builds(self, asset: str, *, limit: int) -> list[dict[str, Any]]:
        """The newest builds of an asset that ended with a result, which holds its checks."""
        rows = self._newest([asset], asset_runs.c.finished_at, limit, asset_runs.c.result)
        return [row for row in rows if row["result"]]

    def _newest(
        self, assets: Sequence[str], moment: Any, per_asset: int, needs: Any = None
    ) -> list[dict[str, Any]]:
        rank = (
            sa.func.row_number()
            .over(partition_by=asset_runs.c.asset, order_by=moment.desc())
            .label("newest")
        )
        ranked = sa.select(asset_runs, rank).where(
            asset_runs.c.asset.in_(assets), moment.is_not(None)
        )
        if needs is not None:
            ranked = ranked.where(needs.is_not(None))
        inner = ranked.subquery()
        query = (
            sa.select(inner)
            .where(inner.c.newest <= per_asset)
            .order_by(inner.c[moment.name].desc())
        )
        with self._db.connect() as db:
            return [_row(row) for row in db.execute(query)]

    def runs_of(self, launch_id: str) -> list[dict[str, Any]]:
        """A launch's runs in order."""
        with self._db.connect() as db:
            return [
                _row(row)
                for row in db.execute(
                    sa.select(runs).where(runs.c.launch_id == launch_id).order_by(runs.c.position)
                )
            ]

    def assets_of(self, launch_id: str) -> list[dict[str, Any]]:
        """What a launch did to each asset, per run."""
        with self._db.connect() as db:
            return [
                _row(row)
                for row in db.execute(
                    sa.select(asset_runs)
                    .where(asset_runs.c.launch_id == launch_id)
                    .order_by(asset_runs.c.unit, asset_runs.c.asset)
                )
            ]

    def update_assets(
        self, run_id: str, assets: Iterable[str], *, moment: str | None = None, **values: Any
    ) -> None:
        """Change the record of some of a run's assets.

        ``moment`` names a time column to set to now, unless an earlier process
        running the same launch already set it.
        """
        if moment is not None:
            values[moment] = sa.func.coalesce(asset_runs.c[moment], time.time())
        with self._db.begin() as db:
            db.execute(
                sa.update(asset_runs)
                .where(asset_runs.c.run_id == run_id, asset_runs.c.asset.in_(list(assets)))
                .values(**values)
            )

    def start_try(self, run_id: str, assets: Iterable[str]) -> int:
        """Count another try at a unit's assets; returns which one it is, from 1."""
        mine = (asset_runs.c.run_id == run_id, asset_runs.c.asset.in_(list(assets)))
        with self._db.begin() as db:
            db.execute(sa.update(asset_runs).where(*mine).values(tries=asset_runs.c.tries + 1))
            return int(
                db.execute(sa.select(sa.func.max(asset_runs.c.tries)).where(*mine)).scalar_one()
            )

    def tries(self, run_id: str, asset: str) -> int:
        """How often an asset was tried in a run."""
        with self._db.connect() as db:
            return int(
                db.execute(
                    sa.select(asset_runs.c.tries).where(
                        asset_runs.c.run_id == run_id, asset_runs.c.asset == asset
                    )
                ).scalar_one()
            )

    def latest_assets(self) -> dict[str, dict[str, Any]]:
        """Each asset's newest run that started, or was skipped."""
        moment = sa.func.coalesce(asset_runs.c.started_at, asset_runs.c.finished_at)
        newest = (
            sa.select(asset_runs.c.asset, sa.func.max(moment).label("moment"))
            .where(moment.is_not(None))
            .group_by(asset_runs.c.asset)
            .subquery()
        )
        query = sa.select(asset_runs).join(
            newest,
            sa.and_(
                asset_runs.c.asset == newest.c.asset,
                moment == newest.c.moment,
            ),
        )
        with self._db.connect() as db:
            return {row.asset: _row(row) for row in db.execute(query)}

    def last_materialized(self) -> dict[str, float]:
        """When each asset's data was last written, by a run of this store."""
        query = sa.select(asset_runs.c.asset, sa.func.max(asset_runs.c.materialized_at)).group_by(
            asset_runs.c.asset
        )
        with self._db.connect() as db:
            return {asset: moment for asset, moment in db.execute(query) if moment is not None}

    def last_loaded(self) -> dict[str, float]:
        """When each asset's data was last written, also before the project came here."""
        newest = sa.func.max(loads.c.loaded_at).label("moment")
        query = sa.select(loads.c.asset, newest).group_by(loads.c.asset)
        with self._db.connect() as db:
            moments = {row.asset: row.moment for row in db.execute(query)}
        for asset, moment in self.last_materialized().items():
            moments[asset] = max(moment, moments.get(asset, moment))
        return moments

    # Loads

    def note_loads(self, run_id: str, assets: Iterable[str]) -> None:
        """Record what a run wrote of these assets as the newest load of its partition."""
        self._note_loads(asset_runs.c.run_id == run_id, asset_runs.c.asset.in_(list(assets)))

    def note_launch_loads(self, launch_id: str) -> None:
        """Record everything a launch wrote, once it is where readers look."""
        self._note_loads(asset_runs.c.launch_id == launch_id)

    def _note_loads(self, *which: Any) -> None:
        with self._db.begin() as db:
            written = [
                {
                    "asset": row.asset,
                    "partition_key": row.partition_key or "",
                    "loaded_at": row.materialized_at,
                    "run_id": row.run_id,
                }
                for row in db.execute(
                    sa.select(asset_runs).where(*which, asset_runs.c.materialized_at.is_not(None))
                )
            ]
            for load in written:
                db.execute(self._newer_load(load))

    def _newer_load(self, load: Mapping[str, Any]) -> Any:
        """The statement that keeps ``load`` unless a newer one is known."""
        insert = self._insert(loads).values(**load)
        return insert.on_conflict_do_update(
            index_elements=["asset", "partition_key"],
            set_={name: insert.excluded[name] for name in ("loaded_at", "run_id")},
            where=loads.c.loaded_at < insert.excluded.loaded_at,
        )

    def loads(self) -> list[dict[str, Any]]:
        """The newest load of every asset and partition."""
        query = sa.select(loads).order_by(loads.c.asset, loads.c.partition_key)
        with self._db.connect() as db:
            return [_row(row) for row in db.execute(query)]

    def loads_without_run(self, assets: Sequence[str]) -> list[dict[str, Any]]:
        """The loads of these assets whose run was forgotten, or was never in this store."""
        run = sa.and_(asset_runs.c.run_id == loads.c.run_id, asset_runs.c.asset == loads.c.asset)
        query = (
            sa.select(loads)
            .outerjoin_from(loads, asset_runs, run)
            .where(loads.c.asset.in_(assets), asset_runs.c.run_id.is_(None))
        )
        with self._db.connect() as db:
            return [_row(row) for row in db.execute(query)]

    def accept_loads(self, taken: Iterable[Mapping[str, Any]]) -> int:
        """Record another orchestrator's loads; returns how many were newer than its own."""
        new = 0
        with self._db.begin() as db:
            for load in taken:
                # Not rowcount: psycopg reports -1 for this statement.
                newer = self._newer_load(load).returning(loads.c.asset)
                new += len(db.execute(newer).all())
        return new

    # Cursors

    def cursor(self, name: str) -> Any:
        """A remembered value, or None."""
        with self._db.connect() as db:
            value = db.execute(
                sa.select(cursors.c.value).where(cursors.c.name == name)
            ).scalar_one_or_none()
        return None if value is None else json.loads(value)

    def set_cursor(self, name: str, value: Any) -> None:
        """Remember a value."""
        text = json.dumps(value)
        with self._db.begin() as db:
            db.execute(
                self._insert(cursors)
                .values(name=name, value=text)
                .on_conflict_do_update(index_elements=["name"], set_={"value": text})
            )

    def cursor_names(self, prefix: str) -> list[str]:
        """The names of remembered values that begin with ``prefix``."""
        query = sa.select(cursors.c.name).where(cursors.c.name.startswith(prefix, autoescape=True))
        with self._db.connect() as db:
            return list(db.execute(query).scalars())

    def drop_cursor(self, name: str) -> None:
        """Forget a value."""
        with self._db.begin() as db:
            db.execute(sa.delete(cursors).where(cursors.c.name == name))

    # History

    def expired(self, days: int) -> list[str]:
        """Launches that ended more than ``days`` ago and hold no asset's newest write or run."""
        kept: set[tuple[str, str]] = set()
        for asset, row in self.latest_assets().items():
            kept.add((row["run_id"], asset))
        written = self.last_materialized()
        with self._db.connect() as db:
            old = db.execute(
                sa.select(launches.c.launch_id).where(
                    launches.c.finished_at < time.time() - days * 86400
                )
            ).scalars()
            candidates = set(old)
            if not candidates:
                return []
            for row in db.execute(sa.select(asset_runs)):
                if row.launch_id in candidates and (
                    (row.run_id, row.asset) in kept
                    or (
                        row.materialized_at is not None
                        and written.get(row.asset) == row.materialized_at
                    )
                ):
                    candidates.discard(row.launch_id)
        return sorted(candidates)

    def delete_launches(self, launch_ids: Sequence[str]) -> None:
        """Forget launches with their runs, and the DBOS version row each one registered."""
        versions = "application_versions" if self.is_sqlite else "dbos.application_versions"
        with self._db.begin() as db:
            for table in (asset_runs, runs, launches):
                db.execute(sa.delete(table).where(table.c.launch_id.in_(launch_ids)))
            db.execute(
                sa.text(f"DELETE FROM {versions} WHERE version_name IN :names").bindparams(
                    sa.bindparam("names", expanding=True)
                ),
                {"names": list(launch_ids)},
            )
