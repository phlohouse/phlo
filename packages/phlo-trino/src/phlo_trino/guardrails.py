"""Optional query guardrails for the Trino coordinator, from the ``trino.guardrails`` block.

Off unless ``phlo.yaml`` has the block; without it nothing is rendered and the
generated Trino configuration is byte-for-byte the bundled one. With it, the
run-time and memory limits become coordinator properties and the optional
``resource_groups`` become Trino's file-based resource group manager
(``resource-groups.properties`` plus ``resource-groups.json``), routing
pipeline users and everyone else into separate groups.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from importlib.resources import files
from typing import Any

from phlo.config.tls import project_tls_enabled
from phlo.logging import get_logger
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

logger = get_logger(__name__)

CONFIG_PROPERTIES = "trino/config.properties"
RESOURCE_GROUPS_PROPERTIES = "trino/resource-groups.properties"
RESOURCE_GROUPS_JSON = "trino/resource-groups.json"

# Names the project actually used, so the matching Trino identities are explicit.
DEFAULT_PIPELINE_USERS = ("phlo-dagster", "dagster")

_DURATION = re.compile(r"(\d+(?:\.\d+)?)(ns|us|ms|s|m|h|d)")
_DATA_SIZE = re.compile(r"(\d+(?:\.\d+)?)(B|kB|MB|GB|TB|PB)")
_PERCENT = re.compile(r"(\d+(?:\.\d+)?)%")
_USER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._@-]*")
_BYTES = {"B": 1, "kB": 1024, "MB": 1024**2, "GB": 1024**3, "TB": 1024**4, "PB": 1024**5}
_HEAP_ENTRY = re.compile(r"^-Xmx(\d+)([kKmMgG])$", re.MULTILINE)
_HEADROOM = re.compile(
    r"^memory\.heap-headroom-per-node=(\d+(?:\.\d+)?)(B|kB|MB|GB|TB|PB)$", re.MULTILINE
)


def _duration(value: str) -> str:
    match = _DURATION.fullmatch(value)
    if not match or float(match.group(1)) <= 0:
        raise ValueError(
            f"{value!r} is not a Trino duration; use a positive number and a unit, such as 30m, "
            "90s or 2h (units: ns, us, ms, s, m, h, d)"
        )
    return value


def _size_bytes(value: str) -> float:
    match = _DATA_SIZE.fullmatch(value)
    if not match or float(match.group(1)) <= 0:
        raise ValueError(
            f"{value!r} is not a Trino data size; use a positive number and a unit, such as "
            "4GB or 512MB (units: B, kB, MB, GB, TB, PB; case matters)"
        )
    return float(match.group(1)) * _BYTES[match.group(2)]


def _data_size(value: str) -> str:
    _size_bytes(value)
    return value


def _memory_share(value: str) -> str:
    match = _PERCENT.fullmatch(value)
    if match:
        if not 0 < float(match.group(1)) <= 100:
            raise ValueError(f"{value!r} must be above 0% and at most 100%")
        return value
    try:
        return _data_size(value)
    except ValueError:
        raise ValueError(
            f"{value!r} is not a memory share; use a percentage such as 70% or a data size "
            "such as 2GB"
        ) from None


class ResourceGroup(BaseModel):
    """Limits for one resource group."""

    model_config = ConfigDict(extra="forbid", strict=True)

    soft_memory_limit: str = Field(
        default="100%",
        description="Share of cluster memory the group may use before new queries queue.",
    )
    hard_concurrency_limit: int = Field(
        ge=1, description="Most queries the group runs at the same time."
    )
    max_queued: int = Field(
        default=100, ge=0, description="Most queries waiting; more are rejected immediately."
    )

    @field_validator("soft_memory_limit")
    @classmethod
    def _share(cls, value: str) -> str:
        return _memory_share(value)


class PreviewLimits(BaseModel):
    """Overrides for the read-only preview Trino behind Observatory's Query page and notebooks."""

    model_config = ConfigDict(extra="forbid", strict=True)

    query_max_run_time: str | None = Field(
        default=None, description="Preview query.max-run-time (bundled default 20s)."
    )
    query_max_memory: str | None = Field(
        default=None, description="Preview query.max-memory (Trino's default when unset)."
    )

    @field_validator("query_max_run_time")
    @classmethod
    def _run_time(cls, value: str | None) -> str | None:
        return None if value is None else _duration(value)

    @field_validator("query_max_memory")
    @classmethod
    def _memory(cls, value: str | None) -> str | None:
        return None if value is None else _data_size(value)


class Guardrails(BaseModel):
    """The validated ``trino.guardrails`` block."""

    model_config = ConfigDict(extra="forbid", strict=True)

    query_max_run_time: str | None = Field(
        default=None, description="Trino query.max-run-time: queries running longer are killed."
    )
    query_max_memory: str | None = Field(
        default=None, description="Trino query.max-memory: most memory one query may use."
    )
    query_max_memory_per_node: str | None = Field(
        default=None, description="Trino query.max-memory-per-node (bundled default is 256MB)."
    )
    resource_groups: dict[str, ResourceGroup] | None = Field(
        default=None,
        description="Resource groups named 'pipelines' and 'interactive'.",
    )
    preview: PreviewLimits | None = Field(
        default=None,
        description="Limits for the preview Trino; unset keys keep its bundled 20s run time.",
    )
    pipeline_users: list[str] = Field(
        default_factory=lambda: list(DEFAULT_PIPELINE_USERS),
        min_length=1,
        description="Trino users routed to the 'pipelines' group; everyone else is interactive.",
    )

    @field_validator("query_max_run_time")
    @classmethod
    def _run_time(cls, value: str | None) -> str | None:
        return None if value is None else _duration(value)

    @field_validator("query_max_memory", "query_max_memory_per_node")
    @classmethod
    def _memory(cls, value: str | None) -> str | None:
        return None if value is None else _data_size(value)

    @field_validator("resource_groups")
    @classmethod
    def _known_groups(
        cls, value: dict[str, ResourceGroup] | None
    ) -> dict[str, ResourceGroup] | None:
        if value is None:
            return value
        unknown = sorted(set(value) - {"pipelines", "interactive"})
        if unknown:
            raise ValueError(
                f"unknown resource group {', '.join(map(repr, unknown))}; "
                "use 'pipelines' and 'interactive'"
            )
        if not value:
            raise ValueError("configure 'pipelines' and/or 'interactive', or remove the key")
        return value

    @field_validator("pipeline_users")
    @classmethod
    def _plain_users(cls, value: list[str]) -> list[str]:
        for user in value:
            if not isinstance(user, str) or not _USER.fullmatch(user):
                raise ValueError(f"{user!r} is not a plain Trino user name")
        return value

    def check_memory_order(self) -> None:
        """Reject a per-node limit above the cluster-wide one."""
        if (
            self.query_max_memory
            and self.query_max_memory_per_node
            and _size_bytes(self.query_max_memory_per_node) > _size_bytes(self.query_max_memory)
        ):
            raise ValueError(
                "query_max_memory_per_node cannot be larger than query_max_memory "
                f"({self.query_max_memory_per_node} > {self.query_max_memory})"
            )


def parse_guardrails(project_config: Mapping[str, Any]) -> Guardrails | None:
    """Return the validated block, ``None`` when ``phlo.yaml`` does not enable it.

    Raises ``ValueError`` naming the offending ``trino.guardrails`` key.
    """
    trino = project_config.get("trino")
    if trino is None:
        return None
    if not isinstance(trino, Mapping):
        raise ValueError("trino: must be a mapping")
    raw = trino.get("guardrails")
    if raw is None:
        return None
    if not isinstance(raw, Mapping) or not raw:
        raise ValueError(
            "trino.guardrails: must be a mapping with at least one limit, for example "
            "query_max_run_time: 30m"
        )
    try:
        guardrails = Guardrails.model_validate(dict(raw))
        guardrails.check_memory_order()
    except ValidationError as exc:
        details = "; ".join(
            f"trino.guardrails.{'.'.join(str(part) for part in error['loc'])}: "
            f"{error['msg'].removeprefix('Value error, ')}"
            for error in exc.errors()
        )
        raise ValueError(details) from None
    except ValueError as exc:
        raise ValueError(f"trino.guardrails: {exc}") from None
    return guardrails


def _bundled(name: str) -> str:
    return files("phlo_trino").joinpath(name).read_text(encoding="utf-8")


def _warn_heap(guardrails: Guardrails) -> None:
    """Warn when the per-node limit cannot fit the bundled JVM heap (Trino would not start)."""
    if not guardrails.query_max_memory_per_node:
        return
    heap = _HEAP_ENTRY.search(_bundled("jvm.config"))
    headroom = _HEADROOM.search(_bundled("config.properties"))
    if heap is None or headroom is None:
        return
    heap_bytes = int(heap.group(1)) * {"k": 1024, "m": 1024**2, "g": 1024**3}[heap.group(2).lower()]
    room = float(headroom.group(1)) * _BYTES[headroom.group(2)]
    if _size_bytes(guardrails.query_max_memory_per_node) + room > heap_bytes:
        logger.warning(
            "trino_guardrails_memory_exceeds_heap",
            query_max_memory_per_node=guardrails.query_max_memory_per_node,
            bundled_heap=f"{heap.group(1)}{heap.group(2)}",
            hint="Trino will not start unless jvm.config -Xmx covers per-node memory plus "
            "heap headroom; override trino/jvm.config under services.trino.files.",
        )


def bundled_config_properties(project_config: Mapping[str, Any]) -> str:
    """The bundled coordinator properties the project runs: the HTTPS ones with TLS on."""
    tls = project_tls_enabled(project_config)
    return _bundled("tls/config.properties" if tls else "config.properties")


def render_config_properties(guardrails: Guardrails, base: str | None = None) -> str:
    """Return the coordinator properties (bundled by default) with the guardrail limits applied."""
    lines = (base if base is not None else _bundled("config.properties")).splitlines()
    if guardrails.query_max_memory_per_node:
        lines = [
            f"query.max-memory-per-node={guardrails.query_max_memory_per_node}"
            if line.startswith("query.max-memory-per-node=")
            else line
            for line in lines
        ]
        _warn_heap(guardrails)
    extra = []
    if guardrails.query_max_run_time:
        extra.append(f"query.max-run-time={guardrails.query_max_run_time}")
    if guardrails.query_max_memory:
        extra.append(f"query.max-memory={guardrails.query_max_memory}")
    if extra:
        lines += ["", "# Query guardrails from phlo.yaml trino.guardrails", *extra]
    return "\n".join(lines) + "\n"


def render_resource_groups(guardrails: Guardrails) -> dict[str, str]:
    """Return the file-based resource group manager files for the configured groups."""
    groups = guardrails.resource_groups or {}

    def group(name: str, spec: ResourceGroup) -> dict[str, Any]:
        return {
            "name": name,
            "softMemoryLimit": spec.soft_memory_limit,
            "hardConcurrencyLimit": spec.hard_concurrency_limit,
            "maxQueued": spec.max_queued,
        }

    sub_groups = [
        group(name, groups[name]) for name in ("pipelines", "interactive") if name in groups
    ]
    # A selector for every query is mandatory: Trino rejects queries no rule matches.
    needs_default = len(groups) < 2
    if needs_default:
        sub_groups.append(
            group("default", ResourceGroup(hard_concurrency_limit=100, max_queued=1000))
        )
    pipelines = "global.pipelines" if "pipelines" in groups else "global.default"
    others = "global.interactive" if "interactive" in groups else "global.default"
    users = "|".join(re.escape(user) for user in guardrails.pipeline_users)
    document = {
        "rootGroups": [
            {
                "name": "global",
                "softMemoryLimit": "100%",
                "hardConcurrencyLimit": 1000,
                "maxQueued": 10000,
                "subGroups": sub_groups,
            }
        ],
        "selectors": [{"user": users, "group": pipelines}, {"group": others}],
    }
    properties = (
        "# Generated from phlo.yaml trino.guardrails.resource_groups.\n"
        "resource-groups.configuration-manager=file\n"
        "resource-groups.config-file=/etc/trino/resource-groups.json\n"
    )
    return {
        RESOURCE_GROUPS_PROPERTIES: properties,
        RESOURCE_GROUPS_JSON: json.dumps(document, indent=2) + "\n",
    }


PREVIEW_TEMPLATE = "trino-preview/config.properties.template"


def render_preview_template(project_config: Mapping[str, Any]) -> str | None:
    """Return the preview coordinator template with the ``preview`` overrides, else ``None``."""
    guardrails = parse_guardrails(project_config)
    if guardrails is None or guardrails.preview is None:
        return None
    limits = guardrails.preview
    template = _bundled("preview/config.properties.template")
    if limits.query_max_run_time:
        template = re.sub(
            r"^query\.max-run-time=.*$",
            f"query.max-run-time={limits.query_max_run_time}",
            template,
            flags=re.MULTILINE,
        )
    if limits.query_max_memory:
        template = template.rstrip("\n") + f"\nquery.max-memory={limits.query_max_memory}\n"
    return template


def generate_preview_files(project_config: Mapping[str, Any]) -> dict[str, str | None]:
    """Preview service files from ``trino.guardrails.preview``; nothing when it is unset."""
    template = render_preview_template(project_config)
    return {} if template is None else {PREVIEW_TEMPLATE: template}


def generate_service_files(project_config: Mapping[str, Any]) -> dict[str, str | None]:
    """Files the ``trino.guardrails`` block adds or changes; ``None`` removes a stale one.

    Without the block only stale guardrail files are removed, so a plain project keeps
    the bundled files exactly.
    """
    guardrails = parse_guardrails(project_config)
    if guardrails is None:
        return {RESOURCE_GROUPS_PROPERTIES: None, RESOURCE_GROUPS_JSON: None}
    generated: dict[str, str | None] = {
        CONFIG_PROPERTIES: render_config_properties(
            guardrails, bundled_config_properties(project_config)
        ),
        RESOURCE_GROUPS_PROPERTIES: None,
        RESOURCE_GROUPS_JSON: None,
    }
    if guardrails.resource_groups:
        generated.update(render_resource_groups(guardrails))
    return generated
