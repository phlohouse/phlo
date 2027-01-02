"""Prepare provider files and project overrides before writing generated outputs.

Only declared files, including bundled leaves of declared directories, are targets.
Validation never expands environment references. Writes replace individual files atomically.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile
from typing import Any

import yaml
from pydantic import TypeAdapter, ValidationError

from phlo.config.project_file import settings_or_empty
from phlo.config_schema import ServiceFileOverride
from phlo.logging import get_logger
from phlo.plugins.base.image_build import ImageBuildContribution
from phlo.plugins.compose.artifacts import files_in
from phlo.plugins.compose.image_build import (
    contributions_for,
    extension_point,
    image_build_contributions,
    render_dockerfile,
)
from phlo.plugins.discovery._service_definition import ServiceDefinition
from phlo.write_at_once import write_at_once
from phlo.yaml_reader import load_yaml
from phlo.yaml_writer import dump_yaml

logger = get_logger(__name__)
_OVERRIDES = TypeAdapter(dict[str, ServiceFileOverride])


def _relative_path(value: str) -> Path:
    path = PurePosixPath(value)
    if not value or path.is_absolute() or ".." in path.parts or "\\" in value or ":" in value:
        raise ValueError(f"Invalid generated file destination: {value!r}")
    if path.as_posix() != value or value == ".":
        raise ValueError(f"Use a normalized relative file destination: {value!r}")
    return Path(value)


def _check_output_path(output_dir: Path, relative: Path) -> None:
    destination = output_dir / relative
    if not destination.resolve().is_relative_to(output_dir.resolve()):
        raise ValueError(f"Generated destination escapes output directory: {relative}")
    paths = (destination, *(output_dir / parent for parent in relative.parents))
    if any(path.is_symlink() for path in paths):
        raise ValueError(f"Generated destination cannot use symlinks: {relative}")


def _merge(default: Any, overlay: Any, path: str = "root") -> Any:
    if isinstance(overlay, dict) and "$replace" in overlay:
        if len(overlay) != 1:
            raise ValueError(f"{path}: $replace must be the only key in its mapping")
        return overlay["$replace"]
    if (
        isinstance(default, dict)
        and "module" in default
        and "class" in default
        and (
            not isinstance(overlay, dict)
            or any(key in overlay and overlay[key] != default[key] for key in ("module", "class"))
        )
    ):
        raise ValueError(f"{path}: changing a provider class requires $replace or mode: replace")
    if isinstance(overlay, dict):
        result = dict(default) if isinstance(default, dict) else {}
        for key, value in overlay.items():
            result[key] = _merge(result.get(key), value, f"{path}.{key}")
        return result
    return overlay


def _parse(content: str, destination: str) -> Any:
    try:
        return json.loads(content) if destination.endswith(".json") else load_yaml(content)
    except (ValueError, yaml.YAMLError) as exc:
        # Parser exceptions can include entire lines containing credentials.
        raise ValueError(f"{destination}: invalid YAML/JSON syntax") from exc


def _render_override(
    source: Path, destination: str, override: ServiceFileOverride, root: Path
) -> bytes:
    project_source = root / _relative_path(override.source)
    if not project_source.resolve().is_relative_to(root.resolve()) or not project_source.is_file():
        raise ValueError(f"{destination}: source must be an existing file within the project root")
    try:
        content = project_source.read_bytes().decode("utf-8")
    except UnicodeError as exc:
        raise ValueError(f"{destination}: source must be UTF-8 text") from exc
    structured = destination.endswith((".yaml", ".yml", ".json"))
    if override.mode == "merge":
        if not structured:
            raise ValueError(f"{destination}: native text files require mode: replace")
        overlay = _parse(content, destination)
        if not isinstance(overlay, dict):
            raise ValueError(f"{destination}: merge overlay must be a mapping")
        effective = _merge(_parse(source.read_text(encoding="utf-8"), destination), overlay)
        content = (
            json.dumps(effective, indent=2) + "\n"
            if destination.endswith(".json")
            else dump_yaml(effective)
        )
    elif structured:
        _parse(content, destination)
    if not content.strip() or "\x00" in content:
        raise ValueError(f"{destination}: replacement must be nonempty text without NUL bytes")
    return content.encode("utf-8")


@dataclass
class ServiceFilePlan:
    """Write a prevalidated snapshot of service files into the generated directory."""

    output_dir: Path
    files: dict[str, tuple[Path, bytes | None]] = field(default_factory=dict)
    directories: list[str] = field(default_factory=list)
    overridden: set[str] = field(default_factory=set)
    # Generated files whose project configuration no longer asks for them.
    removed: list[str] = field(default_factory=list)

    def write(self, *, overwrite: bool = True) -> list[str]:
        """Replace generated files after all overrides have passed validation.

        Preserve existing defaults when overwrite is false; explicit project overrides
        still regenerate. Validation failure writes nothing; I/O failure is not a
        multi-file transaction.
        """
        for relative in [*self.directories, *self.files, *self.removed]:
            _check_output_path(self.output_dir, Path(relative))
        preserved_directories = [
            Path(relative)
            for relative in self.directories
            if not overwrite and (self.output_dir / relative).exists()
        ]
        kept = {self.output_dir / relative for relative in self.files}
        for relative in self.directories:
            dest = self.output_dir / relative
            if overwrite and dest.is_dir() and not dest.is_symlink():
                # Keep the directory itself: a running container bind-mounts
                # it, and replacing it would leave the container an empty one.
                _prune(dest, kept)
            elif overwrite and dest.exists():
                dest.unlink()
            dest.mkdir(parents=True, exist_ok=True)
        copied = []
        for relative, (source, content) in self.files.items():
            dest = self.output_dir / relative
            preserved = dest.exists() or any(
                Path(relative).is_relative_to(directory) for directory in preserved_directories
            )
            if preserved and not overwrite and relative not in self.overridden:
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=dest.parent, delete=False) as handle:
                temporary = Path(handle.name)
            try:
                if content is None:
                    shutil.copy2(source, temporary)
                else:
                    temporary.write_bytes(content)
                    temporary.chmod(source.stat().st_mode & 0o777)
                temporary.replace(dest)
            finally:
                temporary.unlink(missing_ok=True)
            copied.append(relative)
        for relative in self.removed:
            (self.output_dir / relative).unlink(missing_ok=True)
        return copied


def _prune(directory: Path, kept: set[Path]) -> None:
    """Remove entries under ``directory`` that the plan does not write."""
    needed = {parent for path in kept for parent in path.parents}
    for child in directory.iterdir():
        if child.is_dir() and not child.is_symlink() and child in needed:
            _prune(child, kept)
        elif child.is_dir() and not child.is_symlink():
            shutil.rmtree(child)
        elif child not in kept:
            child.unlink()


def _declared_files(service: ServiceDefinition, plan: ServiceFilePlan) -> dict[str, Path]:
    files: dict[str, Path] = {}
    if service.source_path is None:
        return files
    for spec in service.files or []:
        relative = _relative_path(spec["dest"])
        _check_output_path(plan.output_dir, relative)
        source = service.source_path / spec["source"]
        if not source.exists():
            # A provider file the installed package lacks is a packaging bug:
            # skipping it would leave the service with a stale or missing file.
            raise ValueError(
                f"{service.name}: the installed package is missing {spec['source']} "
                f"({source}), which {relative.as_posix()} is generated from. "
                "Reinstall the package; if it is still missing, the release left it out."
            )
        if source.is_dir():
            plan.directories.append(relative.as_posix())
            files.update(
                {
                    (relative / leaf.relative_to(source)).as_posix(): leaf
                    for leaf in files_in(source)
                }
            )
        else:
            files[relative.as_posix()] = source
    for relative, source in files.items():
        _check_output_path(plan.output_dir, Path(relative))
        if not source.resolve().is_relative_to(service.source_path.resolve()):
            raise ValueError(
                f"{service.name}/{relative}: provider source escapes package directory"
            )
    return files


def prepare_service_files(
    services: list[ServiceDefinition],
    output_dir: Path,
    *,
    user_overrides: dict[str, Any] | None = None,
    project_root: Path | None = None,
) -> ServiceFilePlan:
    """Validate every affected file before returning a write plan.

    Provider defaults precede project files. Providers optionally validate the
    resulting native config; core validates format and destination ownership.
    """
    plan = ServiceFilePlan(output_dir)
    root = project_root or output_dir.parent
    contributions = image_build_contributions(root)
    for service in services:
        files = _declared_files(service, plan)
        raw = (user_overrides or {}).get(service.name, {}).get("files", {})
        try:
            overrides = _OVERRIDES.validate_python(raw)
        except ValidationError as exc:
            locations = ", ".join(".".join(map(str, error["loc"])) for error in exc.errors())
            raise ValueError(f"{service.name}.files: invalid override at {locations}") from exc
        for destination, override in overrides.items():
            _relative_path(destination)
            if destination not in files:
                raise ValueError(f"{service.name}.files.{destination}: not a declared bundled file")
            content = _render_override(files[destination], destination, override, root)
            if service.file_validator is not None:
                service.file_validator(destination, content.decode("utf-8"))
            plan.files[destination] = (files[destination], content)
            plan.overridden.add(destination)
        for destination, source in files.items():
            if destination not in overrides:
                plan.files[destination] = (source, None)
        _apply_image_contributions(service, plan, files, overrides, contributions)
        _apply_generated(service, plan, files, overrides, root)
    return plan


def replaced_files(project_config: Mapping[str, Any]) -> frozenset[str]:
    """The generated files that the project's settings replace with its own."""
    infrastructure = project_config.get("infrastructure")
    blocks = [
        project_config.get("services"),
        infrastructure.get("services") if isinstance(infrastructure, Mapping) else None,
    ]
    return frozenset(
        str(name)
        for block in blocks
        if isinstance(block, Mapping)
        for service in block.values()
        if isinstance(service, Mapping) and isinstance(service.get("files"), Mapping)
        for name in service["files"]
    )


def write_live(
    output_dir: Path, files: Mapping[str, str | None], own: Collection[str]
) -> list[str]:
    """Write files that running services read again by themselves; ``None`` removes one.

    Only in folders that ``output_dir`` has, which are those of the services in use,
    and never over one of ``own``, which the project replaces. Returns the files that changed.
    """
    changed = []
    for name, content in files.items():
        _check_output_path(output_dir, _relative_path(name))
        path = output_dir / name
        now = path.read_text(encoding="utf-8") if path.is_file() else None
        if name in own or now == content or not path.parent.is_dir():
            continue
        if content is None:
            path.unlink()
        else:
            write_at_once(path, content)
        changed.append(name)
    return changed


def extensible_dockerfile(service: ServiceDefinition) -> str | None:
    """Return the generated Dockerfile a service's ``build.extension_point`` applies to."""
    if extension_point(service.build) is None:
        return None
    dockerfile = (service.build or {}).get("dockerfile")
    if not isinstance(dockerfile, str):
        return None
    declared = {spec["dest"] for spec in service.files or []}
    return dockerfile if dockerfile in declared else None


def render_service_dockerfile(
    service: ServiceDefinition,
    source: Path,
    contributions: Sequence[ImageBuildContribution],
) -> bytes:
    """Return a service's bundled Dockerfile with installed packages' contributions."""
    return render_dockerfile(
        source.read_text(encoding="utf-8"),
        contributions_for(extension_point(service.build), contributions),
        dockerfile=f"{service.name}/{source.name}",
    ).encode("utf-8")


def _apply_image_contributions(
    service: ServiceDefinition,
    plan: ServiceFilePlan,
    files: dict[str, Path],
    overrides: dict[str, ServiceFileOverride],
    contributions: Sequence[ImageBuildContribution],
) -> None:
    """Render the extension points of the Dockerfile the service builds from.

    A project's own replacement Dockerfile wins and is left as written.
    """
    destination = extensible_dockerfile(service)
    if destination is None or destination in overrides or destination not in files:
        return
    source = files[destination]
    plan.files[destination] = (source, render_service_dockerfile(service, source, contributions))


def _project_config(root: Path) -> dict[str, Any]:
    return settings_or_empty(root)


def _apply_generated(
    service: ServiceDefinition,
    plan: ServiceFilePlan,
    files: dict[str, Path],
    overrides: dict[str, ServiceFileOverride],
    root: Path,
) -> None:
    """Add what the provider renders from phlo.yaml; an explicit file override wins."""
    if service.file_generator is None or not files:
        return
    for destination, content in service.file_generator(_project_config(root)).items():
        relative = _relative_path(destination)
        _check_output_path(plan.output_dir, relative)
        if destination in overrides:
            if content is not None:
                logger.warning(
                    "compose_service_file_override_replaces_generated",
                    service_name=service.name,
                    destination=destination,
                )
            continue
        if content is None:
            if destination not in files:
                plan.removed.append(destination)
            continue
        # A new file takes its mode from the provider's first bundled file.
        source = files.get(destination) or next(iter(files.values()))
        plan.files[destination] = (source, content.encode("utf-8"))
        plan.overridden.add(destination)
