"""Execute file export assets, publish complete sets locally, and deliver them.

Each attempt stages independently. Complete run directories are committed
before atomic current-pointer replacement, and published runs are never
overwritten by phlo. Consumers resolve one manifest for the whole set.
``deliver_to`` then sends the published set to named destinations from
``phlo.yaml`` (see :mod:`phlo.export_delivery`).

Inside a write-audit-publish run an export reads the run's audit branch, so
its set is only as good as that run's audits. It commits its run directory
but does not become current or leave the stack until the run is published:
the set waits under ``.phlo/wap-exports/<logical run>/`` and promotion
releases it (``release_wap_exports``). A run that fails its checks, is
rejected or never publishes leaves the previous set current and delivers
nothing.
"""

from __future__ import annotations

import errno
import hashlib
import json
import re
import shutil
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from phlo.capabilities.registry import register_capability
from phlo.capabilities.runtime import RuntimeContext, routing_from_context
from phlo.capabilities.specs import AssetSpec, MaterializeResult, RunSpec, WatchSpec
from phlo.helpers.artifacts import (
    ArtifactEntry,
    ArtifactManifest,
    manifest_from_paths,
    verify_manifest_checksums,
)
from phlo.logging import get_logger
from phlo.pipeline_validation import cron_problems
from phlo.security.copies import Copied, note_copy

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class ExportContext:
    """One writer invocation and its selected upstream versions.

    Write every declared output beneath ``staging_dir`` and close files before
    returning. Record available version/snapshot references in
    ``upstream_versions`` when selecting the data, not by looking up a later
    latest version. ``runtime`` exposes resources, routing, and logging.
    ``details`` is kept in the set's manifest: plain data about what was written.
    """

    staging_dir: Path
    run_id: str
    runtime: RuntimeContext
    upstream_versions: dict[str, str] = field(default_factory=dict)
    details: dict[str, Any] = field(default_factory=dict)
    # What ``select`` was asked for, and what it left out.
    _copied: list[Copied] = field(default_factory=list, init=False, repr=False)

    def select(self, table: str, columns: Sequence[str]) -> str:
        """SQL that reads ``columns`` of ``table`` with the project's access policies applied.

        An export leaves the stack, so its readers are nobody phlo knows: every
        column mask and the row filter of the table's ``access_policies`` entry
        apply, whichever users the entry names. Run the statement on the
        project's selected query engine, whose SQL the masks are written in.
        Reading a table with your own query instead skips the policies.
        """
        from phlo.config.project import load_project_config
        from phlo.security.access_policy import AccessPolicies
        from phlo.security.labelled import parse_access_policies

        policies = parse_access_policies(load_project_config()) or AccessPolicies()
        sql = policies.select_for_everyone(table, columns)
        self._copied.append(Copied.under(policies.about(table), table, columns))
        return sql


def _export_root(destination: str | Path, name: str) -> Path:
    if not name or name in {".", ".."} or "/" in name or "\\" in name:
        raise ValueError("Export name must be a non-empty single path component")
    if "://" in str(destination):
        raise ValueError(
            "Exports publish to a local folder; deliver elsewhere with deliver_to "
            "(exports.destinations in phlo.yaml)"
        )
    path = Path(destination).expanduser()
    if not path.is_absolute():
        # Relative to the project, not to whichever folder a process started
        # in: the orchestrator's code server and `phlo exports deliver` run in
        # different working directories but share the project root.
        from phlo.config.project import _default_project_root

        path = _default_project_root() / path
    return path.resolve() / name


def _read_manifest(path: Path) -> ArtifactManifest:
    data = json.loads(path.read_text(encoding="utf-8"))
    return ArtifactManifest(
        name=data["name"],
        artifacts=[ArtifactEntry(**entry) for entry in data["artifacts"]],
        metadata=data["metadata"],
    )


def resolve_export_manifest(destination: str | Path, name: str) -> ArtifactManifest:
    """Resolve the current pointer once and read its immutable manifest.

    Reuse the returned manifest for every artifact read. Resolving separately
    per artifact could mix runs if a concurrent publication changes current.
    Raises FileNotFoundError when no complete set has been published.
    """
    return resolve_current_export(_export_root(destination, name))[0]


def resolve_current_export(root: Path) -> tuple[ArtifactManifest, Path]:
    """Resolve one export folder's current set: its manifest and the manifest's path.

    Raises FileNotFoundError when no complete set has been published.
    """
    pointer = json.loads((root / "current.json").read_text(encoding="utf-8"))
    manifest_path = root / pointer["manifest"]
    return _read_manifest(manifest_path), manifest_path


def _publish(
    root: Path,
    context: ExportContext,
    outputs: Mapping[str, Path],
    candidate: Path,
    *,
    make_current: bool = True,
) -> tuple[ArtifactManifest, Path]:
    """Copy declared files, commit an immutable run, then replace current."""
    candidate.mkdir()
    for relative_path in outputs.values():
        source = context.staging_dir / relative_path
        if not source.is_file():
            raise FileNotFoundError(f"Missing export output: {relative_path}")
        if any(part.is_symlink() for part in (source, *source.parents)):
            raise ValueError(f"Export output must not use symlinks: {relative_path}")
        target = candidate / relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)

    # Hash the opaque identity rather than interpreting it as a filesystem path.
    run_dir = root / "runs" / hashlib.sha256(context.run_id.encode()).hexdigest()
    manifest_path = run_dir / "manifest.json"
    staging_manifest = manifest_from_paths(
        root.name, [candidate / path for path in outputs.values()]
    )
    routing = routing_from_context(context.runtime)
    manifest = ArtifactManifest(
        name=root.name,
        artifacts=[
            replace(entry, uri=str(run_dir / path), metadata={"name": name})
            for (name, path), entry in zip(outputs.items(), staging_manifest.artifacts, strict=True)
        ],
        metadata={
            "run_id": context.run_id,
            "partition_key": routing.partition_key,
            "ref": routing.ref,
            "upstream_versions": dict(context.upstream_versions),
            **({"details": dict(context.details)} if context.details else {}),
        },
    )
    (candidate / "manifest.json").write_text(
        json.dumps(asdict(manifest), sort_keys=True), encoding="utf-8"
    )
    run_dir.parent.mkdir(parents=True, exist_ok=True)
    try:
        candidate.rename(run_dir)
    except OSError as exc:
        # Another attempt may have committed this identity concurrently. A
        # complete run directory is non-empty, so rename cannot replace it.
        if exc.errno not in {errno.EEXIST, errno.ENOTEMPTY}:
            raise
        existing = _read_manifest(manifest_path)
        if existing != manifest or not all(verify_manifest_checksums(existing).values()):
            raise ValueError(
                f"Export run {context.run_id!r} already has different content"
            ) from exc

    if make_current:
        _make_current(root, manifest_path)
    return manifest, manifest_path


def _make_current(root: Path, manifest_path: Path) -> None:
    """Point ``current.json`` at a committed run's manifest, atomically."""
    pointer = root / f".current-{hashlib.sha256(str(manifest_path).encode()).hexdigest()[:16]}"
    pointer.write_text(
        json.dumps({"manifest": str(manifest_path.relative_to(root))}), encoding="utf-8"
    )
    pointer.replace(root / "current.json")


_WAP_EXPORTS = Path(".phlo") / "wap-exports"
_WAP_BINDING_TAG = "phlo/wap_binding"


def waits_for_run(runtime: RuntimeContext) -> str | None:
    """The logical WAP run this export runs in, or None outside write-audit-publish."""
    tags = getattr(runtime, "tags", None) or {}
    if not tags.get(_WAP_BINDING_TAG):
        return None
    return routing_from_context(runtime).run_id


def _project_root() -> Path:
    from phlo.config.process import get_process_settings

    return Path(get_process_settings().get("PHLO_PROJECT_PATH", "."))


def _hold_for_publication(
    logical_run_id: str,
    name: str,
    root: Path,
    manifest_path: Path,
    deliver_to: tuple[str, ...],
    copied: Iterable[Copied] = (),
) -> Path:
    """Record a committed set that becomes current once its WAP run is published."""
    directory = _project_root() / _WAP_EXPORTS / hashlib.sha256(logical_run_id.encode()).hexdigest()
    directory.mkdir(parents=True, exist_ok=True)
    record = directory / f"{name}.json"
    temporary = directory / f".{name}.json.tmp"
    temporary.write_text(
        json.dumps(
            {
                "logical_run_id": logical_run_id,
                "name": name,
                "root": str(root.resolve()),
                "manifest": str(manifest_path.resolve()),
                "deliver_to": list(deliver_to),
                "copied": [asdict(one) for one in copied],
            },
            sort_keys=True,
        ),
        encoding="utf-8",
    )
    temporary.replace(record)
    return record


def held_export(record: str, project_root: Path) -> dict[str, Any] | None:
    """Read what happened to a set that waited for its write-audit-publish run.

    ``record`` is the ``phlo/export_held_until_published`` value. The run may have
    written it where the project has another path, so the file is looked up in
    ``project_root``. None when there is no readable record.
    """
    path = Path(record)
    if not re.fullmatch(r"[0-9a-f]{64}", path.parent.name):
        return None
    try:
        found = json.loads(
            (project_root / _WAP_EXPORTS / path.parent.name / path.name).read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        return None
    return found if isinstance(found, dict) else None


def was_released(logical_run_id: str, name: str, project_root: Path) -> bool:
    """Whether the write-audit-publish run that wrote a set was published."""
    folder = hashlib.sha256(logical_run_id.encode()).hexdigest()
    record = held_export(f"{_WAP_EXPORTS}/{folder}/{name}.json", project_root)
    return bool(record and record.get("released"))


def release_wap_exports(logical_run_id: str, project_root: Path | None = None) -> dict[str, Any]:
    """Make a published WAP run's export sets current and deliver them.

    Called by promotion once the run's data is on the target. Idempotent: a
    released set is not released again. Returns, per export, ``released`` or
    the delivery failure; a set whose delivery failed is still current (its
    data was published) and is retried on the next call.
    """
    directory = (
        (project_root or _project_root())
        / _WAP_EXPORTS
        / hashlib.sha256(logical_run_id.encode()).hexdigest()
    )
    outcome: dict[str, Any] = {}
    if not directory.is_dir():
        return outcome
    for record_path in sorted(directory.glob("*.json")):
        try:
            record = json.loads(record_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            outcome[record_path.stem] = "unreadable"
            continue
        if record.get("logical_run_id") != logical_run_id:
            continue
        name = str(record["name"])
        if record.get("released"):
            outcome[name] = "released"
            continue
        root = Path(record["root"])
        manifest_path = Path(record["manifest"])
        _make_current(root, manifest_path)
        manifest = _read_manifest(manifest_path)
        copied = [Copied(**one) for one in record.get("copied") or ()]
        _note(name, copied, manifest.metadata.get("partition_key"), project_root)
        names = tuple(record.get("deliver_to") or ())
        if names:
            from phlo.export_delivery import (
                ExportDeliveryFailed,
                ExportsConfigError,
                build_delivery,
                deliver,
            )

            try:
                record["deliveries"] = deliver(
                    build_delivery(manifest, manifest_path),
                    _resolve_delivery_targets(names),
                )
            except (ExportDeliveryFailed, ExportsConfigError) as exc:
                # A destination that phlo.yaml no longer describes fails before anything is
                # sent. It must not stop the other sets of the run.
                record["deliveries"] = (
                    exc.results
                    if isinstance(exc, ExportDeliveryFailed)
                    else [
                        {"destination": target, "status": "failed", "error": str(exc)}
                        for target in names
                    ]
                )
                outcome[name] = f"delivery failed: {exc}"
                logger.warning("wap_export_delivery_failed", export=name, error=str(exc))
                record_path.write_text(json.dumps(record, sort_keys=True), encoding="utf-8")
                continue
        record["released"] = True
        record_path.write_text(json.dumps(record, sort_keys=True), encoding="utf-8")
        outcome[name] = "released"
    return outcome


def _note(
    name: str, copied: list[Copied], partition: str | None, project_root: Path | None = None
) -> None:
    """Record which tables the set holds, before anything of it is sent."""
    if copied:
        note_copy(
            project_root or _project_root(),
            f"The export {name}",
            copied,
            asset=name,
            partition=partition,
            keeps_earlier=True,
        )


def _resolve_delivery_targets(names: tuple[str, ...]) -> list[Any]:
    """Resolve ``deliver_to`` names before any work; empty when there are none."""
    if not names:
        return []
    from phlo.export_delivery import resolve_targets

    return resolve_targets(names)


def _output_paths(outputs: Mapping[str, str]) -> dict[str, Path]:
    """Return each promised file as a path inside the set, or say what is wrong with it."""
    paths = {key: Path(value) for key, value in outputs.items()}
    if not paths or any(not key for key in paths):
        raise ValueError("Exports require at least one named output")
    for path in paths.values():
        if path.is_absolute() or ".." in path.parts or path == Path():
            raise ValueError(f"Export output must be a relative file path: {path}")
        if path.parts[0] == "manifest.json":
            raise ValueError("manifest.json is reserved for the export manifest")
    if len(set(paths.values())) != len(paths):
        raise ValueError("Export outputs must have distinct paths")
    return paths


def export(
    *,
    name: str,
    destination: str | Path,
    outputs: Mapping[str, str],
    depends_on: Sequence[str] = (),
    reads: Sequence[str] = (),
    group: str = "exports",
    resources: Iterable[str] = (),
    max_retries: int = 0,
    retry_delay_seconds: int = 30,
    deliver_to: Sequence[str] = (),
    cron: str | None = None,
    watch: WatchSpec | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> Callable[[Callable[[ExportContext], None]], Callable[[ExportContext], None]]:
    """Register one executable asset for a complete named file export set.

    ``destination/name`` owns immutable run directories and ``current.json``.
    Retries use canonical runtime run identity, fresh staging, and reject
    changes to an already published run. Concurrent publications of distinct
    runs are last-publication-wins. Old runs are never automatically deleted.

    ``deliver_to`` names destinations under ``exports.destinations`` in
    ``phlo.yaml`` (a client's bucket, SFTP server or warehouse). They are
    resolved before the writer runs, so a missing destination or secret fails
    without doing work; once the set is published locally it is delivered to
    each one, and the run fails if any destination did not accept it.

    ``reads`` names the ``schema.table``s the writer reads. The export then runs
    after every asset that writes them, so ``depends_on`` is only for an asset
    whose table phlo cannot tell.

    ``cron`` writes the set on a schedule, as five fields (``"0 7 * * *"``).
    ``watch`` writes it whenever its ``fn`` names something new, instead.
    ``metadata`` is kept with the asset, for tools that read it.
    """
    if cron is not None and watch is not None:
        raise ValueError(f"Export {name!r}: give it a cron or a watch, not both")
    if cron is not None and (problems := cron_problems(cron)):
        raise ValueError(f"Export {name!r}: {' '.join(problems)}")
    root = _export_root(destination, name)
    dependencies = tuple(depends_on)
    paths = _output_paths(outputs)
    if isinstance(deliver_to, str):
        raise ValueError("deliver_to takes a list of destination names, not one string")
    destinations = tuple(deliver_to)
    if isinstance(reads, str):
        raise ValueError("reads takes a list of tables, not one string")
    if any(not isinstance(item, str) or not item for item in destinations):
        raise ValueError("deliver_to names must be non-empty strings")
    if len(set(destinations)) != len(destinations):
        raise ValueError("deliver_to names must be distinct")

    def decorate(writer: Callable[[ExportContext], None]) -> Callable[[ExportContext], None]:
        def run(runtime: RuntimeContext) -> Iterable[MaterializeResult]:
            routing = routing_from_context(runtime)
            if not routing.run_id:
                raise ValueError("Exports require a stable runtime run_id")
            targets = _resolve_delivery_targets(destinations)
            root.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(prefix=".attempt-", dir=root) as attempt:
                staging = Path(attempt) / "staging"
                staging.mkdir()
                context = ExportContext(staging, routing.run_id, runtime)
                writer(context)
                unknown = context.upstream_versions.keys() - set(dependencies)
                if unknown:
                    raise ValueError(f"Undeclared export upstream versions: {sorted(unknown)}")
                wap_run_id = waits_for_run(runtime)
                manifest, manifest_path = _publish(
                    root, context, paths, Path(attempt) / "set", make_current=wap_run_id is None
                )
            result: dict[str, object] = {
                "phlo/export_manifest": asdict(manifest),
                "phlo/export_manifest_path": str(manifest_path),
                "phlo/export_current_path": str(root / "current.json"),
                "phlo/export_run_id": routing.run_id,
            }
            if wap_run_id is not None:
                # Audited data only leaves the stack once the run is published.
                held = _hold_for_publication(
                    wap_run_id, name, root, manifest_path, destinations, context._copied
                )
                result["phlo/export_held_until_published"] = str(held)
            else:
                _note(name, context._copied, routing.partition_key)
                if targets:
                    from phlo.export_delivery import build_delivery, deliver

                    result["phlo/export_deliveries"] = deliver(
                        build_delivery(manifest, manifest_path), targets
                    )
            yield MaterializeResult(metadata=result)

        register_capability(
            "asset",
            AssetSpec(
                key=name,
                group=group,
                description=writer.__doc__,
                kinds={"file"},
                deps=list(dependencies),
                reads=dict.fromkeys(reads),
                resources=set(resources),
                metadata={
                    **(metadata or {}),
                    "phlo/export_outputs": {key: str(path) for key, path in paths.items()},
                    "phlo/export_destination": str(root),
                    "phlo/export_deliver_to": list(destinations),
                },
                run=RunSpec(
                    fn=run,
                    max_retries=max_retries,
                    retry_delay_seconds=retry_delay_seconds,
                    cron=cron,
                    watch=watch,
                ),
            ),
        )
        return writer

    return decorate
