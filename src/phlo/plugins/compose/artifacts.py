"""Path policy shared by runtime artifact export and regeneration."""

from pathlib import Path, PureWindowsPath
from typing import Any, cast

_PRIVATE_NAMES = {
    "certs",
    "overrides",
    "secrets",
    "volumes",
    "logs",
    "audit",
    "contracts",
    "wheelhouse",
    "__pycache__",
    "docker-compose.yml",
    "compose.local.yaml",
    "pyproject.toml",
    "uv.lock",
}


def files_in(folder: Path) -> list[Path]:
    """Every file that a package has in a folder, without what Python compiled there."""
    return sorted(
        path for path in folder.rglob("*") if path.is_file() and "__pycache__" not in path.parts
    )


def shared_artifact_files(root: Path, relative: str) -> list[Path]:
    """Return explicit regular artifact files without following links or state paths."""
    path = Path(relative)
    windows_path = PureWindowsPath(relative)
    if path.is_absolute() or windows_path.drive or ".." in path.parts or ".." in windows_path.parts:
        raise ValueError(f"Artifact path must be relative: {relative}")
    source = root / path
    if not source.exists():
        raise ValueError(f"Missing artifact: {relative}")
    candidates = [source, *source.rglob("*")] if source.is_dir() else [source]
    files = []
    for candidate in candidates:
        parts = candidate.relative_to(root).parts
        if any(part.startswith(".") or part in _PRIVATE_NAMES for part in parts):
            raise ValueError(f"Private/runtime path cannot be shared: {relative}")
        if any((root / Path(*parts[:index])).is_symlink() for index in range(len(parts) + 1)):
            raise ValueError(f"Symlink cannot be shared: {relative}")
        if candidate.is_file():
            files.append(candidate)
    return files


def render_shared_gitignore(paths: list[str], existing: str = "") -> str:
    """Expose only declared shared files; keep all other runtime state ignored."""
    from phlo.config.layout import SHARED_LAYOUT_MARKER

    end_marker = "# End Phlo shared layout"
    import re

    block_pattern = re.escape(SHARED_LAYOUT_MARKER) + r".*?" + re.escape(end_marker)
    blocks = re.findall(block_pattern, existing, flags=re.DOTALL)
    previous_paths = [
        re.sub(r"\\(.)", r"\1", line[2:])
        for block in blocks
        for line in block.splitlines()
        if line.startswith("!/") and not line.endswith("/")
    ]
    existing = re.sub(block_pattern, "", existing, flags=re.DOTALL)
    lines = (
        [existing.rstrip(), SHARED_LAYOUT_MARKER, "*"]
        if existing.strip()
        else [SHARED_LAYOUT_MARKER, "*"]
    )
    shared = {
        ".gitignore",
        ".gitattributes",
        "docker-compose.yml",
        "compose.shared.yaml",
        "compose.windows.yaml",
        "compose.linux.yaml",
        "compose.macos.yaml",
        # Encrypted to the project's age recipients, so it is safe to commit.
        "secrets.sops.env",
        *paths,
        *previous_paths,
    }
    parents: set[str] = set()
    for name in sorted(shared):
        path = Path(name)
        if path.is_absolute() or ".." in path.parts or "\n" in name or "\r" in name:
            raise ValueError(f"Invalid shared artifact path: {name}")
        for parent in reversed(path.parents):
            if str(parent) != "." and parent.as_posix() not in parents:
                escaped = _ignore_literal(parent.as_posix())
                lines.append(f"!/{escaped}/")
                parents.add(parent.as_posix())
        lines.append(f"!/{_ignore_literal(path.as_posix())}")
    lines.extend(
        [
            "/overrides/",
            "/secrets/",
            "/volumes/",
            "/logs/",
            "/audit/",
            "/contracts/",
            "/wheelhouse/",
            "/pyproject.toml",
            "/uv.lock",
            ".env",
            ".env.*",
            end_marker,
            "",
        ]
    )
    return "\n".join(lines)


def _ignore_literal(path: str) -> str:
    """Quote Git glob metacharacters so the allowlist names literal files."""
    return "".join("\\" + char if char in "\\*?[] " else char for char in path)


# Services that start as root and drop to the host user, so the project files
# they read (such as the 0600 secrets file) must belong to the same identity.
# Label the generator puts on a service that declares ``host_identity`` in its
# service.yaml; its value is the HOME the service runs with as the host user.
HOST_IDENTITY_LABEL = "phlo.host-identity-home"


def host_identity_home(config: object) -> str | None:
    """The HOME of a rendered service that runs as the host user, or None for others."""
    if not isinstance(config, dict):
        return None
    labels: object = cast("dict[str, Any]", config).get("labels") or {}
    if isinstance(labels, list):
        labels = dict(str(item).partition("=")[::2] for item in labels)
    home = labels.get(HOST_IDENTITY_LABEL) if isinstance(labels, dict) else None
    return str(home) if home else None


HOST_OVERRIDES = "overrides/compose.host.yaml"
HOST_OVERRIDES_HEADER = "# Generated host overrides; put personal changes in compose.yaml.\n"


def merge_host_overrides(current: dict, generated: dict) -> dict:
    """Add generated host entries that ``current`` lacks; existing values win.

    Host overrides are generated host data, so a release that brings in a new
    service must reach a project whose file was written by an older release,
    without dropping anything the operator changed.
    """
    from copy import deepcopy

    merged = deepcopy(current) if isinstance(current, dict) else {}
    for key, value in (generated or {}).items():
        if key not in merged or merged[key] is None:
            merged[key] = deepcopy(value)
        elif isinstance(value, dict) and isinstance(merged[key], dict):
            merged[key] = merge_host_overrides(merged[key], value)
    return merged


def missing_host_identity(base: dict, host: dict, identity: tuple[int, int]) -> dict:
    """Host identity entries for base services the host overrides do not cover."""
    missing: dict = {}
    host_services = (host or {}).get("services") or {}
    for name, config in ((base or {}).get("services") or {}).items():
        home = host_identity_home(config)
        if home is None or not isinstance(config, dict):
            continue
        environment = config.get("environment") or {}
        if isinstance(environment, list):
            environment = dict(str(item).partition("=")[::2] for item in environment)
        override = (host_services.get(name) or {}).get("environment") or {}
        if isinstance(override, list):
            override = dict(str(item).partition("=")[::2] for item in override)
        wanted = {
            "HOME": home,
            "PHLO_RUNTIME_UID": str(identity[0]),
            "PHLO_RUNTIME_GID": str(identity[1]),
        }
        entry = {
            key: value
            for key, value in wanted.items()
            if key not in environment and key not in override
        }
        # HOME alone is not host identity; only add it with a missing UID or GID.
        if entry.keys() - {"HOME"}:
            missing[name] = {"environment": entry}
    return missing


def repair_host_overrides(phlo_dir: Path, identity: tuple[int, int] | None) -> list[str]:
    """Give services added since the host overrides were written the host identity.

    Returns the services it added. A project without generated host overrides
    (not the shared layout, or a production stack) is left alone.
    """

    from phlo.yaml_reader import load_yaml
    from phlo.yaml_writer import dump_yaml

    host_path = phlo_dir / HOST_OVERRIDES
    base_path = phlo_dir / "docker-compose.yml"
    if identity is None or not host_path.is_file() or not base_path.is_file():
        return []
    host = load_yaml(host_path.read_text(encoding="utf-8")) or {}
    base = load_yaml(base_path.read_text(encoding="utf-8")) or {}
    missing = missing_host_identity(base, host, identity)
    if not missing:
        return []
    merged = merge_host_overrides(host, {"services": missing})
    host_path.write_text(HOST_OVERRIDES_HEADER + dump_yaml(merged), encoding="utf-8")
    return sorted(missing)


def split_host_compose(compose: dict) -> tuple[dict, dict]:
    """Separate generated host identity and local phlo source mounts."""
    import re
    from copy import deepcopy

    shared = deepcopy(compose)
    local: dict = {"services": {}}
    for name, config in shared.get("services", {}).items():
        if not isinstance(config, dict):
            continue
        changes: dict = {}
        environment = config.get("environment", {})
        # A list, not a set: the order of the entries reaches the generated file, and
        # set order changes between processes, so a reviewed upgrade plan would go stale.
        # Only the generator sets PHLO_RUNTIME_UID/GID, and only for host identity,
        # so they move whether or not the file predates the host identity label.
        keys = ["PHLO_DEV_MODE", "PHLO_RUNTIME_UID", "PHLO_RUNTIME_GID"]
        home = host_identity_home(config)
        if isinstance(environment, dict):
            identities = {key: environment.pop(key) for key in keys if key in environment}
            # The generator set HOME along with the identity.
            if (
                "PHLO_RUNTIME_UID" in identities
                and "HOME" in environment
                and (home is None or environment["HOME"] == home)
            ):
                identities["HOME"] = environment.pop("HOME")
        elif isinstance(environment, list):
            identities = {}
            for item in environment:
                if isinstance(item, str) and item.split("=", 1)[0] in keys:
                    key, _, value = item.partition("=")
                    identities[key] = value
            config["environment"] = [
                item
                for item in environment
                if not isinstance(item, str) or item.split("=", 1)[0] not in keys
            ]
        else:
            identities = {}
        if identities:
            changes["environment"] = identities
        mounts = config.get("volumes", [])
        local_mounts = [
            mount
            for mount in mounts
            if (isinstance(mount, dict) and mount.get("target") == "/opt/phlo-dev")
            or (isinstance(mount, str) and "/opt/phlo-dev" in mount.split(":")[1:])
        ]
        if local_mounts:
            changes["volumes"] = local_mounts
            config["volumes"] = [mount for mount in mounts if mount not in local_mounts]
        if name == "phlo-api" and re.fullmatch(r"\d+:\d+", str(config.get("user", ""))):
            changes["user"] = config.pop("user")
        if changes:
            local["services"][name] = changes
    return shared, local


def compose_changes(shared: dict, local: dict) -> dict:
    """Render changed fields for the generated, ignored host override."""
    changes = {}
    for key, value in local.items():
        if key not in shared:
            changes[key] = value
        elif isinstance(value, dict) and isinstance(shared[key], dict):
            nested = compose_changes(shared[key], value)
            if nested:
                changes[key] = nested
        elif value != shared[key]:
            changes[key] = value
    # Dev mode removes an image while retaining its build; Compose accepts an
    # empty image and uses the local project/service image built from that context.
    if "image" in shared and "image" not in local:
        changes["image"] = ""
    return changes


def write_compose_layers(
    output_dir: Path,
    rendered: str,
    *,
    portable_rendered: str | None = None,
    preserve_shared: bool = False,
    production: bool = False,
) -> bool:
    """Write a portable base and an ignored overlay without moving build contexts.

    Returns True when ``preserve_shared`` kept an existing base that differs from
    the one rendered now (``phlo.yaml`` or phlo changed since it was written), so
    the caller can say how to apply the change instead of claiming it wrote it.
    """

    from phlo.config.layout import SHARED_LAYOUT_MARKER
    from phlo.yaml_reader import load_yaml
    from phlo.yaml_writer import dump_yaml

    marker = output_dir / ".gitignore"
    base = output_dir / "docker-compose.yml"
    if not marker.exists() or SHARED_LAYOUT_MARKER not in marker.read_text(encoding="utf-8"):
        base.write_text(rendered, encoding="utf-8")
        return False
    host_path = output_dir / HOST_OVERRIDES
    if production:
        kept_stale = False
        if not preserve_shared or not base.exists():
            base.write_text(rendered, encoding="utf-8")
        else:
            kept_stale = _kept_base_differs(base, load_yaml(rendered))
        # This file is generated by phlo; personal overrides remain separate.
        host_path.unlink(missing_ok=True)
        return kept_stale
    shared, _ = split_host_compose(load_yaml(portable_rendered or rendered))
    local = load_yaml(rendered)
    changes = compose_changes(shared, local)
    kept_stale = False
    if not preserve_shared or not base.exists():
        base.write_text(
            "# phlo shared Compose configuration\n# Dev mode: false\n" + dump_yaml(shared),
            encoding="utf-8",
        )
    else:
        kept_stale = _kept_base_differs(base, shared)
    host_path.parent.mkdir(parents=True, exist_ok=True)
    if changes:
        host_path.write_text(HOST_OVERRIDES_HEADER + dump_yaml(changes), encoding="utf-8")
    else:
        host_path.unlink(missing_ok=True)
    return kept_stale


def _kept_base_differs(base: Path, rendered: object) -> bool:
    """Whether the kept shared Compose file is not what phlo would write now."""
    import yaml

    from phlo.yaml_reader import load_yaml

    try:
        return load_yaml(base.read_text(encoding="utf-8")) != rendered
    except (OSError, yaml.YAMLError):
        return True
