"""Optional query audit log, from the ``trino.audit_log`` block in ``phlo.yaml``.

Off unless the block is set. Without it nothing is rendered: the Trino and
preview configuration are the bundled files and no sink service joins the
stack. With it Trino and the read-only preview Trino report every completed
query through Trino's built-in HTTP event listener to the small ``trino-audit``
service, which keeps one JSON line per query under ``.phlo/audit/trino`` for
``phlo audit queries``.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from importlib.resources import files
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from phlo.logging import get_logger
from phlo_trino.guardrails import bundled_config_properties

logger = get_logger(__name__)

LISTENER_FILE = "audit-listener.properties"
MAIN_LISTENER = f"trino/{LISTENER_FILE}"
PREVIEW_LISTENER = f"trino-preview/{LISTENER_FILE}"
PREVIEW_ENTRYPOINT = "trino-preview/entrypoint.sh"
SINK_SETTINGS = "trino-audit/settings.json"
SINK_URL = "http://trino-audit:8080/events"

_PREVIEW_ANCHOR = '    "$templates/resource-groups.properties" "$config/"\n'


class AuditLog(BaseModel):
    """The validated ``trino.audit_log`` block."""

    model_config = ConfigDict(extra="forbid", strict=True)

    retention_days: int | None = Field(
        default=None,
        ge=1,
        description="Delete audit files older than this many days; unset keeps everything.",
    )


def parse_audit_log(project_config: Mapping[str, Any]) -> AuditLog | None:
    """Return the validated block, ``None`` when ``phlo.yaml`` does not enable it.

    ``audit_log: true`` and ``audit_log: {}`` turn it on with the defaults.
    Raises ``ValueError`` naming the offending ``trino.audit_log`` key.
    """
    trino = project_config.get("trino")
    if trino is None:
        return None
    if not isinstance(trino, Mapping):
        raise ValueError("trino: must be a mapping")
    raw = trino.get("audit_log")
    if raw is None or raw is False:
        return None
    if raw is True:
        return AuditLog()
    if not isinstance(raw, Mapping):
        raise ValueError(
            "trino.audit_log: must be true or a mapping, for example retention_days: 90"
        )
    try:
        return AuditLog.model_validate(dict(raw))
    except ValidationError as exc:
        details = "; ".join(
            f"trino.audit_log.{'.'.join(str(part) for part in error['loc'])}: "
            f"{error['msg'].removeprefix('Value error, ')}"
            for error in exc.errors()
        )
        raise ValueError(details) from None


def _bundled(name: str) -> str:
    return files("phlo_trino").joinpath(name).read_text(encoding="utf-8")


def listener_properties(engine: str) -> str:
    """Trino's HTTP event listener, pointed at the sink; completed queries only."""
    return (
        "# Generated from phlo.yaml trino.audit_log.\n"
        "event-listener.name=http\n"
        "http-event-listener.log-created=false\n"
        "http-event-listener.log-completed=true\n"
        f"http-event-listener.connect-ingest-uri={SINK_URL}?engine={engine}\n"
        "http-event-listener.connect-retry-count=3\n"
        "http-event-listener.connect-retry-delay=1s\n"
    )


def listener_registration() -> str:
    """The coordinator property that loads the listener file."""
    return f"event-listener.config-files=/etc/trino/{LISTENER_FILE}"


def _insert(script: str, anchor: str, addition: str) -> str:
    if script.count(anchor) != 1:
        raise ValueError("the bundled Trino bootstrap changed; update query_audit.py to match")
    return script.replace(anchor, addition)


def render_preview_entrypoint() -> str:
    """The bundled preview bootstrap, also copying the listener file into its tmpfs."""
    return _insert(
        _bundled("preview/entrypoint.sh"),
        _PREVIEW_ANCHOR,
        _PREVIEW_ANCHOR + f'cp "$templates/{LISTENER_FILE}" "$config/"\n',
    )


_NOTE = "# Query audit log from phlo.yaml trino.audit_log"
_PREVIEW_TEMPLATE = "trino-preview/config.properties.template"
_MAIN_CONFIG = "trino/config.properties"


def _register(config: str) -> str:
    return config.rstrip("\n") + f"\n\n{_NOTE}\n{listener_registration()}\n"


def with_audit_main(
    project_config: Mapping[str, Any], generated: Mapping[str, str | None]
) -> dict[str, str | None]:
    """Layer the audit listener over the files ``trino.guardrails`` already generated.

    Without ``trino.audit_log`` the files pass through untouched and only a stale
    listener file is marked for removal, so a plain project keeps the bundled files.
    """
    result = dict(generated)
    if parse_audit_log(project_config) is None:
        result[MAIN_LISTENER] = None
        return result
    config = result.get(_MAIN_CONFIG) or bundled_config_properties(project_config)
    result[_MAIN_CONFIG] = _register(config)
    result[MAIN_LISTENER] = listener_properties("trino")
    return result


def with_audit_preview(
    project_config: Mapping[str, Any], generated: Mapping[str, str | None]
) -> dict[str, str | None]:
    """Layer the audit listener over the preview files already generated, like the main one."""
    result = dict(generated)
    if parse_audit_log(project_config) is None:
        result[PREVIEW_LISTENER] = None
        return result
    template = result.get(_PREVIEW_TEMPLATE) or _bundled("preview/config.properties.template")
    result[_PREVIEW_TEMPLATE] = _register(template)
    result[PREVIEW_LISTENER] = listener_properties("trino-preview")
    result[PREVIEW_ENTRYPOINT] = render_preview_entrypoint()
    return result


def generate_sink_files(project_config: Mapping[str, Any]) -> dict[str, str | None]:
    """The sink's settings (retention); only rendered while the block is set."""
    audit_log = parse_audit_log(project_config)
    if audit_log is None:
        return {}
    settings: dict[str, Any] = {}
    if audit_log.retention_days is not None:
        settings["retention_days"] = audit_log.retention_days
    return {SINK_SETTINGS: json.dumps(settings, indent=2) + "\n"}
