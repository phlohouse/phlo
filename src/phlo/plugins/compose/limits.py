"""Log rotation and memory limits for every generated Compose service.

Docker keeps container logs forever and lets a container use all of the host's
memory unless told otherwise, so one noisy or leaking service can fill the disk
or starve the rest of a single-host stack. The generator applies the same two
rules to every service, whatever package it comes from:

- Log rotation from ``infrastructure.logging`` in phlo.yaml (on by default),
  rendered by the selected container backend.
- The memory limit the service's package declares as ``compose.mem_limit``.

Both can be changed per service (``services.<name>.memory`` and
``services.<name>.logging``) or switched off for the whole stack.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

# A rendered Compose ``logging:`` block for one rotation policy.
LoggingRenderer = Callable[[str, int], dict[str, Any]]

DEFAULT_LOG_MAX_SIZE = "10m"
DEFAULT_LOG_MAX_FILES = 3
UNLIMITED_MEMORY = "unlimited"


def docker_logging(max_size: str, max_files: int) -> dict[str, Any]:
    """Rotate Docker's json-file logs, which ``docker logs`` and log shippers read."""
    return {
        "driver": "json-file",
        "options": {"max-size": max_size, "max-file": str(max_files)},
    }


@dataclass(frozen=True)
class ContainerLimits:
    """Stack-wide log and memory settings from phlo.yaml ``infrastructure:``."""

    log_rotation: bool = True
    log_max_size: str = DEFAULT_LOG_MAX_SIZE
    log_max_files: int = DEFAULT_LOG_MAX_FILES
    memory_limits: bool = True
    # The selected container backend's Compose logging block for a policy.
    render_logging: LoggingRenderer = field(default=docker_logging, compare=False)

    @classmethod
    def from_project_config(
        cls,
        project_config: Mapping[str, Any] | None,
        render_logging: LoggingRenderer = docker_logging,
    ) -> ContainerLimits:
        """Read the settings from a raw phlo.yaml mapping, validating them."""
        from phlo.config_schema import InfrastructureConfig

        infrastructure = (project_config or {}).get("infrastructure") or {}
        if not isinstance(infrastructure, Mapping):
            raise ValueError("infrastructure must be a mapping")
        parsed = InfrastructureConfig.model_validate(
            {
                key: infrastructure[key]
                for key in ("logging", "memory_limits")
                if key in infrastructure
            }
        )
        if parsed.logging is False:
            return cls(
                log_rotation=False,
                memory_limits=parsed.memory_limits,
                render_logging=render_logging,
            )
        rotation = parsed.logging if parsed.logging is not True else None
        return cls(
            log_max_size=rotation.max_size if rotation else DEFAULT_LOG_MAX_SIZE,
            log_max_files=rotation.max_files if rotation else DEFAULT_LOG_MAX_FILES,
            memory_limits=parsed.memory_limits,
            render_logging=render_logging,
        )


def apply_container_limits(
    config: dict[str, Any],
    override: Mapping[str, Any],
    limits: ContainerLimits,
) -> None:
    """Apply log rotation and the memory limit to one service's Compose config.

    ``override`` is the service's validated phlo.yaml override. A per-service
    ``memory`` or ``logging`` wins over the stack-wide switches, so one service
    can keep a limit while the rest of the stack runs without.
    """
    memory = override.get("memory")
    if memory is not None:
        if str(memory).lower() == UNLIMITED_MEMORY:
            config.pop("mem_limit", None)
        else:
            config["mem_limit"] = str(memory)
    elif not limits.memory_limits:
        config.pop("mem_limit", None)

    logging = override.get("logging")
    if logging:
        config["logging"] = limits.render_logging(
            logging.get("max_size", limits.log_max_size),
            int(logging.get("max_files", limits.log_max_files)),
        )
    elif limits.log_rotation and "logging" not in config:
        config["logging"] = limits.render_logging(limits.log_max_size, limits.log_max_files)
