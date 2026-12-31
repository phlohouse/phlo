"""Turn one run's events into a tree: steps, attempts, stages, and their work.

Events carry the coordinates the tree is built from:

- an operation (a step, a stage, a query, a commit) has a ``span_id`` of its
  own, a duration, and the ``parent_span_id`` of the operation it ran inside;
- a point event (a log line, a check result) carries the ``span_id`` of the
  operation it happened in.

So a log line lands under the stage that wrote it, and a query under the
stage that ran it, without either naming the other.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any

from phlo.runs.code_version import CodeVersion, from_attributes
from phlo.runs.journal import (
    PRIVATE_RUN_EVENT,
    SETTLES_AFTER,
    SILENT_AFTER,
    is_operation,
    quiet_for,
)
from phlo.runs.services import (
    SERVICE_EVENTS,
    ServiceEvent,
    ServiceReport,
    describe,
    report_from_events,
)

STEP_EVENT = "pipeline.step"
STAGE_EVENT = "pipeline.stage"
RUN_EVENT = "pipeline.run"
LOG_EVENT = "application.log"
STARTED_EVENT = "work.started"

# A table store committed a write: Iceberg's own event, or any other store's.
_COMMIT_EVENTS = {"iceberg.commit", "table.commit"}

# Bookkeeping events: kept in the journal, shown only when asked for.
_DETAIL_EVENTS = {"phlo.observation", "phlo.lineage", "ingestion.extract", "ingestion.load"}


@dataclass
class Node:
    """One thing that happened: an operation or a point event."""

    kind: str
    event: str
    label: str
    summary: str = ""
    outcome: str = "success"
    severity: str = "info"
    at: str = ""
    duration_ms: float | None = None
    attributes: dict[str, Any] = field(default_factory=dict)
    error: dict[str, Any] | None = None
    detail: bool = False
    children: list[Node] = field(default_factory=list)

    @property
    def failed(self) -> bool:
        """Whether this node itself reports failure."""
        return self.outcome == "failure"

    def to_dict(self) -> dict[str, Any]:
        """Plain-data form for ``--json``."""
        return {
            "kind": self.kind,
            "event": self.event,
            "label": self.label,
            "summary": self.summary,
            "outcome": self.outcome,
            "severity": self.severity,
            "at": self.at,
            "duration_ms": self.duration_ms,
            "attributes": self.attributes,
            "error": self.error,
            "children": [child.to_dict() for child in self.children],
        }


@dataclass
class Started:
    """A note that a step or a stage began; its result is a separate event."""

    at: str
    kind: str
    name: str
    step: str
    span: str = ""


@dataclass
class Attempt:
    """One try at a step."""

    number: int
    node: Node

    @property
    def failed(self) -> bool:
        """Whether this try failed."""
        return self.node.failed


@dataclass
class Step:
    """A step of the run (an asset or a check) and every try at it."""

    key: str
    attempts: list[Attempt] = field(default_factory=list)
    # Checks that ran as steps of their own after the asset was built, and failed.
    failed_checks: list[Node] = field(default_factory=list)

    @property
    def last(self) -> Attempt:
        """The try that decided the step."""
        return self.attempts[-1]

    @property
    def failed(self) -> bool:
        """A step failed when its last try failed, or a blocking check on it did."""
        return self.last.failed or bool(self.failed_checks)

    @property
    def status(self) -> str:
        """``failed``, ``cancelled`` or ``ok``."""
        if self.failed:
            return "failed"
        return "cancelled" if self.last.node.outcome == "cancelled" else "ok"

    @property
    def assets(self) -> list[str]:
        """The assets it built: several when a provider built them together."""
        together = self.last.node.attributes.get("assets")
        return [str(asset) for asset in together] if isinstance(together, list) else [self.key]

    @property
    def failed_asset(self) -> str | None:
        """The asset to name for its failure, when it is known which one failed."""
        if len(self.assets) == 1:
            return self.assets[0]
        named = [*(self.last.node.attributes.get("asset_errors") or {})]
        named += [str(check.attributes.get("asset")) for check in self.failed_checks]
        return next((asset for asset in named if asset in self.assets), None)

    def about(self, asset: str) -> Step | None:
        """What this step did for one of the assets it built; None when it left that one out."""
        if asset == self.key:
            return self
        attempts = [
            Attempt(attempt.number, node)
            for attempt in self.attempts
            if (node := _about(attempt.node, asset)) is not None
        ]
        if not attempts:
            return None
        checks = [node for node in self.failed_checks if node.attributes.get("asset") == asset]
        return Step(key=asset, attempts=attempts, failed_checks=checks)


def _about(node: Node, asset: str) -> Node | None:
    """One try at building several assets together, as a try at one of them."""
    if asset in (node.attributes.get("not_built") or []):
        return None
    # The step lasted as long as all of them; only the asset's own time is its own.
    own_time = node.attributes.get("asset_work_ms") or {}
    if isinstance(own_time, Mapping) and asset in own_time:
        node = replace(node, duration_ms=own_time[asset])
    errors = node.attributes.get("asset_errors")
    if not node.failed or not errors:
        return node  # The whole step went one way.
    if asset not in errors:
        return replace(node, outcome="success", severity="info", error=None)
    rest = {key: value for key, value in node.attributes.items() if not key.startswith("error_")}
    return replace(node, attributes=rest, error={"message": str(errors[asset])})


@dataclass
class RunTree:
    """A whole run."""

    run_id: str
    steps: list[Step] = field(default_factory=list)
    loose: list[Node] = field(default_factory=list)
    started_at: str = ""
    ended_at: str = ""
    duration_ms: float | None = None
    partition: str | None = None
    # Built on a private copy of the lakehouse (``phlo try``), not on the live tables.
    private: bool = False
    # The project's code it ran, when git could say.
    version: CodeVersion | None = None
    # Each asset's own partition: an unpartitioned one in the run has none.
    partitions: dict[str, str] = field(default_factory=dict)
    job: str | None = None
    finished: bool = False
    run_failed: bool | None = None
    cancelled: bool = False
    # Without a word for so long that a failed step is taken as its end.
    silent: bool = False
    # The command that carries on with it, when nothing works on it any more.
    carry_on: str = ""
    services: ServiceReport = field(default_factory=ServiceReport)
    assets: list[str] = field(default_factory=list)
    started: list[Started] = field(default_factory=list)
    # Spans of the operations that have reported their result, with when.
    reported: dict[str, str] = field(default_factory=dict)

    def open_work(self, moment: str | None = None) -> list[Started]:
        """Work that began (by ``moment``, if given) and has not reported a result."""
        return [
            note
            for note in self.started
            if (moment is None or note.at <= moment)
            and (
                note.span not in self.reported
                or (moment is not None and self.reported[note.span] > moment)
            )
        ]

    @property
    def lost_to(self) -> ServiceEvent | None:
        """The event that took away the container this run was running in.

        Only read as the end of the run when the run gave no verdict of its
        own, and either memory ran out or no step had reported: a container
        stopped by hand after the last step is not a failed run.
        """
        if self.run_failed is False:
            return None
        for event in self.services.went_down:
            if event.ran_the_run and (event.action == "out_of_memory" or not self.steps):
                return event
        return None

    @property
    def failed(self) -> bool:
        """Whether the run failed (its own verdict, else its steps')."""
        if self.run_failed is not None:
            return self.run_failed
        return any(step.failed for step in self.steps) or self.lost_to is not None

    @property
    def has_verdict(self) -> bool:
        """Whether the run itself, or what ran it, said how it ended."""
        return self.run_failed is not None

    @property
    def status(self) -> str:
        """``cancelled``, ``failed``, ``interrupted``, ``ok`` or ``running``."""
        if self.cancelled:
            return "cancelled"
        if self.carry_on:
            return "interrupted"
        if self.failed and (self.finished or self.silent):
            return "failed"
        return "ok" if self.finished else "running"

    def only(self, keys: set[str]) -> RunTree:
        """This run narrowed to some of its steps, judged on those steps alone."""
        steps = [step for step in self.steps if step.key in keys]
        whole = {step.key for step in steps}
        for step in self.steps:
            if step.key not in whole:
                parts = [step.about(asset) for asset in step.assets if asset in keys]
                steps += [part for part in parts if part is not None]
        # Cancelling or interrupting the run only cut off what had not finished: an
        # asset that was built, or that failed for good, before then keeps its result.
        cut_off = (
            not steps
            or any(step.status == "cancelled" for step in steps)
            or any(note.step in keys for note in self.open_work())
        )
        return RunTree(
            run_id=self.run_id,
            steps=steps,
            started_at=self.started_at,
            ended_at=self.ended_at,
            duration_ms=self.duration_ms,
            partition=self.partition,
            private=self.private,
            version=self.version,
            partitions={key: value for key, value in self.partitions.items() if key in keys},
            job=self.job,
            # Nothing in an interrupted run goes on, so what it finished is over.
            finished=self.finished or (bool(self.carry_on) and not cut_off),
            run_failed=any(step.failed for step in steps),
            cancelled=self.cancelled and cut_off,
            silent=self.silent,
            carry_on=self.carry_on if cut_off else "",
            services=self.services,
            assets=[asset for asset in self.assets if asset in keys],
        )

    def at_work(self, moment: str) -> str | None:
        """The deepest piece of work under way at a moment, as a path."""
        for step in self.steps:
            for attempt in reversed(step.attempts):
                path = _under_way(attempt.node, moment)
                if path is not None:
                    return " > ".join([step.key, *path])
        # Work that never reported back is only known by the note that it began.
        unfinished = self.open_work(moment)
        stages = [note for note in unfinished if note.kind == "stage"]
        for note in reversed(stages or unfinished):
            return note.step if note.kind == "step" else f"{note.step} > {note.name}"
        return None

    def last_work(self, moment: str) -> str | None:
        """The last thing the run recorded before a moment: work done or a line logged."""
        best: tuple[str, str] | None = None
        for step in self.steps:
            for attempt in step.attempts:
                for at, text in _recorded(attempt.node, [step.key]):
                    if at <= moment and (best is None or at >= best[0]):
                        best = (at, text)
        for node in self.loose:
            if not node.detail and node.at <= moment and (best is None or node.at >= best[0]):
                best = (node.at, _said(node, []))
        return best[1] if best else None

    def cause(self, asset: str | None = None) -> Cause | None:
        """The error that failed the run (or ``asset`` in it), with where it was raised."""
        failed = [step for step in self.steps if step.failed]
        for step in failed:
            if step.key == asset:
                return step_cause(step)
        if failed:
            return step_cause(failed[0])
        lost = self.lost_to
        if lost is None:
            return None
        times = sum(
            1
            for event in self.services.events
            if event.service == lost.service and event.action == lost.action
        )
        return Cause(
            step=self.at_work(lost.at) or (self.assets[0] if len(self.assets) == 1 else "run"),
            stage=None,
            error_type={"out_of_memory": "OutOfMemory"}.get(lost.action, "ContainerStopped"),
            message=f"the {lost.service} container, which was running this run, {describe(lost)}",
            last_work=self.last_work(lost.at),
            attempts=times,
            same_error_attempts=times,
        )

    def to_dict(self) -> dict[str, Any]:
        """Plain-data form for ``--json``."""
        cause = self.cause()
        return {
            "run_id": self.run_id,
            "status": self.status,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "duration_ms": self.duration_ms,
            "partition": self.partition,
            "private": self.private,
            "code_version": self.version.mark if self.version else None,
            "code_version_name": self.version.name if self.version else None,
            "job": self.job,
            "cause": cause.to_dict() if cause else None,
            "services": self.services.to_dict(),
            "steps": [
                {
                    "key": step.key,
                    "status": step.status,
                    "attempts": [
                        {"number": attempt.number, **attempt.node.to_dict()}
                        for attempt in step.attempts
                    ],
                }
                for step in self.steps
            ],
            "other": [node.to_dict() for node in self.loose],
        }


@dataclass
class Cause:
    """Why a step failed."""

    step: str
    stage: str | None
    error_type: str | None
    message: str
    file: str | None = None
    line: int | None = None
    function: str | None = None
    attempts: int = 1
    same_error_attempts: int = 1
    not_run: list[str] = field(default_factory=list)
    last_work: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Plain-data form for ``--json``."""
        return dict(self.__dict__)

    def words(self) -> list[str]:
        """The error, and in a line of its own why a retry was no use."""
        said, _, refused = self.message.partition(" (not retried: ")
        kind = f"{self.error_type}: " if self.error_type else ""
        # phlo's own errors name themselves, some with their code: "PhloConfigError (PHLO-005): ".
        named = kind and said.startswith((kind, f"{self.error_type} ("))
        lines = [said if named else f"{kind}{said}"]
        return [*lines, f"not retried: {refused.removesuffix(')')}"] if refused else lines


# -- building ------------------------------------------------------------------


def _correlation(event: Mapping[str, Any]) -> Mapping[str, Any]:
    value = event.get("correlation")
    return value if isinstance(value, Mapping) else {}


def _attributes(event: Mapping[str, Any]) -> dict[str, Any]:
    value = event.get("attributes")
    return dict(value) if isinstance(value, Mapping) else {}


def _time(event: Mapping[str, Any]) -> str:
    return str(event.get("started_at") or event.get("observed_at") or "")


def _number(value: Any) -> str:
    try:
        return f"{int(value):,}"
    except (TypeError, ValueError):
        return str(value)


def _summary(name: str, attrs: Mapping[str, Any], event: Mapping[str, Any]) -> str:
    """One short phrase saying what the event did, from its own fields."""
    correlation = _correlation(event)
    if name == LOG_EVENT:
        return str(attrs.get("message") or "")
    if name == STAGE_EVENT:
        rows = attrs.get("rows")
        counted = f"{_number(rows)} rows" if isinstance(rows, int) else ""
        return "  ".join(part for part in (str(attrs.get("detail") or ""), counted) if part)
    if name in _COMMIT_EVENTS:
        parts = [str(attrs.get("table") or correlation.get("table") or "")]
        if attrs.get("branch"):
            parts.append(f"on {attrs['branch']}")
        added, removed = attrs.get("rows_added"), attrs.get("rows_removed")
        if added is not None or removed is not None:
            parts.append(f"+{_number(added or 0)} -{_number(removed or 0)} rows")
        if attrs.get("snapshot_id_after"):
            parts.append(f"snapshot {attrs['snapshot_id_after']}")
        return "  ".join(p for p in parts if p)
    if name == "trino.query":
        parts = [str(attrs.get("query_class") or "query")]
        rows = attrs.get("row_count")
        if isinstance(rows, int) and rows >= 0:
            parts.append(f"{_number(rows)} rows")
        if attrs.get("rows_read"):
            parts.append(f"read {_number(attrs['rows_read'])} rows")
        if attrs.get("query_id"):
            parts.append(str(attrs["query_id"]))
        return "  ".join(parts)
    if name == "quality.check":
        verdict = "passed" if attrs.get("passed") else "failed"
        return f"{attrs.get('check_name') or 'check'} {verdict}"
    if name == "ingestion.stage":
        return str(attrs.get("destination") or "")
    if name == "asset.materialize":
        rows = attrs.get("rows_out")
        return f"{_number(rows)} rows" if rows is not None else ""
    if name.startswith("ingestion."):
        return str(attrs.get("table_name") or attrs.get("status") or "")
    return str(attrs.get("detail") or attrs.get("status") or "")


_KINDS = {
    STEP_EVENT: "step",
    STAGE_EVENT: "stage",
    LOG_EVENT: "log",
    "iceberg.commit": "commit",
    "table.commit": "commit",
    "trino.query": "query",
    "quality.check": "check",
    "asset.materialize": "materialize",
}
_LABELS = {
    "iceberg.commit": "commit",
    "table.commit": "commit",
    "trino.query": "query",
    "quality.check": "check",
    "asset.materialize": "materialized",
    "ingestion.stage": "load files",
}


def event_node(event: Mapping[str, Any]) -> Node:
    name = str(event.get("event") or "")
    attrs = _attributes(event)
    error = event.get("error")
    if name == STAGE_EVENT:
        label = str(attrs.get("stage") or "stage")
    elif name == STEP_EVENT:
        label = step_key(event)
    elif name == LOG_EVENT:
        label = str(attrs.get("level") or event.get("severity") or "info").lower()
    else:
        label = _LABELS.get(name, name)
    return Node(
        kind=_KINDS.get(name, "event"),
        event=name,
        label=label,
        summary=_summary(name, attrs, event),
        outcome=str(event.get("outcome") or "success"),
        severity=str(event.get("severity") or "info"),
        at=_time(event),
        # A model built together with others reports its own build time.
        duration_ms=attrs.get("work_ms") or event.get("duration_ms"),
        attributes=attrs,
        error=dict(error) if isinstance(error, Mapping) and error.get("message") else None,
        # phlo's metric-style telemetry lines restate an event already in the tree.
        detail=name in _DETAIL_EVENTS
        or (name == LOG_EVENT and attrs.get("logger") == "phlo.telemetry"),
    )


def retry_number(event: Mapping[str, Any]) -> int | None:
    extra = _correlation(event).get("extra")
    value = extra.get("retry_number") if isinstance(extra, Mapping) else None
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def step_key(event: Mapping[str, Any]) -> str:
    attrs = _attributes(event)
    return str(
        _correlation(event).get("asset_key")
        or attrs.get("step")
        or attrs.get("dagster_op")
        or "step"
    )


def _note_run_facts(tree: RunTree, event: Mapping[str, Any]) -> None:
    """Fold one event into the run's own facts: when, which partition, verdict."""
    correlation = _correlation(event)
    asset = correlation.get("asset_key")
    together = _attributes(event).get("assets") if event.get("event") == STEP_EVENT else None
    for name in [asset, *(together if isinstance(together, list) else [])]:
        if name and str(name) not in tree.assets:
            tree.assets.append(str(name))
    if partition := correlation.get("partition_key"):
        if tree.partition is None:
            tree.partition = str(partition)
        if asset:
            tree.partitions.setdefault(str(asset), str(partition))
    if correlation.get("job_id") and tree.job is None:
        tree.job = str(correlation["job_id"])
    moment = _time(event)
    if moment and (not tree.started_at or moment < tree.started_at):
        tree.started_at = moment
    ended = str(event.get("ended_at") or event.get("observed_at") or moment)
    if ended > tree.ended_at:
        tree.ended_at = ended
    if event.get("event") == RUN_EVENT:
        tree.finished = True
        tree.run_failed = event.get("outcome") == "failure"
        tree.cancelled = event.get("outcome") == "cancelled"
        tree.duration_ms = event.get("duration_ms")


def _file_nodes(
    tree: RunTree, nodes: list[tuple[Mapping[str, Any], Node]], owners: dict[str, Node]
) -> dict[str, Step]:
    """Put every node where it belongs: a step's try, inside other work, or loose."""
    steps: dict[str, Step] = {}
    checks: list[tuple[Mapping[str, Any], Node]] = []
    for event, node in nodes:
        correlation = _correlation(event)
        span = str(correlation.get("span_id") or "")
        parent = str(correlation.get("parent_span_id") or "")
        if owners.get(span) is node:
            if parent and parent in owners:
                owners[parent].children.append(node)
            elif node.kind == "step" and node.attributes.get("check"):
                checks.append((event, node))
            elif node.kind == "step":
                step = steps.setdefault(step_key(event), Step(key=step_key(event)))
                retry = retry_number(event)
                number = retry + 1 if retry is not None else len(step.attempts) + 1
                step.attempts.append(Attempt(number=number, node=node))
            else:
                _attach_loose(tree, steps, event, node)
        elif span and span in owners:
            owners[span].children.append(node)
        else:
            _attach_loose(tree, steps, event, node)

    for event, node in checks:
        _attach_check(tree, steps, event, node)
    return steps


def build_run_tree(
    run_id: str, events: Iterable[Mapping[str, Any]], *, now: datetime | None = None
) -> RunTree:
    """Build the tree of one run from its events."""
    everything = list(events)
    private = any(e.get("event") == PRIVATE_RUN_EVENT for e in everything)
    about_services = [e for e in everything if e.get("event") in SERVICE_EVENTS]
    ordered = sorted(
        (
            e
            for e in everything
            if e.get("event") not in SERVICE_EVENTS and e.get("event") != PRIVATE_RUN_EVENT
        ),
        key=lambda e: (_time(e), str(e.get("event_id") or "")),
    )
    tree = RunTree(run_id=run_id, private=private, services=report_from_events(about_services))
    owners: dict[str, Node] = {}
    owner_events: dict[str, Mapping[str, Any]] = {}
    nodes: list[tuple[Mapping[str, Any], Node]] = []

    for event in ordered:
        _note_run_facts(tree, event)
        if event.get("event") == RUN_EVENT:
            continue
        if event.get("event") == STARTED_EVENT:
            attrs = _attributes(event)
            tree.version = from_attributes(attrs) or tree.version
            tree.started.append(
                Started(
                    at=_time(event),
                    kind=str(attrs.get("kind") or ""),
                    name=str(attrs.get("name") or ""),
                    step=step_key(event),
                    span=str(_correlation(event).get("span_id") or ""),
                )
            )
            continue
        node = event_node(event)
        nodes.append((event, node))
        span = _correlation(event).get("span_id")
        if span and is_operation(event):
            tree.reported[str(span)] = str(
                event.get("ended_at") or event.get("observed_at") or _time(event)
            )
            current = owner_events.get(str(span))
            # Two operations cannot share a span; if events claim to, the
            # longest one is the span and the rest are its contents.
            if current is None or (event.get("duration_ms") or 0) > (
                current.get("duration_ms") or 0
            ):
                owners[str(span)] = node
                owner_events[str(span)] = event

    steps = _file_nodes(tree, nodes, owners)
    tree.steps = list(steps.values())
    for step in tree.steps:
        step.attempts.sort(key=lambda a: (a.number, a.node.at))
        for attempt in step.attempts:
            _sort(attempt.node)
        last = step.last.node
        if tree.cancelled and last.failed and last.attributes.get("stopped") is True:
            # Interrupted by the cancel: it did not fail, and has no cause to tell.
            last.outcome, last.severity, last.error = "cancelled", "warning", None
    if tree.run_failed is None:
        # No run verdict yet (the run's executor notes it as the run ends;
        # a run cut off before that only gets the sensor's, later): every
        # step having reported, and nothing after it for a while, is as
        # finished as this view can know.
        quiet = quiet_for(tree.ended_at, now)
        tree.finished = bool(tree.steps) and not tree.open_work() and quiet >= SETTLES_AFTER
        tree.silent = quiet >= SILENT_AFTER or tree.lost_to is not None
    if tree.duration_ms is None and tree.steps:
        tree.duration_ms = _span_ms(tree.started_at, tree.ended_at)
    return tree


def _attach_check(
    tree: RunTree, steps: dict[str, Step], event: Mapping[str, Any], node: Node
) -> None:
    """File a check that ran as a step of its own under the asset it checked.

    It is not another attempt at the asset: what it recorded joins the asset's
    last try, and its error, if any, fails the asset's step.
    """
    node.label = f"check {node.attributes['check']}"
    # A check of an asset built together with others belongs to their shared step.
    asset = step_key(event)
    node.attributes["asset"] = asset
    step = steps.get(asset) or next((s for s in steps.values() if asset in s.assets), None)
    if step is None:
        tree.loose.append(node)
        return
    step.last.node.children.extend(node.children)
    if node.failed:
        step.failed_checks.append(node)


def _attach_loose(
    tree: RunTree, steps: dict[str, Step], event: Mapping[str, Any], node: Node
) -> None:
    """File an event with no enclosing operation under its asset's last try."""
    key = _correlation(event).get("asset_key")
    step = steps.get(str(key)) if key else None
    if step is not None and step.attempts:
        step.last.node.children.append(node)
    else:
        tree.loose.append(node)


def _end(node: Node) -> str:
    """When a node's work ended, as a sortable time."""
    from datetime import datetime, timedelta

    if node.duration_ms is None:
        return node.at
    try:
        start = datetime.fromisoformat(node.at)
    except ValueError:
        return node.at
    ended = start + timedelta(milliseconds=float(node.duration_ms))
    return ended.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _under_way(node: Node, moment: str) -> list[str] | None:
    """Path of labels to the deepest work under ``node`` running at ``moment``."""
    if node.duration_ms is None or not node.at <= moment <= _end(node):
        return None
    for child in node.children:
        deeper = _under_way(child, moment)
        if deeper is not None:
            return [child.label, *deeper] if child.kind != "step" else deeper
    return []


def _said(node: Node, path: list[str]) -> str:
    if node.kind == "log":
        return f'"{node.summary}"'
    return " > ".join([*path, node.label])


def _recorded(node: Node, path: list[str]) -> list[tuple[str, str]]:
    """Everything under ``node`` with the time it was recorded."""
    found = []
    for child in node.children:
        if child.detail:
            continue
        found.append((_end(child), _said(child, path)))
        found.extend(_recorded(child, [*path, child.label]))
    return found


def _sort(node: Node) -> None:
    node.children.sort(key=lambda child: child.at)
    for child in node.children:
        _sort(child)


def _span_ms(start: str, end: str) -> float | None:
    from datetime import datetime

    try:
        first = datetime.fromisoformat(start)
        last = datetime.fromisoformat(end)
    except ValueError:
        return None
    return max((last - first).total_seconds() * 1000.0, 0.0)


# -- cause ---------------------------------------------------------------------


_NOT_RETRIED = "NonRetryableRunError"
# What orchestrators raise around the words of a failure: dagster.Failure, and phlo-dbos's own.
_ORCHESTRATOR_FAILURES = {"Failure", "StepFailed", "GroupFailed"}


def _error_text(node: Node) -> tuple[str | None, str]:
    error = node.error or {}
    error_type = node.attributes.get("error_type") or error.get("exception_type")
    code = error.get("code")
    if not error_type and isinstance(code, str) and code:
        error_type = code
    message = str(node.attributes.get("error_message") or error.get("message") or "")
    if error_type and message.startswith(f"{error_type}: "):
        # A message that already names its type (a step failure's description).
        message = message[len(f"{error_type}: ") :]
    if error_type in _ORCHESTRATOR_FAILURES and message:
        # The orchestrator's wrapper says only that the step failed; its
        # message names the error itself.
        error_type = None
    if error_type == _NOT_RETRIED:
        # phlo's wrapper names the error itself in front of its message.
        named, parted, said = message.partition(": ")
        if parted and named.isidentifier():
            error_type, message = named, said
    return (str(error_type) if error_type else None), message


def _failed_stage(node: Node) -> Node | None:
    """The deepest failed stage under a step."""
    found: Node | None = None
    for child in node.children:
        if child.kind == "stage" and child.failed:
            found = _failed_stage(child) or child
    return found


def step_cause(step: Step) -> Cause:
    """The error that failed a step, with where it was raised."""
    last = step.last.node
    if not last.failed and step.failed_checks:
        check = step.failed_checks[0]
        error_type, message = _error_text(check)
        return Cause(
            step=step.key,
            stage=check.label,
            error_type=error_type,
            message=message or "the check failed without reporting an error",
        )
    stage = _failed_stage(last)
    source = last if last.error else (stage or last)
    error_type, message = _error_text(source)
    if not message and stage is not None:
        error_type, message = _error_text(stage)
    same = sum(1 for attempt in step.attempts if _error_text(attempt.node)[1] == message)
    planned = next(
        (
            c.attributes["plan"]
            for c in last.children
            if c.kind == "stage" and "plan" in c.attributes
        ),
        None,
    )
    ran = {child.label for child in last.children if child.kind == "stage"}
    not_run = (
        [str(name) for name in planned if str(name) not in ran] if isinstance(planned, list) else []
    )
    line = last.attributes.get("error_line")
    return Cause(
        step=step.key,
        stage=stage.label if stage else None,
        error_type=error_type,
        message=message or "the step failed without reporting an error",
        file=last.attributes.get("error_file"),
        line=int(line) if isinstance(line, int | str) and str(line).isdigit() else None,
        function=last.attributes.get("error_function"),
        attempts=len(step.attempts),
        same_error_attempts=same,
        not_run=not_run,
    )
