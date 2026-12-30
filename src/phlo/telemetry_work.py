"""Tell the hook bus about every run, step and stage that ends.

Loads, models and checks are events on the hook bus because the code that does
them sends one. The work around them is only known to the observe runtime: when
a step began and ended, which run it belongs to, and which step a stage is part
of. This drain passes that on, so an exporter can show a run as one piece.
"""

from __future__ import annotations

import contextlib
import json
from collections import OrderedDict
from datetime import datetime
from typing import TYPE_CHECKING, Any

from phlo.hooks.events import HookCorrelation, WorkEvent

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

_KINDS = {"pipeline.run": "run", "pipeline.step": "step", "pipeline.stage": "stage"}
_MOST_STEPS = 1_000


class WorkDrain:
    """Telemetry drain that sends a :class:`WorkEvent` for each ended run, step and stage."""

    name = "work"
    is_remote = False

    def __init__(self) -> None:
        # Rows that each step still under way has written, by the step's span id.
        self._rows: OrderedDict[str, int] = OrderedDict()

    def emit_batch(self, events: Sequence[Any]) -> None:
        """Send the batch's runs, steps and stages to the hook bus."""
        self._send([event.data for event in events])

    def emit_raw(self, payloads: Sequence[bytes]) -> None:
        """Send already-serialized events."""
        self._send([json.loads(payload) for payload in payloads])

    def flush(self) -> None:
        """Nothing is held back."""

    def close(self) -> None:
        """Nothing is held open."""

    def _send(self, records: Sequence[Mapping[str, Any]]) -> None:
        from phlo.hooks.bus import get_hook_bus

        for record in records:
            # One unreadable record, or one failing hook, must not cost the others.
            with contextlib.suppress(Exception):
                self._count_rows(record)
                if (event := work_event(record)) is not None:
                    rows = self._rows.pop(event.correlation.span_id or "", None)
                    if rows is not None:
                        event.attributes.setdefault("rows", rows)
                    get_hook_bus().emit(event)

    def _count_rows(self, record: Mapping[str, Any]) -> None:
        """Add what one asset wrote to its step, whose own event comes later."""
        if record.get("event") != "asset.materialize":
            return
        rows = (record.get("attributes") or {}).get("rows_out")
        step = (record.get("correlation") or {}).get("parent_span_id")
        if step and isinstance(rows, int):
            self._rows[step] = self._rows.get(step, 0) + rows
            # Steps that never ended (a killed worker's) must not add up.
            while len(self._rows) > _MOST_STEPS:
                self._rows.popitem(last=False)


def work_event(record: Mapping[str, Any]) -> WorkEvent | None:
    """What a canonical event says about ended work; None for any other event."""
    kind = _KINDS.get(str(record.get("event")))
    ended = _moment(record.get("ended_at")) or _moment(record.get("observed_at"))
    if kind is None or ended is None:
        return None
    correlation = record.get("correlation") or {}
    attributes = record.get("attributes") or {}
    extra = correlation.get("extra") or {}
    error = record.get("error") or {}
    job = extra.get("job_name") or correlation.get("job_id")
    names = {
        "run": job,
        "step": attributes.get("step") or correlation.get("asset_key"),
        "stage": attributes.get("stage"),
    }
    return WorkEvent(
        event_type="work.end",
        timestamp=ended,
        kind=kind,
        name=str(names[kind] or kind),
        outcome=str(record.get("outcome") or "unknown"),
        started_at=_moment(record.get("started_at")) or ended,
        parent_span_id=correlation.get("parent_span_id"),
        error=attributes.get("error_message") or error.get("message"),
        attributes=dict(attributes),
        correlation=HookCorrelation(
            trace_id=correlation.get("trace_id"),
            span_id=correlation.get("span_id"),
            run_id=correlation.get("run_id"),
            asset_key=correlation.get("asset_key"),
            job_name=job,
            partition_key=correlation.get("partition_key"),
            check_name=attributes.get("check"),
        ),
    )


def _moment(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return None
