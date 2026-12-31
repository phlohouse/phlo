"""Locate, install, and invoke the phlo-transform CLI binary.

The Python provider is a thin adapter over the Rust engine: every semantic
answer comes from the binary's JSON reports rather than a reimplementation.
The binary is looked up in ``PHLO_TRANSFORM_BIN``, then ``.phlo/bin``, then
``PATH``. Its name in ``.phlo/bin`` carries the platform and revision, so an
engine from another system or an older phlo is never used. Outside the stack the
pinned engine revision is downloaded into ``.phlo/bin`` when it is first
needed, from the image that service images copy it from, so the host and the
stack run one engine.
"""

from __future__ import annotations

import contextlib
import json
import os
import platform
import shutil
import subprocess
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from phlo.cache_folders import mark_cache
from phlo.config.network import inside_container
from phlo.exceptions import PhloCapabilitySetupError
from phlo.logging import get_logger

from phlo_transform.engine_download import download_engine, machine
from phlo_transform.settings import TransformSettings

logger = get_logger(__name__)

SOURCE_REPOSITORY = "https://github.com/phlohouse/phlo-transform"
BINARY_NAME = "phlo-transform"
# The engine revision this package is tested against. Service images copy its
# published image (ENGINE_IMAGE) and `phlo transform install` downloads it. Its bundled
# DuckDB must match the DuckDB phlo projects resolve, because DuckLake catalogs
# refuse readers of another format version.
ENGINE_REVISION = "9ff7814ab20430b18e5509e17d0bd5bf1d1c2bac"
# The engine repository publishes each main commit's binaries as an image, for
# Linux, macOS and Windows. Service images copy the engine from it by digest and
# the host downloads its own, so neither compiles Rust.
ENGINE_IMAGE_REPOSITORY = "ghcr.io/phlohouse/phlo-transform-engine"
ENGINE_IMAGE_DIGEST = "sha256:53bdf54bf4266b59fadb2269ad3a75768f850b9abf4fb0a11e962694d11da550"
ENGINE_IMAGE = f"{ENGINE_IMAGE_REPOSITORY}:{ENGINE_REVISION}@{ENGINE_IMAGE_DIGEST}"


@dataclass(frozen=True, slots=True)
class Invocation:
    """Captured result of one CLI invocation."""

    command: tuple[str, ...]
    returncode: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        """Return True when the process exited successfully."""

        return self.returncode == 0

    def json(self) -> dict | None:
        """Parse the JSON report emitted on stdout, if any."""

        text = self.stdout.strip()
        if not text:
            return None
        try:
            payload = json.loads(text)
        except ValueError:
            return None
        return payload if isinstance(payload, dict) else None


def binary_name() -> str:
    """Return the executable name for the current platform."""

    return f"{BINARY_NAME}.exe" if platform.system().lower() == "windows" else BINARY_NAME


_EXECUTABLE_MAGIC = {
    "linux": (b"\x7fELF",),
    "darwin": (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe"),
    "windows": (b"MZ",),
}


def downloaded_binary(project_root: Path) -> Path:
    """Where this machine's copy of the pinned engine goes, downloaded or built.

    The name carries the platform and revision: a project mounted in a container
    keeps both systems' engines apart, and a newer phlo downloads a newer engine.
    """

    system, architecture = machine()
    suffix = ".exe" if system == "windows" else ""
    name = f"{BINARY_NAME}-{ENGINE_REVISION[:12]}-{system}-{architecture}{suffix}"
    return project_root / ".phlo" / "bin" / name


def runs_here(path: Path) -> bool:
    """Return False for an executable built for another operating system.

    One found on ``PATH`` may be: a folder shared with a container, for example.
    """

    magics = _EXECUTABLE_MAGIC.get(platform.system().lower())
    if magics is None:
        return True
    try:
        with path.open("rb") as handle:
            head = handle.read(4)
    except OSError:
        return False
    return head.startswith(magics)


def find_binary(project_root: Path, settings: TransformSettings) -> Path | None:
    """Return the first usable binary path, or None when none is installed."""

    if settings.binary:
        configured = Path(settings.binary).expanduser()
        configured = configured if configured.is_absolute() else project_root / configured
        # An explicitly configured binary is used as given; a wrong one fails loudly.
        return configured if configured.is_file() else None
    candidates = [downloaded_binary(project_root)]
    on_path = shutil.which(BINARY_NAME)
    if on_path:
        candidates.append(Path(on_path))
    for candidate in candidates:
        if not candidate.is_file():
            continue
        if not runs_here(candidate):
            logger.debug("phlo_transform_binary_skipped_other_platform", path=str(candidate))
            continue
        if candidate == downloaded_binary(project_root):
            # One that came along with phlo's own program has no mark yet, and backups
            # would copy it each time. A container can have the folder read-only.
            with contextlib.suppress(OSError):
                mark_cache(candidate.parent)
        return candidate
    return None


def require_binary(project_root: Path, settings: TransformSettings) -> Path:
    """Return the installed binary, downloading the pinned engine when there is none.

    Inside the stack the images carry the engine, so a missing one there means
    they were built without it, which a download would only hide.
    """

    binary = find_binary(project_root, settings)
    if binary is not None:
        return binary
    if not settings.binary and not inside_container():
        return install_binary(project_root)
    raise PhloCapabilitySetupError(
        capability="transform",
        required=True,
        message="phlo-transform workspace found but the phlo-transform executable is missing",
        suggestions=[
            "Run: phlo transform install",
            "In the stack, run phlo services init so the images compile the engine in",
            "Or set PHLO_TRANSFORM_BIN to an existing executable",
        ],
    )


@dataclass(frozen=True, slots=True)
class BinaryCapabilities:
    """What one engine binary reports through ``capabilities --json``."""

    version: str
    contract: int
    adapters: tuple[str, ...]
    features: frozenset[str]

    def supports(self, feature: str) -> bool:
        """Return True when the binary reports ``feature``."""

        return feature in self.features


_CAPABILITIES: dict[tuple[str, int, int], BinaryCapabilities] = {}


def binary_capabilities(binary: Path, settings: TransformSettings) -> BinaryCapabilities:
    """Return the adapters and features the binary reports about itself.

    The answer is cached per binary file (path, size and modification time),
    so a reinstalled engine is asked again. A binary that cannot report its
    capabilities predates the contract phlo relies on and is refused with
    reinstall guidance rather than guessed at.
    """

    try:
        stat = binary.stat()
    except OSError as exc:
        raise PhloCapabilitySetupError(
            capability="transform",
            required=True,
            message=f"phlo-transform executable not found: {binary}",
            suggestions=["Run: phlo transform install"],
            cause=exc,
        ) from exc
    cache_key = (str(binary), stat.st_size, stat.st_mtime_ns)
    cached = _CAPABILITIES.get(cache_key)
    if cached is not None:
        return cached
    invocation = run_cli(binary, ["capabilities", "--json"], settings=settings, root=None)
    payload = (invocation.json() if invocation.ok else None) or {}
    adapters = payload.get("adapters")
    features = payload.get("features")
    if not isinstance(adapters, list) or not isinstance(features, list):
        raise PhloCapabilitySetupError(
            capability="transform",
            required=True,
            message=(
                f"phlo-transform at {binary} does not report its capabilities; "
                f"it predates engine revision {ENGINE_REVISION[:7]}"
            ),
            suggestions=[
                "Run: phlo transform install --force",
                "In the stack, rebuild the images: phlo services start --build",
            ],
        )
    capabilities = BinaryCapabilities(
        version=str(payload.get("version") or ""),
        contract=int(payload.get("contract") or 0),
        adapters=tuple(str(adapter) for adapter in adapters),
        features=frozenset(str(feature) for feature in features),
    )
    _CAPABILITIES[cache_key] = capabilities
    return capabilities


def require_feature(binary: Path, settings: TransformSettings, feature: str, purpose: str) -> None:
    """Raise setup guidance when the binary does not support ``feature``."""

    if binary_capabilities(binary, settings).supports(feature):
        return
    raise PhloCapabilitySetupError(
        capability="transform",
        required=True,
        message=f"phlo-transform at {binary} cannot {purpose} (no '{feature}' feature)",
        suggestions=[
            "Run: phlo transform install --force",
            "In the stack, rebuild the images: phlo services start --build",
        ],
    )


def binary_version(binary: Path, settings: TransformSettings) -> str | None:
    """Return the binary's reported version, or None when it cannot be read."""

    invocation = run_cli(binary, [], settings=settings, root=None, extra_args=["--version"])
    text = (invocation.stdout or invocation.stderr).strip().splitlines()
    if not text:
        return None
    return text[0].strip()


def _public_command(command: list[str]) -> list[str]:
    public: list[str] = []
    redact_next = False
    for argument in command:
        if redact_next:
            public.append("[redacted]")
            redact_next = False
        elif argument in {"--trino-password", "--nessie-token"}:
            public.append(argument)
            redact_next = True
        elif argument.startswith(("--trino-password=", "--nessie-token=")):
            public.append(argument.partition("=")[0] + "=[redacted]")
        else:
            public.append(argument)
    return public


def run_cli(
    binary: Path,
    args: list[str],
    *,
    settings: TransformSettings,
    root: Path | None,
    extra_args: list[str] | None = None,
    environment: Mapping[str, str | None] | None = None,
) -> Invocation:
    """Invoke the CLI and capture its output without raising on failure."""

    command = [str(binary)]
    if root is not None:
        command.extend(["--root", str(root)])
    command.extend(extra_args or [])
    command.extend(args)
    public_command = _public_command(command)
    env = {**os.environ}
    if settings.state_url:
        env["PHLO_STATE_URL"] = settings.state_url
    for key, value in (environment or {}).items():
        if value is None:
            env.pop(key, None)
        else:
            env[key] = value
    try:
        # reason: the executable path is resolved from settings or PATH, not shell input.
        completed = subprocess.run(  # reason: the executable path is resolved locally
            command,
            capture_output=True,
            text=True,
            check=False,
            env=env,
            timeout=settings.timeout_seconds,
        )
    except FileNotFoundError as exc:
        raise PhloCapabilitySetupError(
            capability="transform",
            required=True,
            message=f"phlo-transform executable not found: {binary}",
            suggestions=["Run: phlo transform install"],
            cause=exc,
        ) from exc
    except subprocess.TimeoutExpired as exc:
        exc.cmd = public_command
        raise PhloCapabilitySetupError(
            capability="transform",
            required=True,
            message=f"phlo-transform exceeded {settings.timeout_seconds:.0f}s: {' '.join(public_command)}",
            suggestions=["Raise PHLO_TRANSFORM_TIMEOUT_SECONDS or narrow the selection"],
            cause=exc,
        ) from exc
    logger.debug(
        "phlo_transform_cli_finished",
        command=" ".join(public_command),
        returncode=completed.returncode,
    )
    return Invocation(
        command=tuple(public_command),
        returncode=completed.returncode,
        stdout=completed.stdout or "",
        stderr=completed.stderr or "",
    )


def run_json(
    binary: Path,
    args: list[str],
    *,
    settings: TransformSettings,
    root: Path,
    environment: Mapping[str, str | None] | None = None,
) -> tuple[dict | None, Invocation]:
    """Invoke the CLI with ``--json`` and return the parsed report and process."""

    invocation = run_cli(
        binary, ["--json", *args], settings=settings, root=root, environment=environment
    )
    return invocation.json(), invocation


def install_from_source(
    project_root: Path,
    settings: TransformSettings,
    *,
    force: bool = False,
) -> Path:
    """Build the pinned engine revision with cargo into ``.phlo/bin`` and return it."""

    target_path = downloaded_binary(project_root)
    destination = target_path.parent
    if target_path.exists() and runs_here(target_path) and not force:
        return target_path
    cargo = shutil.which("cargo")
    if cargo is None:
        raise PhloCapabilitySetupError(
            capability="transform",
            required=True,
            message="Building the phlo-transform engine needs Rust's cargo on PATH",
            suggestions=[
                "Install Rust from https://rustup.rs, then run phlo transform install --from-source again",
                "Or download the published engine: phlo transform install",
            ],
        )
    with tempfile.TemporaryDirectory() as temporary:
        command = [
            cargo,
            "install",
            "--locked",
            "--git",
            SOURCE_REPOSITORY,
            "--rev",
            ENGINE_REVISION,
            "phlo-transform-cli",
            "--root",
            temporary,
        ]
        logger.info("phlo_transform_engine_build_started", revision=ENGINE_REVISION)
        # reason: cargo is resolved from PATH and the arguments are fixed here.
        completed = subprocess.run(command, check=False)
        built = Path(temporary) / "bin" / binary_name()
        if completed.returncode != 0 or not built.is_file():
            raise PhloCapabilitySetupError(
                capability="transform",
                required=True,
                message=f"cargo could not build phlo-transform at {ENGINE_REVISION}",
                suggestions=["Read cargo's output above", "Check network access to github.com"],
            )
        mark_cache(destination)
        staged = destination / f".{binary_name()}.tmp"
        shutil.copyfile(built, staged)
    staged.chmod(0o755)
    staged.replace(target_path)
    logger.info("phlo_transform_binary_installed", revision=ENGINE_REVISION, path=str(target_path))
    return target_path


def install_binary(project_root: Path, *, force: bool = False) -> Path:
    """Download the pinned engine for this machine into ``.phlo/bin`` and return it."""

    target = downloaded_binary(project_root)
    if target.is_file() and not force:
        return target
    return download_engine(ENGINE_IMAGE_REPOSITORY, ENGINE_IMAGE_DIGEST, binary_name(), target)


__all__ = [
    "BINARY_NAME",
    "BinaryCapabilities",
    "ENGINE_IMAGE",
    "ENGINE_REVISION",
    "SOURCE_REPOSITORY",
    "Invocation",
    "binary_capabilities",
    "binary_name",
    "binary_version",
    "downloaded_binary",
    "find_binary",
    "install_binary",
    "install_from_source",
    "require_binary",
    "require_feature",
    "run_cli",
    "run_json",
    "runs_here",
]
