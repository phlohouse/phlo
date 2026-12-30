"""Deliver published export sets to the destinations named in ``phlo.yaml``.

``exports.destinations`` names each place an export can go (a client's
bucket, SFTP server or warehouse) with its URL and settings; credentials are
``${NAME}`` references to project secrets. ``@phlo.export(deliver_to=[...])``
names the destinations a set goes to. Each URL is delivered by the installed
``export_destination`` capability that recognises it most specifically, so
core names no destination.

A publish target that takes exports (``ServingTarget``) is a destination too,
under its own name and without an entry: the project already knows its address.
An entry of the same name wins.

Delivery fails closed: an unknown name, a missing secret or an unrecognised
URL fails before the export's writer runs. Every destination is tried; if any
fails the run fails after the others are done, and a retry delivers the same
set again (destinations make that safe).
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from phlo.capabilities.export_destinations import (
    DeliveryFile,
    DeliveryReceipt,
    ExportDelivery,
    ExportDeliveryError,
    ExportDestination,
    ExportTarget,
    ServingTarget,
)
from phlo.config.secret_references import (
    SecretReferenceError,
    expand_references,
    project_secret_lookup,
    redact,
)
from phlo.config.secrets import MissingSecretError
from phlo.logging_context import get_logger

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from phlo.helpers.artifacts import ArtifactManifest

logger = get_logger(__name__)

__all__ = [
    "ExportDeliveryFailed",
    "ExportsConfigError",
    "ResolvedTarget",
    "build_delivery",
    "configured_destinations",
    "deliver",
    "resolve_targets",
    "serving_targets",
]


class ExportsConfigError(ValueError):
    """``exports.destinations`` or a ``deliver_to`` name cannot be used as written."""


class ExportDeliveryFailed(RuntimeError):
    """At least one destination did not accept the set; the others were still tried."""

    def __init__(self, message: str, results: list[dict[str, Any]]) -> None:
        super().__init__(message)
        self.results = results


@dataclass(frozen=True)
class ResolvedTarget:
    """One configured destination and the installed destination that delivers to it."""

    target: ExportTarget
    destination_name: str
    destination: ExportDestination

    @property
    def label(self) -> str:
        """The URL with credentials and path removed, safe to print."""
        return redact(self.target.url)


def _project_root(project_root: Path | None) -> Path:
    from phlo.config.project import _default_project_root

    return project_root or _default_project_root()


def configured_destinations(project_root: Path | None = None) -> dict[str, Any]:
    """The ``exports.destinations`` entries of ``phlo.yaml``, unexpanded (no secrets read)."""
    from phlo.config.project import load_project_model

    config = load_project_model(_project_root(project_root)).exports
    return dict(config.destinations) if config else {}


def serving_targets() -> dict[str, ServingTarget]:
    """The project's own databases that exports can name without configuring them."""
    from phlo.capabilities.registry import get_capability_registry

    return {
        spec.name: spec.provider
        for spec in get_capability_registry().list("publish_target")
        if isinstance(spec.provider, ServingTarget)
    }


def _installed() -> list[tuple[str, ExportDestination]]:
    from phlo.capabilities.registry import get_capability_registry

    return [
        (spec.name, spec.provider) for spec in get_capability_registry().list("export_destination")
    ]


def resolve_targets(names: Iterable[str], project_root: Path | None = None) -> list[ResolvedTarget]:
    """Resolve destination names to targets, with secrets expanded and settings checked.

    Raises ExportsConfigError for an unknown name, a missing secret, a URL no
    installed destination recognises (or two claim equally), or settings the
    destination rejects. Messages show a URL's scheme and host only. The installed
    destinations must have been discovered, as they are wherever an export runs.
    """
    names = list(names)
    if not names:
        return []
    root = _project_root(project_root)
    configured = configured_destinations(root)
    serving = serving_targets()
    unknown = [name for name in names if name not in configured and name not in serving]
    if unknown:
        known = ", ".join(sorted({*configured, *serving})) or "none configured"
        raise ExportsConfigError(
            f"exports.destinations has no {', '.join(repr(n) for n in unknown)} "
            f"(configured: {known}). Add it to phlo.yaml."
        )
    installed = _installed()
    lookup = project_secret_lookup(root)
    resolved: list[ResolvedTarget] = []
    for name in names:
        if name not in configured:
            resolved.append(_choose(_serving_target(name, serving[name]), installed))
            continue
        entry = configured[name]
        try:
            url = expand_references(entry.to, lookup)
            options = expand_references(entry.options(), lookup)
        except SecretReferenceError as exc:
            hint = f" Set it with `phlo secrets set {exc.missing[0]}`." if exc.missing else ""
            raise ExportsConfigError(f"exports.destinations.{name}: {exc}.{hint}") from exc
        target = ExportTarget(name=name, url=url, layout=entry.layout, options=options)
        resolved.append(_choose(target, installed))
    return resolved


def _serving_target(name: str, provider: ServingTarget) -> ExportTarget:
    try:
        return provider.export_target(name)
    except MissingSecretError as exc:
        raise ExportsConfigError(
            f"The project's own {name} cannot take an export: {exc} If the project does not "
            f"run {name} yet, add a tool that reads it: `phlo services tools` lists them."
        ) from exc


def _choose(target: ExportTarget, installed: list[tuple[str, ExportDestination]]) -> ResolvedTarget:
    where = f"exports.destinations.{target.name} ({redact(target.url)})"
    scores = [(provider.match(target.url), name, provider) for name, provider in installed]
    scores = sorted((item for item in scores if item[0] > 0), key=lambda item: (-item[0], item[1]))
    if not scores:
        available = ", ".join(sorted(name for name, _ in installed)) or "none installed"
        raise ExportsConfigError(
            f"{where}: no installed export destination recognises this URL "
            f"(installed: {available})."
        )
    if len(scores) > 1 and scores[0][0] == scores[1][0]:
        raise ExportsConfigError(
            f"{where}: destinations {scores[0][1]} and {scores[1][1]} both claim this URL equally."
        )
    _, name, provider = scores[0]
    try:
        provider.check(target)
    except ValueError as exc:
        raise ExportsConfigError(f"{where}: {exc}") from exc
    return ResolvedTarget(target=target, destination_name=name, destination=provider)


def build_delivery(manifest: ArtifactManifest, manifest_path: Path) -> ExportDelivery:
    """Describe a published local set (its manifest and run folder) for delivery."""
    run_dir = manifest_path.parent
    files: list[DeliveryFile] = []
    artifacts = []
    for entry in manifest.artifacts:
        source = Path(entry.uri)
        relative = source.relative_to(run_dir).as_posix()
        files.append(
            DeliveryFile(
                name=str(entry.metadata["name"]),
                path=relative,
                source=source,
                size_bytes=entry.size_bytes or 0,
                checksum=entry.checksum or "",
            )
        )
        artifacts.append({**asdict(entry), "uri": relative})
    portable = {**asdict(manifest), "artifacts": artifacts}
    return ExportDelivery(
        export=manifest.name,
        run_id=str(manifest.metadata["run_id"]),
        run_key=run_dir.name,
        files=tuple(files),
        manifest=json.loads(json.dumps(portable, sort_keys=True)),
    )


def deliver(delivery: ExportDelivery, targets: Sequence[ResolvedTarget]) -> list[dict[str, Any]]:
    """Deliver one set to every target; raise ExportDeliveryFailed if any failed.

    Returns one JSON-safe result per target, in order.
    """
    results: list[dict[str, Any]] = []
    failed: list[str] = []
    for resolved in targets:
        result: dict[str, Any] = {
            "destination": resolved.target.name,
            "kind": resolved.destination_name,
            "url": resolved.label,
            "layout": resolved.target.layout,
        }
        try:
            receipt: DeliveryReceipt = resolved.destination.deliver(resolved.target, delivery)
        except ExportDeliveryError as exc:
            result.update(status="failed", error=str(exc))
            failed.append(f"{resolved.target.name}: {exc}")
        except Exception as exc:  # noqa: BLE001  # reason: a plugin bug must not stop the other deliveries
            result.update(status="failed", error=type(exc).__name__)
            failed.append(f"{resolved.target.name}: {type(exc).__name__}")
            logger.warning(
                "export_delivery_crashed",
                export=delivery.export,
                destination=resolved.target.name,
                error_type=type(exc).__name__,
            )
        else:
            result.update(status="delivered", **receipt.as_metadata())
        logger.info(
            "export_delivery_finished",
            export=delivery.export,
            run_id=delivery.run_id,
            destination=resolved.target.name,
            status=result["status"],
        )
        results.append(result)
    if failed:
        raise ExportDeliveryFailed(
            f"Export {delivery.export!r} was not delivered to: {'; '.join(failed)}", results
        )
    return results
