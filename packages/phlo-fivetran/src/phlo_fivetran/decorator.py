"""``@phlo.ingest.fivetran``: a Fivetran connection as a phlo ingestion asset.

The connection is set up in Fivetran, which keeps the source credentials and
writes to its destination; phlo never changes the connection. Each declared
connection becomes one asset, ``fivetran_<name>``, that either

- starts a sync and waits for it to finish (``schedule="phlo"``, the default:
  ``cron=``, ``phlo run`` or a downstream run starts it), or
- records each sync Fivetran ran on its own schedule (``schedule="fivetran"``:
  a sensor sees the connection's last sync time change and starts a run that
  records that sync; a manual materialize still starts one).

Either way the run fails when the sync failed, the connection is paused or
broken, or Fivetran reports a state phlo does not know, and a successful run
records the landed tables and the sync's times as lineage evidence.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, cast

from phlo.capabilities import (
    AssetSpec,
    IngestionSupport,
    MaterializeResult,
    RunSpec,
)
from phlo.capabilities.runtime import RuntimeContext
from phlo.capabilities.specs import WatchSpec
from phlo.exceptions import PhloConfigError
from phlo.ingest_policies import resolve_ingest_policies
from phlo.logging import get_logger, log_event
from phlo.retention import normalize_retention, retention_metadata

from phlo_fivetran.client import FivetranClient, FivetranError, SyncEvidence
from phlo_fivetran.secrets import SecretLookup, reference_name

logger = get_logger(__name__)

# Fivetran's connector writes straight to its destination, so phlo sees no
# rows before they are queryable and row policies cannot run.
FIVETRAN_INGESTION_SUPPORT = IngestionSupport(policy_application="none")

NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
TABLE_PATTERN = re.compile(r"^[^.\s]+\.[^.\s]+$")
DEFAULT_API_KEY = "${FIVETRAN_API_KEY}"
DEFAULT_API_SECRET = "${FIVETRAN_API_SECRET}"
WATCH_TRIGGER_TAG = "phlo/trigger"
SCHEDULES = ("phlo", "fivetran")

ClientFactory = Callable[["FivetranSource"], FivetranClient]

_FIVETRAN_ASSETS: list[AssetSpec] = []


def get_fivetran_assets() -> list[AssetSpec]:
    """Return every registered Fivetran asset."""
    return list(_FIVETRAN_ASSETS)


def clear_fivetran_assets() -> None:
    """Forget registered Fivetran assets (tests and plugin reloads)."""
    _FIVETRAN_ASSETS.clear()


@dataclass(frozen=True)
class FivetranSource:
    """One declared Fivetran connection."""

    name: str
    connection_id: str
    tables: tuple[str, ...]
    schedule: Literal["phlo", "fivetran"]
    force: bool
    api_key: str
    api_secret: str
    max_runtime_seconds: int

    @property
    def asset_key(self) -> str:
        """Return the asset key, ``fivetran_<name>``."""
        return f"fivetran_{self.name}"

    def secret_names(self) -> list[str]:
        """Return the project secrets this source reads."""
        return [
            name for name in (reference_name(self.api_key), reference_name(self.api_secret)) if name
        ]

    def client(self, lookup: SecretLookup | None = None) -> FivetranClient:
        """Return a client signed in with this source's API key and secret."""
        lookup = lookup or SecretLookup()
        return FivetranClient(
            lookup.resolve(self.api_key, what=f"fivetran {self.name}: api_key"),
            lookup.resolve(self.api_secret, what=f"fivetran {self.name}: api_secret"),
        )


def _default_client(source: FivetranSource) -> FivetranClient:
    return source.client()


def _validate(
    name: str,
    connection_id: str,
    tables: Sequence[str],
    schedule: str,
    cron: str | None,
    api_key: str,
    api_secret: str,
    max_runtime_seconds: int,
) -> None:
    if not NAME_PATTERN.match(name):
        raise PhloConfigError(
            message=f"fivetran: name {name!r} must be lower case letters, digits and underscores",
            suggestions=["Pass name=, or name the decorated function that way"],
        )
    if not isinstance(connection_id, str) or not connection_id.strip():
        raise PhloConfigError(
            message="fivetran: connection_id is required",
            suggestions=[
                "Copy the connection id from the connection's Setup tab in Fivetran, "
                "or run `phlo fivetran connections`"
            ],
        )
    bad = [table for table in tables if not TABLE_PATTERN.match(table)]
    if bad:
        raise PhloConfigError(
            message=f"fivetran {name}: tables must be schema.table, not {', '.join(bad)}",
            suggestions=[f"Run `phlo fivetran tables {connection_id}` to list them"],
        )
    if schedule not in SCHEDULES:
        raise PhloConfigError(
            message=f"fivetran {name}: schedule must be 'phlo' or 'fivetran', not {schedule!r}"
        )
    # ast-grep-ignore: no-tool-name-check, reason: a value of this package's schedule setting
    if schedule == "fivetran" and cron:
        raise PhloConfigError(
            message=f"fivetran {name}: cron= starts syncs, but schedule='fivetran' leaves "
            "that to Fivetran's own schedule",
            suggestions=["Drop cron=, or use schedule='phlo' to let phlo start syncs"],
        )
    for label, value in (("api_key", api_key), ("api_secret", api_secret)):
        if reference_name(value) is None:
            raise PhloConfigError(
                message=f"fivetran {name}: {label} must be a secret reference such as "
                f"{DEFAULT_API_KEY if label == 'api_key' else DEFAULT_API_SECRET}",
                suggestions=["Never put Fivetran credentials in pipeline code"],
            )
    if max_runtime_seconds < 1:
        raise PhloConfigError(message=f"fivetran {name}: max_runtime_seconds must be positive")


def _check_tables(source: FivetranSource, landed: list[str]) -> None:
    """Fail before syncing when a declared table is not one the connection lands."""
    missing = sorted(set(source.tables) - set(landed))
    if missing:
        raise FivetranError(
            f"Fivetran connection {source.connection_id} does not land "
            f"{', '.join(missing)} (it lands {', '.join(landed) or 'no enabled tables'}). "
            "Enable the tables in Fivetran or update tables= in the pipeline."
        )


def _build_run(
    source: FivetranSource, client_factory: ClientFactory
) -> Callable[[RuntimeContext], Iterator[MaterializeResult]]:
    def run(runtime: RuntimeContext) -> Iterator[MaterializeResult]:
        log = runtime.logger
        client = client_factory(source)
        landed = client.enabled_tables(source.connection_id)
        _check_tables(source, landed)
        record_only = (
            # ast-grep-ignore: no-tool-name-check, reason: a value of this package's schedule setting
            source.schedule == "fivetran" and (runtime.tags or {}).get(WATCH_TRIGGER_TAG) == "watch"
        )
        evidence: SyncEvidence
        if record_only:
            evidence = client.last_sync(source.connection_id)
        else:
            evidence = client.sync(
                source.connection_id,
                timeout_seconds=source.max_runtime_seconds,
                force=source.force,
            )
            if source.schedule == "phlo" and evidence.connection.schedule_type == "auto":
                log_event(
                    log,
                    "warning",
                    "fivetran_schedule_also_on",
                    connection_id=source.connection_id,
                    message=(
                        "Fivetran also syncs this connection on its own schedule; phlo records "
                        "only the syncs it starts. Set the connection's schedule to manual in "
                        "Fivetran, or use schedule='fivetran' to record Fivetran's syncs."
                    ),
                )
        undeclared = sorted(set(landed) - set(source.tables)) if source.tables else []
        if undeclared:
            log_event(
                log,
                "warning",
                "fivetran_undeclared_tables",
                connection_id=source.connection_id,
                tables=undeclared,
            )
        output_tables = list(source.tables) or landed
        log_event(
            log,
            "info",
            "fivetran_sync_recorded",
            connection_id=source.connection_id,
            succeeded_at=evidence.metadata()["fivetran_succeeded_at"],
            triggered=evidence.triggered,
            tables=len(output_tables),
        )
        yield MaterializeResult(
            metadata={
                **evidence.metadata(),
                "output_tables": output_tables,
                "fivetran_undeclared_tables": undeclared,
                "source_state": {
                    "fivetran_succeeded_at": evidence.metadata()["fivetran_succeeded_at"]
                },
            },
            status="ok",
        )

    return run


def _build_watch(
    source: FivetranSource, client_factory: ClientFactory, interval_seconds: int
) -> WatchSpec:
    def change_key() -> str | None:
        connection = client_factory(source).get_connection(source.connection_id)
        connection.check_sync_state()
        if not connection.has_completed_sync:
            return None
        return connection.last_completed_at.isoformat()

    return WatchSpec(fn=change_key, interval_seconds=interval_seconds)


def fivetran(
    connection_id: str,
    *,
    name: str | None = None,
    tables: Sequence[str] = (),
    schedule: Literal["phlo", "fivetran"] = "phlo",
    cron: str | None = None,
    force: bool = False,
    api_key: str = DEFAULT_API_KEY,
    api_secret: str = DEFAULT_API_SECRET,
    group: str = "fivetran",
    watch_interval_seconds: int = 300,
    owner: str | None = None,
    freshness_hours: tuple[int, int] | None = None,
    max_runtime_seconds: int = 3 * 3600,
    max_retries: int = 1,
    retry_delay_seconds: int = 300,
    pii: Mapping[str, str] | None = None,
    on_schema_change: str | None = None,
    retention: Mapping[str, Any] | None = None,
    approve: bool = False,
    change_tracking: bool | Mapping[str, Any] | None = None,
    client_factory: ClientFactory | None = None,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Declare a Fivetran connection as the asset ``fivetran_<name>``.

    ``connection_id`` is the id of a connection that already exists in
    Fivetran (its Setup tab, or ``phlo fivetran connections``). ``name``
    defaults to the decorated function's name; its docstring becomes the
    asset's description.

    ``tables`` lists the destination tables the connection lands, as
    ``schema.table`` (``phlo fivetran tables <connection_id>`` prints them).
    Declared tables are checked before every sync, and the asset's lineage
    names them up front. Omitted, each run records the tables Fivetran has
    enabled.

    ``schedule="phlo"`` (default): phlo starts syncs, from ``cron=``,
    ``phlo run`` or a downstream run. ``schedule="fivetran"``: Fivetran
    keeps its own schedule and a sensor records each sync it finishes, checking
    every ``watch_interval_seconds``.

    ``force=True`` restarts a sync that is already running; otherwise phlo
    waits for the running sync and records it.

    ``api_key`` and ``api_secret`` are references to project secrets, by
    default ``${FIVETRAN_API_KEY}`` and ``${FIVETRAN_API_SECRET}``; set them
    with ``phlo secrets set``. Nothing is assumed when they are not set.

    ``pii``, ``on_schema_change``, ``approve`` and ``change_tracking`` are shared
    ingestion policies that need phlo to see rows before they are written;
    Fivetran writes them itself, so they are refused. Use Fivetran's own column hashing and
    blocking instead. ``retention`` applies to the landed tables and needs
    them in the project's table store.
    """
    resolve_ingest_policies(
        provider="fivetran",
        support=FIVETRAN_INGESTION_SUPPORT,
        pii=pii,
        on_schema_change=on_schema_change,
        approve=approve,
        change_tracking=change_tracking,
    )
    retention_policy = normalize_retention(retention)
    declared = tuple(dict.fromkeys(str(table).strip() for table in tables))
    if retention_policy is not None and not declared:
        raise PhloConfigError(
            message="fivetran: retention= needs tables= so it knows which tables to trim",
        )
    if watch_interval_seconds < 30:
        raise PhloConfigError(
            message="fivetran: watch_interval_seconds must be at least 30 "
            "(Fivetran's API is rate limited)"
        )

    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        source_name = name or getattr(func, "__name__", "")
        _validate(
            source_name,
            connection_id,
            declared,
            schedule,
            cron,
            api_key,
            api_secret,
            max_runtime_seconds,
        )
        source = FivetranSource(
            name=source_name,
            connection_id=connection_id.strip(),
            tables=declared,
            schedule=schedule,
            force=force,
            api_key=api_key,
            api_secret=api_secret,
            max_runtime_seconds=max_runtime_seconds,
        )
        factory = client_factory or _default_client
        description = (func.__doc__ or "").strip() or (
            f"Fivetran connection {source.connection_id}"
            + (f" landing {', '.join(declared)}" if declared else "")
        )
        spec = AssetSpec(
            key=source.asset_key,
            group=group,
            description=description,
            kinds={"fivetran", "ingestion"},
            tags={
                "provider": "fivetran",
                "asset_type": "ingestion",
                "source": "fivetran",
            },
            metadata={
                "provider": "fivetran",
                "phlo/source_kind": "fivetran",
                "fivetran_connection_id": source.connection_id,
                "fivetran_schedule": schedule,
                "output_tables": list(declared),
                "group": group,
                **({"owner": owner} if owner else {}),
                **retention_metadata(retention_policy, list(declared)),
            },
            partitions=None,
            resources=set(),
            run=RunSpec(
                fn=_build_run(source, factory),
                # phlo bounds the whole run; the client stops waiting a little earlier
                # so a timeout reports the sync state rather than a killed run.
                max_runtime_seconds=max_runtime_seconds + 120,
                max_retries=max_retries,
                retry_delay_seconds=retry_delay_seconds,
                cron=cron,
                freshness_hours=freshness_hours,
                watch=(
                    _build_watch(source, factory, watch_interval_seconds)
                    # ast-grep-ignore: no-tool-name-check, reason: a value of this package's schedule setting
                    if schedule == "fivetran"
                    else None
                ),
            ),
            checks=[],
        )
        _FIVETRAN_ASSETS[:] = [item for item in _FIVETRAN_ASSETS if item.key != spec.key]
        _FIVETRAN_ASSETS.append(spec)
        cast(Any, func)._phlo_fivetran_source = source
        cast(Any, func)._phlo_asset_keys = (spec.key,)
        return func

    return decorator


__all__ = [
    "FIVETRAN_INGESTION_SUPPORT",
    "FivetranSource",
    "clear_fivetran_assets",
    "fivetran",
    "get_fivetran_assets",
]
