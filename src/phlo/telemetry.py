"""phlo bridge to the phlo-observe SDK (``observe-core`` + ``phlo-observe``).

All phlo-internal canonical logs, metrics, and operation events route through
this module. Emission remains fail-open when observability is disabled or its
runtime cannot initialize, so telemetry never breaks pipeline execution.

Configuration is environment-driven via ``configure_phlo``:

- ``OBSERVE_HTTP_ENDPOINT`` enables emission and appends an HTTP drain
  (``OBSERVE_HTTP_TOKEN`` / ``OBSERVE_HTTP_API_KEY`` supply credentials).
- ``OBSERVE_DRAINS`` selects drains explicitly (``console,http,...``). The
  name ``pretty`` is also accepted: it is phlo's own human-readable drain
  (``phlo_observe_plugin.presentation.PrettyDrain``), filtered out of the
  drain list the SDK parses (passed as an explicit override — the env var
  itself is never mutated) and registered on the runtime afterwards.
- ``PHLO_OBSERVE_PRETTY`` (``1``/``true``/``yes``/``on``) attaches the pretty
  drain without naming it in ``OBSERVE_DRAINS``. With no other drains or
  endpoint configured it replaces the SDK's console-drain default.
- ``PHLO_OBSERVE_PRETTY_VERBOSE`` renders the pretty drain in ``verbose``
  mode — secondary events and diagnostic fields join the output — and
  preserves the orchestrator's full framework log stream (see below).
- ``PHLO_OBSERVE_ENABLED=false`` disables emission outright; ``true`` enables
  the SDK defaults even without an endpoint.
- With neither endpoint nor drains configured the runtime stays disabled so
  plain installs emit nothing.

When the pretty drain is enabled it is the primary human-facing surface, so
``dagster_run_scope``/``dagster_step`` quiet the run's framework console
loggers to ``WARNING`` at scope entry — the pretty event stream leads the
terminal. The decision is made inside the run worker, where whether the
drain actually attached is knowable: when pretty was requested but the
drain cannot run (missing or too-old SDK), the console is restored to
``DEBUG`` rather than left suppressed. ``PHLO_OBSERVE_PRETTY_VERBOSE`` or
``PHLO_LOG_LEVEL=DEBUG`` keeps the framework console at ``DEBUG``. This only
reshapes what the console *renders* — the Dagster event log and captured
``context.log`` records keep every event.

SDK surfaces are resolved lazily through ``importlib`` so importing phlo does
not initialize the observability runtime.
"""

from __future__ import annotations

import contextlib
import gc
import importlib
import logging
import os
import sys
import threading
from collections.abc import Container, Generator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from phlo.config.telemetry import TelemetryProcessSettings
from phlo.exceptions import redact_sensitive_text
from phlo.logging_context import get_logger

logger = get_logger(__name__)

_sdk: Any | None = None
_sdk_checked = False
_configured = False
_configure_failed = False
# True while the SDK builds its runtime. The SDK holds its runtime lock for the
# whole build, and anything it logs is routed back here as telemetry: reading
# the runtime from that log would wait on the lock this thread already holds.
_configuring = False
_enabled_override: bool | None = None
_pretty_drain_attached = False
_pretty_attach_attempted = False
_journal_drain_attached = False
_journal_drain: Any = None
_logging_context_tokens: ContextVar[tuple[Any, ...]] = ContextVar(
    "phlo_logging_context_tokens", default=()
)


def _import_optional(module_name: str, attr: str | None = None) -> Any | None:
    """Import an optional module/attribute; None when unavailable."""
    try:
        module = importlib.import_module(module_name)
        return getattr(module, attr) if attr else module
    except Exception:  # noqa: BLE001 - any failure means "optional dep absent"
        return None


def _sdk_module() -> Any | None:
    """Return the imported ``phlo_observe`` module, or None when unavailable."""
    global _sdk, _sdk_checked
    if _sdk_checked:
        return _sdk
    _sdk_checked = True
    _sdk = _import_optional("phlo_observe")
    if _sdk is None:
        logger.debug("phlo_observe_unavailable")
    return _sdk


def _observe_core() -> Any | None:
    """Return the ``observe_core`` module when the SDK is importable."""
    if _sdk_module() is None:
        return None
    return _import_optional("observe_core")


def available() -> bool:
    """Return whether the phlo-observe SDK is importable in this environment."""
    return _sdk_module() is not None


def requested() -> bool:
    """Return enablement intent without SDK initialization, even after runtime failure.

    Explicit configure(enabled=...) overrides win; otherwise read the environment afresh.
    """
    if _enabled_override is not None:
        return _enabled_override
    enabled_override = TelemetryProcessSettings().enabled
    if enabled_override is not None:
        return enabled_override
    return bool(
        os.environ.get("OBSERVE_HTTP_ENDPOINT")
        or any(name.strip() for name in os.environ.get("OBSERVE_DRAINS", "").split(","))
        or _want_pretty()
        or _journal_root() is not None
        or _exported()
    )


def _exported() -> bool:
    """Whether this process sends traces or log lines over OpenTelemetry.

    Its runs and steps are only known here, so they are followed also without a run journal.
    """
    if any(
        os.environ.get(name, "").strip()
        for name in (
            "OTEL_EXPORTER_OTLP_ENDPOINT",
            "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT",
            "OTEL_EXPORTER_OTLP_LOGS_ENDPOINT",
        )
    ):
        return True
    return any(
        os.environ.get(name, "").strip() == "otlp"
        for name in ("OTEL_TRACES_EXPORTER", "OTEL_LOGS_EXPORTER")
    )


def _journal_root() -> Any | None:
    """Where this process keeps its run journal, or None when it keeps none.

    A journal is kept when the process was asked for one (``PHLO_RUN_JOURNAL``,
    which the orchestrator services set) and it runs inside a project.
    """
    try:
        if not TelemetryProcessSettings().run_journal:
            return None
        from phlo.runs.journal import journal_root

        return journal_root()
    except Exception:  # noqa: BLE001  # reason: a journal problem must read as "no journal"
        return None


def enabled() -> bool:
    """Return whether emission is live: SDK present, configured, and enabled.

    Callers translating upstream events (hook plugins, adapters) should gate
    on this so a disabled or absent SDK costs one cheap check rather than a
    full translation whose emit() drops at the runtime anyway.
    """
    if _observe_core() is None or not _ensure_configured():
        return False
    try:
        runtime_mod = _import_optional("observe_core.runtime")
        if runtime_mod is None:
            return False
        return bool(runtime_mod.get_runtime().settings.enabled)
    except Exception:  # noqa: BLE001 - a broken check must read as disabled
        return False


@contextmanager
def _hidden_env(name: str) -> Generator[None, None, None]:
    """Unset one environment variable for the block, restoring it verbatim.

    Used to keep a phlo-only drain name (``pretty``) out of the SDK's
    OBSERVE_DRAINS env parse — pydantic-settings prepares the value before
    init precedence applies, so hiding the var is the only way an
    application-named drain can survive ``ObserveSettings`` construction.
    """
    saved = os.environ.pop(name, None)
    try:
        yield
    finally:
        if saved is not None:
            os.environ[name] = saved


def _want_pretty(
    drain_names: Container[str] | None = None, env: Mapping[str, str] | None = None
) -> bool:
    """Whether the pretty drain was requested via drains or the env flag."""
    env = os.environ if env is None else env
    if drain_names is None:
        drains_env = env.get("OBSERVE_DRAINS")
        drain_names = {n.strip() for n in (drains_env or "").split(",") if n.strip()}
    return "pretty" in drain_names or TelemetryProcessSettings.from_environment(env).pretty


def _pretty_verbose(env: Mapping[str, str] | None = None) -> bool:
    """Whether verbose pretty output was requested."""
    return TelemetryProcessSettings.from_environment(env).pretty_verbose


def _framework_debug_requested(env: Mapping[str, str] | None = None) -> bool:
    """Whether verbose/debug configuration asks for the full framework log.

    ``PHLO_OBSERVE_PRETTY_VERBOSE`` requests the verbose pretty surface and
    ``PHLO_LOG_LEVEL=DEBUG`` is phlo's general debug switch — either means the
    user opted into maximum terminal detail.
    """
    if _pretty_verbose(env):
        return True
    return TelemetryProcessSettings.from_environment(env).log_level.strip().upper() == "DEBUG"


def _pretty_drain_available() -> bool:
    """Whether this process can actually attach the pretty drain.

    Quieting the framework console is only safe when the replacement
    surface can run: the SDK, observe-core's drain registry, and the
    plugin's ``PrettyDrain`` must all be importable.
    """
    if _observe_core() is None:
        return False
    if _import_optional("phlo_observe_plugin.presentation", "PrettyDrain") is None:
        return False
    runtime_mod = _import_optional("observe_core.runtime")
    return hasattr(getattr(runtime_mod, "Runtime", None), "add_drain")


def _ensure_configured() -> bool:
    """Configure on first use from the main thread.

    Worker threads must not install a runtime: a late emission racing the
    process's own configuration would pick up whatever environment that
    thread sees and win the race. Worker emissions are dropped until the
    process is configured, matching the fail-open contract.
    """
    if _configuring:
        # A record logged while the runtime is being built (for example a
        # spool directory it cannot create) is dropped, not emitted.
        return False
    if threading.current_thread() is not threading.main_thread():
        # Emit through a runtime the process already configured; never
        # install one from here.
        return _configured and not _configure_failed
    return configure()


def _service_name() -> str:
    """The name this process reports itself by (its service, in a stack container)."""
    from phlo.config.settings import get_settings

    return get_settings().phlo_log_service_name or "phlo"


def configure(**overrides: Any) -> bool:
    """Configure the observe runtime once per process. Returns success.

    Idempotent: subsequent calls are no-ops. A configuration failure is
    logged and contained so emission sites never need error handling.
    """
    global _configured, _configure_failed, _configuring, _enabled_override
    if _configured:
        return not _configure_failed
    _enabled_override = overrides.get("enabled")
    _configured = True
    sdk = _sdk_module()
    if sdk is None:
        _configure_failed = True
        return False
    try:
        if not requested():
            overrides.setdefault("enabled", False)
        # ``pretty`` is phlo's human-readable drain, not an observe-core drain
        # name — the SDK's OBSERVE_DRAINS env source rejects unknown names
        # outright, before init values can take precedence. The name is
        # therefore split out here: the remaining drains go through an
        # explicit override, the env var is hidden for the duration of the
        # SDK's settings parse, and the drain registers on the runtime
        # afterwards.
        drains_env = os.environ.get("OBSERVE_DRAINS")
        drain_names = {n.strip() for n in (drains_env or "").split(",") if n.strip()}
        want_pretty = _want_pretty(drain_names)
        journal_dir = _journal_root()
        if "pretty" in drain_names:
            # An empty remainder suppresses the SDK's console-drain default:
            # the pretty drain replaces it.
            overrides.setdefault("drains", ",".join(sorted(drain_names - {"pretty"})))
        elif want_pretty and not drain_names:
            # PHLO_OBSERVE_PRETTY with no explicit drains: pretty replaces the
            # console-drain default rather than doubling output alongside it.
            overrides.setdefault("drains", [])
        elif os.environ.get("OBSERVE_HTTP_ENDPOINT") and not drains_env:
            # Replace the SDK's default console drain with the HTTP drain that
            # configure_phlo appends for the endpoint; duplicate stdout noise is
            # never the right default inside a production process.
            overrides.setdefault("drains", [])
        elif (journal_dir is not None or _exported()) and not drains_env:
            # The run journal or the hook bus reads the events: nothing is printed.
            overrides.setdefault("drains", [])
        overrides.setdefault("service_name", _service_name())
        _configuring = True
        try:
            with (
                _hidden_env("OBSERVE_DRAINS")
                if "pretty" in drain_names
                else contextlib.nullcontext(),
                # The generated stack passes an empty endpoint when no observer
                # runs. The SDK takes any value as one to deliver to, and every
                # command would then retry an address that does not exist.
                contextlib.nullcontext()
                if os.environ.get("OBSERVE_HTTP_ENDPOINT", "").strip()
                else _hidden_env("OBSERVE_HTTP_ENDPOINT"),
            ):
                runtime = sdk.configure_phlo(**overrides)
        finally:
            _configuring = False
        # A remote drain that cannot be reached must not hold back the run
        # journal and the terminal view, which share its delivery thread.
        from phlo.telemetry_remote import detach_remote_drains

        detach_remote_drains(runtime)
        runtime.enrichers.append(_WithoutSecrets())
        if want_pretty:
            _attach_pretty_drain(runtime)
        if journal_dir is not None:
            _attach_journal_drain(runtime, journal_dir)
        _attach_work_drain(runtime)
        _flush_when_worker_exits()
    except Exception as exc:  # noqa: BLE001 - telemetry config must never abort startup
        logger.warning("phlo_observe_configure_failed", error=str(exc))
        _configure_failed = True
        return False
    return True


def configure_run_journal() -> bool:
    """Configure telemetry with this process's run journal attached. Returns success.

    A command that loads its project's settings itself may have logged before
    that (``PHLO_LOG_LEVEL=DEBUG``), which configured telemetry without the
    journal or the exporter the project asks for. That configuration is delivered and replaced.
    Call it from the main thread, before any run starts.
    """
    global _configured, _configure_failed, _pretty_drain_attached, _pretty_attach_attempted
    without_journal = _journal_drain is None and _journal_root() is not None
    if _configured and (without_journal or (requested() and not enabled())):
        _shutdown_runtime()
        _configured = _configure_failed = False
        _pretty_drain_attached = _pretty_attach_attempted = False
    return configure()


def _flush_when_worker_exits() -> None:
    """In a ``multiprocessing`` worker, deliver queued events before it exits.

    The observe runtime delivers events on a background thread and flushes
    them from an ``atexit`` handler, but a ``multiprocessing`` worker (a
    Dagster step worker, for example) ends with ``os._exit`` and never runs
    ``atexit``. Its last events (a step's write, checks and outcome) were
    lost whenever the delivery thread lagged behind. ``multiprocessing``
    runs its own finalizers as such a worker ends, so flush from one.
    """
    import multiprocessing
    from multiprocessing import util

    if multiprocessing.parent_process() is None:
        return
    util.Finalize(None, _shutdown_runtime, exitpriority=100)


def _shutdown_runtime() -> None:
    runtime = _import_optional("observe_core.runtime")
    if runtime is not None and hasattr(runtime, "shutdown"):
        with contextlib.suppress(Exception):
            runtime.shutdown()


class _WithoutSecrets:
    """Takes passwords out of the errors in events before any drain sees them.

    The SDK blanks values by the name of their field. An error is a sentence, and
    the password in it (a connection string, say) has no field of its own.
    """

    def enrich(self, builder: Any) -> None:
        """Clean the event's error and every attribute that holds one."""
        error = builder.error
        if hasattr(error, "model_copy"):
            # Its details hold the errors that caused it, with their own texts.
            builder.error = error.model_copy(
                update={name: _clean(value) for name, value in dict(error).items()}
            )
        for name, value in builder.attributes.items():
            if "error" in name:
                builder.attributes[name] = _clean(value)


def _clean(value: Any) -> Any:
    if isinstance(value, str):
        return redact_sensitive_text(value)
    if isinstance(value, dict):
        return {key: _clean(each) for key, each in value.items()}
    return [_clean(each) for each in value] if isinstance(value, list) else value


def _attach_pretty_drain(runtime: Any) -> None:
    """Register the phlo pretty drain on a configured observe runtime.

    The drain lives in ``phlo_observe_plugin.presentation`` — imported
    lazily like every SDK surface — and registers through observe-core's
    ``Runtime.add_drain``, which also wires it into the backend's drain
    list and the runtime's shutdown/flush lifecycle. A missing or
    too-old SDK logs a warning; emission to the other drains is
    unaffected.
    """
    global _pretty_drain_attached, _pretty_attach_attempted
    _pretty_attach_attempted = True
    presentation = _import_optional("phlo_observe_plugin.presentation")
    drain_cls = getattr(presentation, "PrettyDrain", None) if presentation else None
    add_drain = getattr(runtime, "add_drain", None)
    if drain_cls is None or add_drain is None:
        logger.warning(
            "phlo_observe_pretty_unavailable",
            hint="pretty output needs phlo-observe-plugin and a PrettyRenderer-capable observe-core",
        )
        return
    add_drain(drain_cls(mode="verbose" if _pretty_verbose() else "pretty"))
    _pretty_drain_attached = True


def _attach_work_drain(runtime: Any) -> None:
    """Tell the hook bus about ended runs, steps and stages."""
    add_drain = getattr(runtime, "add_drain", None)
    if add_drain is None or not getattr(getattr(runtime, "settings", None), "enabled", True):
        return
    from phlo.telemetry_work import WorkDrain

    add_drain(WorkDrain())


def _attach_journal_drain(runtime: Any, journal_dir: Any) -> None:
    """Register the run journal on a configured observe runtime."""
    global _journal_drain_attached
    add_drain = getattr(runtime, "add_drain", None)
    if add_drain is None or not getattr(getattr(runtime, "settings", None), "enabled", True):
        return
    from phlo.runs.journal import RunJournalDrain

    global _journal_drain
    settings = TelemetryProcessSettings()
    _journal_drain = RunJournalDrain(
        journal_dir, session=settings.run_session, keep_days=settings.run_journal_days
    )
    add_drain(_journal_drain)
    _journal_drain_attached = True


def reset_for_tests() -> None:
    """Reset cached SDK/config state and the process runtime. Intended for tests only."""
    global _configured, _configure_failed, _sdk_checked, _enabled_override
    global _pretty_drain_attached, _pretty_attach_attempted, _journal_drain_attached
    global _journal_drain
    close = getattr(_journal_drain, "close", None)
    if callable(close):
        close()
    _journal_drain_attached = False
    _journal_drain = None
    _configured = False
    _configure_failed = False
    _enabled_override = None
    _sdk_checked = False
    _pretty_drain_attached = False
    _pretty_attach_attempted = False
    _sdk = None
    _logging_context_tokens.set(())
    _unsupported_surface_warned.clear()
    runtime = _import_optional("observe_core.runtime")
    if runtime is not None and hasattr(runtime, "_runtime"):
        existing = getattr(runtime, "_runtime", None)
        if existing is not None:
            # Bound shutdown so a test pointing a drain at an unreachable
            # endpoint never blocks, while normal worker threads exit cleanly.
            with contextlib.suppress(Exception):
                existing.shutdown(timeout=0.05)
        runtime._runtime = None


class _NullEvent:
    """No-op stand-in for an observe-core event builder."""

    correlation: dict[str, Any]
    attributes: dict[str, Any]
    outcome: Any = None
    severity: Any = None
    error: Any = None
    duration_ms: float | None = None

    def __init__(self) -> None:
        self.correlation = {}
        self.attributes = {}

    def set(self, **attributes: Any) -> None:
        self.attributes.update(attributes)

    def set_correlation(self, **values: Any) -> None:
        self.correlation.update(values)

    def set_entity(self, role: str, identifier: Any) -> None:
        pass

    def set_tag(self, key: str, value: Any) -> None:
        pass


@contextmanager
def _null_scope() -> Generator[_NullEvent, None, None]:
    yield _NullEvent()


def observe(name: str, **kwargs: Any) -> Any:
    """Return an ``observe()`` operation scope, or a no-op scope when disabled."""
    core = _observe_core()
    if core is None or not _ensure_configured():
        return _null_scope()
    try:
        return core.observe(name, **kwargs)
    except Exception:  # noqa: BLE001 - degrade to no-op rather than break callers
        return _null_scope()


def stage(name: str, *, detail: str | None = None, **attributes: Any) -> Any:
    """Wrap one stage of a step (extract, validate, write, ...).

    Emits ``pipeline.stage`` when the block ends, nested under the step it
    ran in. Work done inside the block (queries, commits, log lines) is filed
    under the stage, so a run reads as stages rather than as a flat list.
    """
    attrs = {"stage": name, **{k: v for k, v in attributes.items() if v is not None}}
    if detail:
        attrs["detail"] = detail
    return _Announced(
        observe("pipeline.stage", category="pipeline", attributes=attrs), "stage", name
    )


class _Announced:
    """A scope that notes in the run journal that its work has begun.

    Events are written when work ends, so without this note nothing says what
    a run is doing right now. A class, not a generator: an exception passing
    through a generator context manager gets its traceback set, which frozen
    exception types refuse.
    """

    def __init__(self, scope: Any, kind: str, name: str | None = None) -> None:
        self._scope = scope
        self._kind = kind
        self._name = name
        self._entered: Any = None

    def __enter__(self) -> Any:
        self._entered = self._scope.__enter__()
        _note_started(self._kind, self._name)
        return self._entered

    def __exit__(self, *raised: Any) -> Any:
        kind = raised[0]
        if isinstance(kind, type) and not issubclass(kind, Exception):
            # An interrupt, not an error of the work: someone stopped it.
            with contextlib.suppress(Exception):
                self._entered.set(stopped=True)
        return self._scope.__exit__(*raised)


def current_correlation() -> dict[str, Any]:
    """The run, step and span the calling code is in; empty outside a run."""
    effective = _import_optional("observe_core.context", "effective_correlation")
    if effective is None or _journal() is None:
        return {}
    try:
        correlation = dict(effective())
    except Exception:  # noqa: BLE001  # reason: reading the context is best-effort
        return {}
    return correlation if correlation.get("run_id") else {}


def keeps_debug_on_failure() -> bool:
    """Whether a failed step's debug detail is written to the run journal."""
    return _journal() is not None and TelemetryProcessSettings().run_keep_debug


def _journal() -> Any | None:
    """This process's run journal drain, configuring telemetry first if need be.

    The journal is attached when telemetry is configured, which usually
    happens on the first logged event. A process that logged nothing yet
    configures it here, so journal-only records (a run's outcome) are never
    dropped for want of an earlier event.
    """
    if _journal_drain is None and not _configured:
        _ensure_configured()
    return _journal_drain


def write_to_journal(records: list[dict[str, Any]]) -> None:
    """Append ready-made events to the run journal only (never raises)."""
    drain = _journal()
    if drain is None or not records:
        return
    try:
        import json

        drain.emit_raw(
            [json.dumps(record, separators=(",", ":"), default=str).encode() for record in records]
        )
    except Exception:  # noqa: BLE001  # reason: the journal must never fail the work
        return


def _code_version() -> dict[str, Any]:
    """The version of the project's code this process runs, for the run it works on."""
    from phlo.runs.code_version import running_code_version

    version = running_code_version()
    return version.as_attributes() if version else {}


def _note_started(kind: str, name: str | None) -> None:
    """Append a ``work.started`` line to the run journal (never raises)."""
    drain = _journal()
    if drain is None:
        return
    effective = _import_optional("observe_core.context", "effective_correlation")
    if effective is None:
        return
    try:
        import json
        import uuid
        from datetime import UTC, datetime

        correlation = {
            key: value
            for key, value in dict(effective()).items()
            if isinstance(value, str | int | float | bool)
        }
        if not correlation.get("run_id"):
            return
        now = datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        label = name or correlation.get("asset_key") or correlation.get("step_key") or kind
        record = {
            "schema_version": "2.0",
            "event_id": uuid.uuid4().hex,
            "event": "work.started",
            "category": "pipeline",
            "outcome": "success",
            "severity": "info",
            "observed_at": now,
            "started_at": now,
            "correlation": correlation,
            "attributes": {"kind": kind, "name": str(label), **_code_version()},
        }
        drain.emit_raw([json.dumps(record, separators=(",", ":")).encode()])
    except Exception:  # noqa: BLE001  # reason: a progress note must never fail the work
        return


def flush(timeout: float = 2.0) -> None:
    """Hand buffered events to their drains now (bounded, never raises)."""
    if not _configured or _configure_failed:
        return
    runtime_mod = _import_optional("observe_core.runtime")
    if runtime_mod is None:
        return
    with contextlib.suppress(Exception):
        runtime_mod.flush(timeout)


def work_stamp() -> dict[str, str]:
    """Identify the run and step that the current work belongs to.

    Engines attach this to work they start elsewhere, in whatever form the
    engine has for it (query tags, commit properties, a connection name), so
    what a service did can be filed under the step that asked for it. Empty
    outside a run.
    """
    effective = _import_optional("observe_core.context", "effective_correlation")
    if effective is None or not _configured or _configure_failed:
        return {}
    try:
        correlation = dict(effective())
    except Exception:  # noqa: BLE001  # reason: stamping is best-effort
        return {}
    if not correlation.get("run_id"):
        return {}
    stamp = {
        "run_id": correlation.get("run_id"),
        "span_id": correlation.get("span_id"),
        "trace_id": correlation.get("trace_id"),
        "asset": correlation.get("asset_key"),
        "partition": correlation.get("partition_key"),
    }
    return {key: str(value) for key, value in stamp.items() if value}


def bind_context(**values: Any) -> Any:
    """Bind ambient correlation values, or a no-op context manager."""
    core = _observe_core()
    if core is None or not _ensure_configured():
        return contextlib.nullcontext()
    try:
        return core.bind_context(**values)
    except Exception:  # noqa: BLE001
        return contextlib.nullcontext()


def bind_logging_context(**values: Any) -> None:
    """Mirror phlo's imperative logging context into observe-core."""
    bind = _import_optional("observe_core.context", "bind_context_token")
    if bind is not None:
        try:
            token = bind(**values)
            _logging_context_tokens.set((*_logging_context_tokens.get(), token))
        except Exception:  # noqa: BLE001 - logging context must remain fail-open
            return


def clear_logging_context() -> None:
    """Reset only context previously mirrored from phlo logging."""
    tokens = _logging_context_tokens.get()
    _logging_context_tokens.set(())
    for token in reversed(tokens):
        try:
            token.reset()
        except Exception:  # noqa: BLE001 - logging cleanup must remain fail-open
            continue


def logging_correlation() -> dict[str, str]:
    """Return effective observe-core correlation for phlo hook events."""
    effective = _import_optional("observe_core.context", "effective_correlation")
    if effective is None:
        return {}
    try:
        return dict(effective())
    except Exception:  # noqa: BLE001 - correlation enrichment is best-effort
        return {}


def _ambient_value(key: str) -> str | None:
    """Read one ambient correlation value; None when absent or SDK missing."""
    if _observe_core() is None:
        return None
    ambient_correlation = _import_optional("observe_core.context", "ambient_correlation")
    if ambient_correlation is None:
        return None
    try:
        value = ambient_correlation().get(key)
        return str(value) if value else None
    except Exception:  # noqa: BLE001
        return None


def ambient_run_id() -> str | None:
    """Return the currently bound ambient ``run_id`` (physical execution id)."""
    return _ambient_value("run_id")


def ambient_producer() -> str | None:
    """Return the ambient source producer bound by ``bind_context``."""
    if _observe_core() is None:
        return None
    read = _import_optional("observe_core.context", "ambient_producer")
    if read is None:
        return None
    try:
        value = read()
        return str(value) if value else None
    except Exception:  # noqa: BLE001
        return None


def run_entity_id() -> str | None:
    """Return ``run://<ambient producer>/<ambient run_id>`` for the bound scope.

    The observer derives run entities as ``run://<producer>/<run_id>``. SDK
    helpers pin their own producer (``iceberg``, ``trino``), so an ambient
    Dagster ``run_id`` would otherwise derive a phantom ``run://iceberg/<id>``
    entity next to the real ``run://dagster/<id>``. Use this to set the
    ``run`` entity explicitly and keep the entity graph consistent.
    """
    run_id = _ambient_value("run_id")
    if not run_id:
        return None
    run_id_for = _import_optional("observe_core.identifiers", "run_id_for")
    if run_id_for is None:
        return None
    try:
        return str(run_id_for(ambient_producer() or "phlo", run_id))
    except Exception:  # noqa: BLE001
        return None


def bind_run_entity(scope: Any) -> None:
    """Set the ambient run entity on an observe scope's event builder.

    No-op when no run scope is bound or the scope is a null stand-in.
    """
    entity = run_entity_id()
    if entity is None:
        return
    with contextlib.suppress(Exception):
        scope.set_entity("run", entity)


def branch_entity_id(branch: str, *, system: str = "nessie") -> str | None:
    """Return the canonical ``branch://<system>/<branch>`` entity id.

    ``system`` identifies the catalogue that owns the staging ref: ``nessie``
    for branch-strategy WAP, the snapshot-promotion catalogue's provider name
    (e.g. ``polaris``) for snapshot-strategy candidate namespaces.
    """
    if not branch:
        return None
    branch_id = _import_optional("observe_core.identifiers", "branch_id")
    if branch_id is None:
        return None
    try:
        return str(branch_id(system, branch))
    except Exception:  # noqa: BLE001
        return None


def run_entity_for(producer: str, run_id: Any) -> str | None:
    """Return ``run://<producer>/<run_id>`` for an explicitly identified run.

    Used outside bound scopes (sensors, reconcilers) where the run producer is
    known but no ambient binding exists.
    """
    if not producer or not run_id:
        return None
    run_id_for = _import_optional("observe_core.identifiers", "run_id_for")
    if run_id_for is None:
        return None
    try:
        return str(run_id_for(producer, run_id))
    except Exception:  # noqa: BLE001
        return None


_unsupported_surface_warned: set[str] = set()


def _set_if_supported(
    builder: Any, method: str, items: dict[str, Any] | None, *, event_name: str
) -> None:
    """Call ``builder.<method>(key, value)`` for each non-None item.

    Pre-V2 observe-core builders lack ``set_entity``/``set_tag``; letting the
    AttributeError propagate to ``emit``'s handler would drop the whole event,
    so degrade to a once-per-process warning and skip the unsupported field.
    """
    if not items:
        return
    setter = getattr(builder, method, None)
    if setter is None:
        if method not in _unsupported_surface_warned:
            _unsupported_surface_warned.add(method)
            logger.warning(
                "phlo_observe_sdk_surface_unsupported",
                builder_method=method,
                event_name=event_name,
                hint="installed phlo-observe SDK predates the V2 entity/tag model; those fields are dropped. Upgrade phlo to restore them.",
            )
        return
    for key, value in items.items():
        if value is not None:
            setter(key, value)


def emit(
    name: str,
    *,
    category: Any = None,
    delivery: Any = None,
    severity: Any = None,
    outcome: Any = None,
    attributes: dict[str, Any] | None = None,
    correlation: dict[str, Any] | None = None,
    entities: dict[str, Any] | None = None,
    tags: dict[str, Any] | None = None,
    error: Any = None,
    producer: str | None = None,
    started_at: Any = None,
    ended_at: Any = None,
    duration_ms: float | None = None,
) -> None:
    """Emit one event with full field control, including explicit timestamps.

    Unlike :func:`event`, this path supports ``started_at``/``ended_at`` so
    observers emitting after the fact (sensors, reconcilers) can record the
    real execution window rather than the emission instant. Ambient and
    operation context still merge underneath explicit ``correlation`` values.
    """
    if not enabled():
        return
    try:
        builder_mod = _import_optional("observe_core.builder")
        models_mod = _import_optional("observe_core.models")
        runtime_mod = _import_optional("observe_core.runtime")
        if builder_mod is None or models_mod is None or runtime_mod is None:
            return
        builder = builder_mod.EventBuilder(
            name,
            **{"category": category} if category is not None else {},
            **{"delivery": delivery} if delivery is not None else {},
            **{"severity": severity} if severity is not None else {},
            attributes=attributes,
        )
        if correlation:
            builder.set_correlation(**correlation)
        if outcome is not None:
            builder.set_outcome(outcome)
        if severity is not None:
            builder.set_severity(severity)
        if delivery is not None:
            builder.set_delivery(delivery)
        _set_if_supported(builder, "set_entity", entities, event_name=name)
        _set_if_supported(builder, "set_tag", tags, event_name=name)
        if producer is not None:
            builder.set_source(models_mod.SourceInfo(producer=producer))
        if error is not None:
            builder.set_error(
                error
                if isinstance(error, models_mod.ErrorInfo)
                else models_mod.ErrorInfo(exception_type=type(error).__name__, message=str(error))
            )
        builder.started_at = started_at
        builder.ended_at = ended_at
        builder.duration_ms = duration_ms
        runtime_mod.get_runtime().emit(builder, None)
    except Exception as exc:  # noqa: BLE001 - emission must never break the caller
        logger.debug("phlo_observe_emit_failed", event_name=name, error=str(exc))


def metric(
    name: str,
    value: float,
    *,
    unit: str | None = None,
    correlation: dict[str, Any] | None = None,
    tags: dict[str, Any] | None = None,
) -> None:
    """Record an aggregated metric through observe-core when enabled."""
    core = _observe_core()
    if core is None or not enabled():
        return
    try:
        core.metric(
            name,
            float(value),
            dimensions={"unit": unit} if unit else None,
            correlation=correlation,
            tags=tags,
        )
    except Exception as exc:  # noqa: BLE001 - metrics must never break the caller
        logger.debug("phlo_observe_metric_failed", metric_name=name, error=str(exc))


class _GuardedContext:
    """Read-proxy that turns raising attributes into ``None``.

    The SDK's Dagster integration duck-types via plain ``getattr`` — Dagster's
    ``partition_key`` (and other run-scoped properties) raise
    ``DagsterInvariantViolationError`` when the run is unpartitioned. Without
    this guard a single guarded property aborts scope creation and silently
    drops ambient correlation for the whole step.
    """

    __slots__ = ("_inner",)

    # Deprecated direct accessors the SDK's duck-typed reads still request.
    # Resolve them through the modern attribute path so the read neither
    # warns nor reaches Dagster's deprecated shim; contexts lacking the path
    # fall back to plain getattr (OpExecutionContext.op, unbound runs).
    _ATTR_TRANSLATIONS: dict[str, tuple[str, ...]] = {
        "run_id": ("run", "run_id"),
        "run_tags": ("run", "tags"),
        "op": ("op_execution_context", "op"),
    }

    def __init__(self, inner: Any) -> None:
        object.__setattr__(self, "_inner", inner)

    def __getattribute__(self, name: str) -> Any:
        # ``__getattribute__`` (not ``__getattr__``): the failing attributes
        # exist — they raise inside their getters, so a missing-attribute
        # fallback would never fire.
        if name == "_inner" or name.startswith("__"):
            return object.__getattribute__(self, name)
        inner = object.__getattribute__(self, "_inner")
        try:
            path = _GuardedContext._ATTR_TRANSLATIONS.get(name)
            if path is not None:
                try:
                    value = inner
                    for part in path:
                        value = getattr(value, part)
                except Exception:
                    value = getattr(inner, name)
                return value
            if name == "partition_key" and _is_unpartitioned_asset(inner):
                # The run's partition is not this asset's: it has none.
                return None
            return getattr(inner, name)
        except Exception:  # noqa: BLE001 - guarded attributes read as missing
            return None


def _is_unpartitioned_asset(context: Any) -> bool:
    try:
        return context.assets_def.partitions_def is None
    except Exception:  # noqa: BLE001  # reason: Dagster raises its own types when an op or a sensor has no asset
        return False


def _guarded(context: Any) -> Any:
    """Wrap a Dagster context in the exception-swallowing read proxy."""
    if context is None or isinstance(context, _GuardedContext):
        return context
    return _GuardedContext(context)


# -- Dagster integration ------------------------------------------------------


def dagster_console_log_level(
    default: str = "DEBUG",
    env: Mapping[str, str] | None = None,
) -> str:
    """Console log level for Dagster's per-run framework logger.

    With pretty observability on, the pretty drain is the primary terminal
    surface and Dagster's lifecycle chatter (RUN_START, STEP_OUTPUT, …) is
    redundant — the level drops to ``WARNING`` so the pretty stream leads.
    Verbose/debug configuration preserves the full stream.

    A render-level decision only: the Dagster event log and captured
    ``context.log`` records keep every event — nothing is dropped from the
    canonical stores.

    ``env`` defaults to ``os.environ``; pass a mapping describing the run's
    environment. The level is a *request*: ``dagster_run_scope`` re-verifies
    inside the worker that the pretty drain actually attached and restores
    the default when it cannot run, so an injected ``WARNING`` can never
    strand a run without its narrative. This process's SDK is probed only
    as a cheap pre-filter for in-process launches — do not use it to predict
    a remote worker's capability.
    """
    if TelemetryProcessSettings.from_environment(env).enabled is False:
        # Pretty is configured out — quieting the framework console would
        # leave the terminal with no run narrative at all.
        return default
    if not _pretty_drain_available():
        return default
    if _want_pretty(env=env) and not _framework_debug_requested(env):
        return "WARNING"
    return default


def dagster_loggers_config(
    env: Mapping[str, str] | None = None,
) -> dict[str, Any] | None:
    """The ``loggers`` section for a Dagster run config, or ``None``.

    ``None`` means Dagster's own defaults apply — either pretty output is not
    the primary surface or verbose/debug configuration asked for the full
    framework stream.
    """
    level = dagster_console_log_level(env=env)
    if level == "DEBUG":
        return None
    return {"console": {"config": {"log_level": level}}}


def dagster_run_config(
    run_config: dict[str, Any] | None = None,
    env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Merge phlo's Dagster console-log level into a run config.

    In-process launch sites (``dagster.materialize``) pass their run config
    through here so the console level applies from run start. A no-op when
    framework logging stays at default; an explicitly configured ``console``
    ``log_level`` always wins. Remote launches do not need this — the worker
    aligns its console at scope entry once the drain's attach state is
    known.
    """
    merged: dict[str, Any] = dict(run_config or {})
    loggers_config = dagster_loggers_config(env)
    if loggers_config is None:
        return merged
    loggers = dict(merged.get("loggers") or {})
    console = dict(loggers.get("console") or {})
    config = dict(console.get("config") or {})
    config.setdefault("log_level", loggers_config["console"]["config"]["log_level"])
    console["config"] = config
    loggers["console"] = console
    merged["loggers"] = loggers
    return merged


def _ensure_pretty_drain() -> bool:
    """Whether a pretty drain is live on the configured runtime.

    Scope entry may be the first moment this worker knows the opt-in — a
    runtime configured before ``PHLO_OBSERVE_PRETTY`` was set, or launched
    without it, gets the drain attached here. ``False`` when the runtime
    cannot carry it (no ``add_drain``, no plugin ``PrettyDrain``, runtime
    disabled): exactly the case where the framework console must stay loud.
    """
    global _pretty_drain_attached
    if _pretty_drain_attached:
        return True
    runtime_mod = _import_optional("observe_core.runtime")
    if runtime_mod is None:
        return False
    try:
        runtime = runtime_mod.get_runtime()
        if not getattr(getattr(runtime, "settings", None), "enabled", True):
            return False
        if any(getattr(d, "name", None) == "pretty" for d in getattr(runtime, "drains", ())):
            _pretty_drain_attached = True
            return True
        if _pretty_attach_attempted:
            # Attach already failed once — do not warn again on every step scope.
            return False
        _attach_pretty_drain(runtime)
    except Exception:  # noqa: BLE001 - attach failure reads as unavailable
        return False
    return _pretty_drain_attached


def _dagster_console_loggers(context: Any) -> list[logging.Logger]:
    """The run's console-render loggers — per-run ``dagster`` loggers that
    write to stdout/stderr.

    Dagster constructs the console logger per context phase (run, plan,
    step) as an unregistered instance, so there is no registry to reach them
    through: collect whatever the context's log handler references and sweep
    live objects for the rest. Only stream-backed ``dagster`` loggers
    qualify — the log manager (also named ``dagster``), user file loggers,
    and the drain itself (which writes to ``sys.stderr`` directly, not via
    logging) are left alone.
    """
    found: list[logging.Logger] = []
    seen: set[int] = set()
    streams = {sys.stderr, sys.stdout, sys.__stderr__, sys.__stdout__}

    def _collect(candidate: Any) -> None:
        if candidate.name != "dagster":
            return
        if id(candidate) in seen:
            return
        if any(getattr(h, "stream", None) in streams for h in candidate.handlers):
            seen.add(id(candidate))
            found.append(candidate)

    dagster_handler = getattr(getattr(context, "log", None), "_dagster_handler", None)
    # type(), not isinstance(): isinstance reads ``__class__``, which lazy proxies
    # (Airflow's operators) resolve by importing.
    for run_logger in getattr(dagster_handler, "_loggers", ()) or ():
        if issubclass(type(run_logger), logging.Logger):
            _collect(run_logger)
    # This runs for every step over every live object, so it compares exact types.
    logger_types = _with_subclasses(logging.Logger)
    for logger in [obj for obj in gc.get_objects() if type(obj) in logger_types]:
        _collect(logger)
    return found


def _with_subclasses(cls: type) -> set[type]:
    """Return a class and every class derived from it."""
    return {cls}.union(*(_with_subclasses(sub) for sub in cls.__subclasses__()))


def _caller_console_level(context: Any) -> int | None:
    """The console ``log_level`` the caller put in the run config, if any.

    ``context.run.run_config`` is the resolved run config — Dagster adds no
    ``loggers`` section of its own, so a level there is the caller's
    explicit choice and always wins over phlo's alignment. Older contexts
    without ``.run`` fall back to the deprecated ``context.run_config``.
    """
    run = getattr(context, "run", None)
    run_config = getattr(run, "run_config", None)
    if run_config is None:
        run_config = getattr(context, "run_config", None)
    if not isinstance(run_config, Mapping):
        return None
    loggers = run_config.get("loggers")
    console = loggers.get("console") if isinstance(loggers, Mapping) else None
    config = console.get("config") if isinstance(console, Mapping) else None
    level = config.get("log_level") if isinstance(config, Mapping) else None
    if level is None:
        return None
    resolved = logging.getLevelNamesMapping().get(str(level).upper())
    return resolved if resolved is not None else logging.DEBUG


def _apply_dagster_console_level(context: Any) -> None:
    """Align the run's framework-console level inside the run worker.

    Launch-time decisions cannot know whether the worker's SDK can attach
    the pretty drain — the image may carry an SDK too old for
    ``Runtime.add_drain``/``PrettyRenderer`` — so the decision is finalized
    here at the first scope the adapter opens:

    - the caller's explicit ``loggers.console.config.log_level`` always
      wins (and repairs any level we previously set);
    - drain attached → ``WARNING`` (the pretty stream leads the terminal);
    - pretty requested but the drain cannot attach → ``DEBUG`` (undo any
      injected quieting so the run narrative is never lost);
    - ``PHLO_OBSERVE_PRETTY_VERBOSE`` / ``PHLO_LOG_LEVEL=DEBUG`` → ``DEBUG``
      (debug configuration keeps the full stream);
    - otherwise the console is left exactly as configured.

    ``setLevel`` alone is not enough: these loggers are unregistered, so
    ``logging``'s cache invalidation never reaches them — each logger's
    ``isEnabledFor`` cache must be cleared or the first-seen level keeps
    passing.
    """
    want_pretty = _want_pretty() and TelemetryProcessSettings().enabled is not False
    attached = want_pretty and _configured and not _configure_failed and _ensure_pretty_drain()
    explicit = _caller_console_level(context)
    if explicit is not None:
        target = explicit
    elif _framework_debug_requested():
        target = logging.DEBUG
    elif attached:
        target = logging.WARNING
    elif want_pretty:
        target = logging.DEBUG
    else:
        return
    for console_logger in _dagster_console_loggers(context):
        with contextlib.suppress(Exception):
            console_logger.setLevel(target)
            cache = getattr(console_logger, "_cache", None)
            if cache is not None:
                cache.clear()


def dagster_run_scope(context: Any, *, asset_key: str | None = None) -> Any:
    """Bind Dagster run/job/partition correlation for the enclosed block."""
    sdk_ready = _sdk_module() is not None and _ensure_configured()
    _apply_dagster_console_level(context)
    if not sdk_ready:
        return contextlib.nullcontext()
    scope = _import_optional("phlo_observe.integrations.dagster", "dagster_run_scope")
    if scope is None:
        return contextlib.nullcontext()
    try:
        return scope(_guarded(context), asset_key=asset_key)
    except Exception:  # noqa: BLE001
        return contextlib.nullcontext()


def dagster_step(context: Any, **kwargs: Any) -> Any:
    """Wrap a Dagster step; emits ``pipeline.step`` on exit."""
    sdk_ready = _sdk_module() is not None and _ensure_configured()
    _apply_dagster_console_level(context)
    if not sdk_ready:
        return _null_scope()
    step = _import_optional("phlo_observe.integrations.dagster", "dagster_step")
    if step is None:
        return _null_scope()
    try:
        return _Announced(step(_guarded(context), **kwargs), "step")
    except Exception:  # noqa: BLE001
        return _null_scope()


def emit_materialization(context: Any, **kwargs: Any) -> Any:
    """Wrap an asset materialization; emits ``asset.materialize`` on exit."""
    if _sdk_module() is None or not _ensure_configured():
        return _null_scope()
    materialize = _import_optional("phlo_observe.integrations.dagster", "emit_materialization")
    if materialize is None:
        return _null_scope()
    try:
        return materialize(_guarded(context), **kwargs)
    except Exception:  # noqa: BLE001
        return _null_scope()


def emit_asset_check(context: Any, *, check_name: str, passed: bool, **kwargs: Any) -> None:
    """Emit a ``quality.check`` event for a Dagster asset check result."""
    if not enabled():
        return
    emit_check = _import_optional("phlo_observe.integrations.dagster", "emit_asset_check")
    if emit_check is None:
        return
    try:
        emit_check(_guarded(context), check_name=check_name, passed=passed, **kwargs)
    except Exception:  # noqa: BLE001
        return


# -- Orchestrators other than Dagster -----------------------------------------
#
# The Dagster helpers above read a Dagster context. These take the identifiers
# directly, so any orchestrator adapter (Airflow, ...) records runs, steps,
# materializations and checks the same way, under its own producer name.


def orchestrator_run_scope(
    producer: str,
    *,
    run_id: str | None,
    job_name: str | None = None,
    asset_key: str | None = None,
    partition_key: str | None = None,
    retry_number: int | None = None,
) -> Any:
    """Bind one orchestrator run's correlation for the enclosed block."""
    values = {
        "run_id": run_id,
        "job_id": job_name,
        "job_name": job_name,
        "asset_key": asset_key,
        "partition_key": partition_key,
        "retry_number": retry_number,
        "producer": producer,
    }
    return bind_context(**{key: value for key, value in values.items() if value is not None})


def orchestrator_step(producer: str, *, name: str | None = None, **attributes: Any) -> Any:
    """Wrap one orchestrator task; emits ``pipeline.step`` when it ends."""
    attrs = {key: value for key, value in attributes.items() if value is not None}
    if name is not None:
        attrs.setdefault("step", name)
    return _Announced(
        observe("pipeline.step", category="pipeline", attributes=attrs, producer=producer),
        "step",
        name,
    )


def _orchestrator_entities(producer: str, run_id: str | None, asset_key: str | None) -> dict:
    identifiers = _import_optional("observe_core.identifiers")
    if identifiers is None:
        return {}
    entities: dict[str, Any] = {}
    if run_id:
        entities["run"] = identifiers.run_id_for(producer, run_id)
    if asset_key:
        entities["asset"] = identifiers.asset_id(asset_key)
    return entities


def rows_written(metadata: Mapping[str, Any]) -> int | None:
    """How many rows an asset wrote, from its result's metadata; None when it does not say.

    ``rows_inserted`` is what table stores return from a write. A merge that
    tells new keys from changed ones also returns ``rows_updated``. A
    ``row_count`` is the table's total, not what the run wrote, so it is not read.
    """

    def count(name: str) -> int | None:
        value = metadata.get(name)
        if isinstance(value, bool) or not isinstance(value, int | float):
            return None
        return int(value)

    inserted = count("rows_inserted")
    if inserted is not None:
        return inserted + (count("rows_updated") or 0)
    for name in ("rows_out", "rows_loaded", "rows_merged", "rows"):
        value = count(name)
        if value is not None:
            return value
    return None


def orchestrator_materialization(
    producer: str,
    *,
    run_id: str | None,
    asset_key: str,
    partition_key: str | None = None,
    rows: int | None = None,
) -> Any:
    """Wrap one asset materialization; emits ``asset.materialize`` when it ends."""
    attributes = {"rows_out": rows} if rows is not None else {}
    return observe(
        "asset.materialize",
        category="data",
        attributes=attributes,
        correlation={"run_id": run_id, "asset_key": asset_key, "partition_key": partition_key},
        entities=_orchestrator_entities(producer, run_id, asset_key),
        producer=producer,
    )


def orchestrator_asset_check(
    producer: str,
    *,
    run_id: str | None,
    asset_key: str,
    check_name: str,
    passed: bool,
    severity: str | None = None,
) -> None:
    """Emit ``quality.check`` for one asset check an orchestrator ran."""
    emit(
        "quality.check",
        category="quality",
        outcome="success" if passed else "failure",
        severity=severity or ("info" if passed else "error"),
        attributes={"check_name": check_name, "passed": passed},
        correlation={"run_id": run_id, "asset_key": asset_key},
        entities=_orchestrator_entities(producer, run_id, asset_key),
        producer=producer,
    )


# -- Plugin integrations -------------------------------------------------------


def null_scope() -> Any:
    """Return the no-op operation scope used when telemetry is not live."""
    return _null_scope()


def integration_helper(module_name: str, attr: str) -> Any | None:
    """Return a ``phlo_observe`` integration helper, or None when telemetry is not live.

    Engine and tool plugins (dlt, dbt, Trino, ...) own their telemetry helpers;
    core only offers the fail-open lookup so no plugin is named here.
    """
    if _sdk_module() is None or not _ensure_configured():
        return None
    return _import_optional(module_name, attr)


def wap_branch_create(*, branch: str, base_branch: str | None = None, **kwargs: Any) -> Any:
    """Emit ``wap.branch.create`` around WAP branch creation; a no-op scope without telemetry."""
    helper = integration_helper("phlo_observe.integrations.wap", "wap_branch_create")
    if helper is None:
        return null_scope()
    try:
        return helper(branch=branch, base_branch=base_branch, **kwargs)
    except Exception:  # noqa: BLE001  # reason: telemetry must never break callers
        return null_scope()
