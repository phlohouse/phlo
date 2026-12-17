"""Locate, install, and invoke the Phlo Transform CLI binary.

The Python provider is a thin adapter over the Rust engine: every semantic
answer comes from the binary's JSON reports rather than a reimplementation.
The binary is looked up in ``PHLO_TRANSFORM_BIN``, then ``.phlo/bin``, then
``PATH``. A project binary built for another operating system (a macOS
``.phlo/bin`` seen from a Linux container) is skipped. ``phlo transform
install`` builds the pinned engine revision from source into ``.phlo/bin``
(or downloads a named release), and service images compile the same revision
in, so the host and the stack run one engine.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import subprocess
import tarfile
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.request import urlopen

from phlo.exceptions import PhloCapabilitySetupError
from phlo.logging import get_logger

from phlo_transform.settings import TransformSettings

logger = get_logger(__name__)

RELEASE_BASE_URL = "https://github.com/phlohouse/phlo-transform/releases/download"
SOURCE_REPOSITORY = "https://github.com/phlohouse/phlo-transform"
BINARY_NAME = "phlo-transform"
# The engine revision this package is tested against. Service images copy its
# published image (ENGINE_IMAGE) and `phlo transform install` builds it. Its bundled
# DuckDB must match the DuckDB phlo projects resolve, because DuckLake catalogs
# refuse readers of another format version.
ENGINE_REVISION = "1277d7b6dc59e82063a307cbd7b9df3bbb43bdaa"
# The engine repository publishes each main commit's Linux binary as an image
# (linux/amd64 and linux/arm64). Service images copy the engine from it by
# digest instead of compiling Rust.
ENGINE_IMAGE_REPOSITORY = "ghcr.io/phlohouse/phlo-transform-engine"
ENGINE_IMAGE_DIGEST = "sha256:0000000000000000000000000000000000000000000000000000000000000000"
ENGINE_IMAGE = f"{ENGINE_IMAGE_REPOSITORY}:{ENGINE_REVISION}@{ENGINE_IMAGE_DIGEST}"

_TARGETS = {
    ("linux", "x86_64"): "x86_64-unknown-linux-gnu",
    ("linux", "amd64"): "x86_64-unknown-linux-gnu",
    ("linux", "aarch64"): "aarch64-unknown-linux-gnu",
    ("linux", "arm64"): "aarch64-unknown-linux-gnu",
    ("darwin", "x86_64"): "x86_64-apple-darwin",
    ("darwin", "arm64"): "aarch64-apple-darwin",
    ("windows", "amd64"): "x86_64-pc-windows-msvc",
    ("windows", "x86_64"): "x86_64-pc-windows-msvc",
}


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


def release_target() -> str:
    """Return the release target triple for the current platform."""

    system = platform.system().lower()
    machine = platform.machine().lower()
    target = _TARGETS.get((system, machine))
    if target is None:
        raise PhloCapabilitySetupError(
            capability="transform",
            required=True,
            message=f"phlo-transform has no portable release for {system}/{machine}",
            suggestions=[
                "Build the engine from source: cargo install --path crates/phlo-transform-cli",
                "Point PHLO_TRANSFORM_BIN at an existing phlo-transform executable",
            ],
        )
    return target


_EXECUTABLE_MAGIC = {
    "linux": (b"\x7fELF",),
    "darwin": (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe"),
    "windows": (b"MZ",),
}


def runs_here(path: Path) -> bool:
    """Return False for an executable built for another operating system.

    A project's ``.phlo/bin`` is shared between the host and the stack's
    containers through the project mount, so a macOS binary installed on the
    host must not shadow the Linux engine compiled into the image.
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
    candidates = [project_root / ".phlo" / "bin" / binary_name()]
    on_path = shutil.which(BINARY_NAME)
    if on_path:
        candidates.append(Path(on_path))
    for candidate in candidates:
        if not candidate.is_file():
            continue
        if not runs_here(candidate):
            logger.info("phlo_transform_binary_skipped_other_platform", path=str(candidate))
            continue
        return candidate
    return None


def require_binary(project_root: Path, settings: TransformSettings) -> Path:
    """Return the installed binary or raise actionable setup guidance."""

    binary = find_binary(project_root, settings)
    if binary is not None:
        return binary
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
    for key, value in (environment or {}).items():
        if value is None:
            env.pop(key, None)
        else:
            env[key] = value
    try:
        # reason: the executable path is resolved from settings or PATH, not shell input.
        completed = subprocess.run(  # noqa: S603 - the executable path is resolved locally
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


def _download(url: str, timeout: float) -> bytes:
    # reason: the URL is a fixed GitHub release asset built by this package.
    with urlopen(url, timeout=timeout) as response:  # noqa: S310 - fixed GitHub release URL
        return response.read()


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _safe_extract(archive: Path, destination: Path) -> list[Path]:
    """Extract a release archive without path traversal and return members."""

    extracted: list[Path] = []
    with tarfile.open(archive, "r:gz") as tar:
        for member in tar.getmembers():
            target = (destination / member.name).resolve()
            if not target.is_relative_to(destination.resolve()):
                raise ValueError(f"archive member escapes the destination: {member.name}")
            if not member.isfile():
                continue
            tar.extract(member, path=destination, filter="data")
            extracted.append(target)
    return extracted


def install_from_source(
    project_root: Path,
    settings: TransformSettings,
    *,
    revision: str | None = None,
    force: bool = False,
) -> Path:
    """Build the pinned engine revision with cargo into ``.phlo/bin`` and return it."""

    destination = project_root / ".phlo" / "bin"
    target_path = destination / binary_name()
    if target_path.exists() and runs_here(target_path) and not force:
        return target_path
    cargo = shutil.which("cargo")
    if cargo is None:
        raise PhloCapabilitySetupError(
            capability="transform",
            required=True,
            message="Building the phlo-transform engine needs Rust's cargo on PATH",
            suggestions=[
                "Install Rust from https://rustup.rs, then run phlo transform install again",
                "Or download a published release: phlo transform install --release 0.1.0",
            ],
        )
    rev = revision or ENGINE_REVISION
    with tempfile.TemporaryDirectory() as temporary:
        command = [
            cargo,
            "install",
            "--locked",
            "--git",
            SOURCE_REPOSITORY,
            "--rev",
            rev,
            "phlo-transform-cli",
            "--root",
            temporary,
        ]
        logger.info("phlo_transform_engine_build_started", revision=rev)
        # reason: cargo is resolved from PATH and the arguments are fixed here.
        completed = subprocess.run(command, check=False)  # noqa: S603
        built = Path(temporary) / "bin" / binary_name()
        if completed.returncode != 0 or not built.is_file():
            raise PhloCapabilitySetupError(
                capability="transform",
                required=True,
                message=f"cargo could not build phlo-transform at {rev}",
                suggestions=["Read cargo's output above", "Check network access to github.com"],
            )
        destination.mkdir(parents=True, exist_ok=True)
        staged = destination / f".{binary_name()}.tmp"
        shutil.copyfile(built, staged)
    staged.chmod(0o755)
    staged.replace(target_path)
    logger.info("phlo_transform_binary_installed", revision=rev, path=str(target_path))
    return target_path


def install_binary(
    project_root: Path,
    settings: TransformSettings,
    *,
    version: str | None = None,
    force: bool = False,
) -> Path:
    """Download the pinned release binary into ``.phlo/bin`` and return it."""

    destination = project_root / ".phlo" / "bin"
    destination.mkdir(parents=True, exist_ok=True)
    target_path = destination / binary_name()
    if target_path.exists() and not force:
        return target_path

    release = version or settings.release_version
    target = release_target()
    archive_url = f"{RELEASE_BASE_URL}/v{release}/{BINARY_NAME}-{target}.tar.gz"
    archive_bytes = _download(archive_url, timeout=max(settings.timeout_seconds, 60.0))
    checksum_bytes = _download(f"{archive_url}.sha256", timeout=max(settings.timeout_seconds, 60.0))
    expected = checksum_bytes.decode("utf-8").split()[0].strip().lower()
    actual = _sha256(archive_bytes)
    if actual != expected:
        raise PhloCapabilitySetupError(
            capability="transform",
            required=True,
            message=(
                f"phlo-transform {release} checksum mismatch for {target}: "
                f"expected {expected}, got {actual}"
            ),
            suggestions=[
                "Retry phlo transform install",
                "Pin a different PHLO_TRANSFORM_RELEASE_VERSION",
            ],
        )

    with tempfile.TemporaryDirectory(dir=destination) as temporary:
        archive = Path(temporary) / "release.tar.gz"
        archive.write_bytes(archive_bytes)
        extracted = _safe_extract(archive, Path(temporary))
        candidate = next(
            (path for path in extracted if path.name in {BINARY_NAME, f"{BINARY_NAME}.exe"}),
            None,
        )
        if candidate is None:
            raise PhloCapabilitySetupError(
                capability="transform",
                required=True,
                message=f"release archive {archive_url} does not contain {BINARY_NAME}",
                suggestions=["Report the broken release or pin another version"],
            )
        staged = destination / f".{binary_name()}.tmp"
        shutil.copyfile(candidate, staged)
    staged.chmod(0o755)
    staged.replace(target_path)
    logger.info(
        "phlo_transform_binary_installed",
        version=release,
        target=target,
        path=str(target_path),
    )
    return target_path


__all__ = [
    "BINARY_NAME",
    "BinaryCapabilities",
    "ENGINE_IMAGE",
    "ENGINE_REVISION",
    "SOURCE_REPOSITORY",
    "RELEASE_BASE_URL",
    "Invocation",
    "binary_capabilities",
    "binary_name",
    "binary_version",
    "find_binary",
    "install_binary",
    "install_from_source",
    "release_target",
    "require_binary",
    "require_feature",
    "run_cli",
    "run_json",
    "runs_here",
]
