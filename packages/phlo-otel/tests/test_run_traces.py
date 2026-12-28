"""What a run looks like once it is exported: one trace, and lines a person can read."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode
from phlo.hooks.events import HookCorrelation, IngestionEvent, LogEvent, WorkEvent

from phlo_otel import hooks_plugin
from phlo_otel.hooks_plugin import OtelHookPlugin
from phlo_otel.provider import _GivenIds

RUN = "run-1"
BEGAN = datetime(2025, 3, 3, 9, 0, tzinfo=UTC)


@pytest.fixture
def spans(monkeypatch: pytest.MonkeyPatch) -> InMemorySpanExporter:
    exporter = InMemorySpanExporter()
    provider = TracerProvider(id_generator=_GivenIds())
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(hooks_plugin, "get_tracer", lambda: provider.get_tracer("test"))
    return exporter


@pytest.fixture
def lines(monkeypatch: pytest.MonkeyPatch) -> list:
    records: list = []
    monkeypatch.setattr(
        hooks_plugin, "get_log_emitter", lambda: SimpleNamespace(emit=records.append)
    )
    return records


def _work(kind: str, name: str, seconds: float, **fields) -> WorkEvent:
    ids = {key: fields.pop(key, None) for key in ("trace_id", "span_id", "partition_key")}
    return WorkEvent(
        event_type="work.end",
        kind=kind,
        name=name,
        outcome=fields.pop("outcome", "success"),
        started_at=BEGAN,
        timestamp=BEGAN + timedelta(seconds=seconds),
        correlation=HookCorrelation(run_id=RUN, **ids),
        **fields,
    )


def test_a_run_is_one_trace_whatever_trace_its_steps_began(spans, lines) -> None:
    plugin = OtelHookPlugin()
    # A step starts a trace of its own, and a stage ends before its step, and a step before its run.
    plugin._handle_work(
        _work("stage", "write", 1, trace_id="aa" * 16, span_id="02" * 8, parent_span_id="01" * 8)
    )
    plugin._handle_work(_work("step", "dlt_orders", 2, trace_id="aa" * 16, span_id="01" * 8))
    plugin._handle_work(_work("step", "fct_sales", 1, trace_id="bb" * 16, span_id="03" * 8))
    plugin._handle_work(_work("run", "materialize", 4))

    by_name = {span.name: span for span in spans.get_finished_spans()}
    run, step = by_name["run materialize"], by_name["dlt_orders"]
    assert len({span.context.trace_id for span in by_name.values()}) == 1
    assert run.parent is None
    assert step.parent.span_id == by_name["fct_sales"].parent.span_id == run.context.span_id
    assert by_name["write"].parent.span_id == step.context.span_id
    assert run.end_time - run.start_time == 4_000_000_000


def test_a_load_counts_once_and_lasts_as_long_as_it_took(spans) -> None:
    plugin = OtelHookPlugin()
    for event_type, metrics in (
        ("ingestion.start", {}),
        ("ingestion.end", {"total_elapsed_seconds": 2.5}),
    ):
        plugin._handle_ingestion(
            IngestionEvent(
                event_type=event_type,
                asset_key="dlt_orders",
                table_name="raw.orders",
                group_name="shop",
                run_id=RUN,
                metrics=metrics,
                timestamp=BEGAN,
            )
        )

    (span,) = spans.get_finished_spans()
    assert span.name == "ingestion.raw.orders"
    assert span.end_time - span.start_time == 2_500_000_000


def test_runs_and_steps_say_how_they_ended(spans, lines) -> None:
    plugin = OtelHookPlugin()
    plugin._handle_work(_work("stage", "write", 1))
    plugin._handle_work(
        _work("step", "dlt_orders", 2.5, partition_key="2025-03-03", attributes={"rows": 24})
    )
    plugin._handle_work(
        _work("step", "dlt_payments", 1, outcome="failure", error="No such file: payments.csv")
    )
    plugin._handle_work(_work("run", "materialize", 4, outcome="cancelled"))

    assert [(line.severity_text, line.body) for line in lines] == [
        ("INFO", "dlt_orders (2025-03-03) finished in 2.5 s, 24 rows"),
        ("ERROR", "dlt_payments failed after 1.0 s: No such file: payments.csv"),
        ("INFO", "run materialize ended after 4.0 s: cancelled"),
    ]
    failed = next(span for span in spans.get_finished_spans() if span.name == "dlt_payments")
    assert failed.status.status_code is StatusCode.ERROR


def _log(message: str, logger: str = "phlo.x", level: str = "info", **metadata) -> LogEvent:
    return LogEvent(
        event_type="log.record", logger=logger, level=level, message=message, metadata=metadata
    )


def test_a_line_says_what_it_is_about(lines) -> None:
    OtelHookPlugin()._handle_log_record(
        _log("load_failed", table="raw.orders", module="x", line=3, trace_id="ab", note="n" * 500)
    )

    (line,) = lines
    assert line.body == f"load_failed table=raw.orders note={'n' * 200}..."
    assert line.attributes["phlo.metadata.module"] == "x"


def test_setup_notices_and_export_problems_are_not_exported(lines) -> None:
    plugin = OtelHookPlugin()
    plugin._handle_log_record(_log("auth_dev_mode_active", level="warning", standing=True))
    plugin._handle_log_record(
        _log("Transient error", logger="opentelemetry.exporter.otlp", level="warning")
    )

    assert lines == []
