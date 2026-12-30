"""phlo Kafka ingestion package.

Provides the KRaft-mode Kafka broker service, the checkpoint-driven consumer
asset lifecycle (claim offset range → staged candidate → audit → promote →
commit), schema policy enforcement with dead-letter routing, and topic
administration.
"""

from __future__ import annotations

from importlib import import_module
from importlib.metadata import version
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from phlo_kafka.plugin import KafkaServicePlugin

_EXPORTS: dict[str, tuple[str, str]] = {
    "KafkaServicePlugin": ("phlo_kafka.plugin", "KafkaServicePlugin"),
}

__version__ = version("phlo-kafka")

__all__ = [
    "KafkaServicePlugin",
]


def __getattr__(name: str) -> Any:
    target = _EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr_name = target
    value = getattr(import_module(module_name), attr_name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted([*globals(), *_EXPORTS])
