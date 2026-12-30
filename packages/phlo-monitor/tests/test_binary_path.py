"""Finding the monitor's screen for this machine."""

from __future__ import annotations

import hashlib
import io
import json
import sys
from typing import TYPE_CHECKING
from urllib.error import HTTPError, URLError

import pytest

from phlo_monitor import screen as phlo_monitor

if TYPE_CHECKING:
    from pathlib import Path
    from urllib.request import Request


@pytest.mark.parametrize(
    ("system", "machine", "expected"),
    [
        ("linux", "x86_64", "linux-amd64"),
        ("linux", "aarch64", "linux-arm64"),
        ("darwin", "arm64", "darwin-arm64"),
        ("win32", "AMD64", "windows-amd64"),
    ],
)
def test_target_names_the_platform_as_the_wheel_does(
    monkeypatch: pytest.MonkeyPatch, system: str, machine: str, expected: str
) -> None:
    monkeypatch.setattr(sys, "platform", system)
    monkeypatch.setattr(phlo_monitor.platform, "machine", lambda: machine)
    assert phlo_monitor.target() == expected


def test_an_unknown_machine_has_no_screen(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(phlo_monitor.platform, "machine", lambda: "riscv64")
    with pytest.raises(phlo_monitor.ScreenMissing, match="riscv64"):
        phlo_monitor.target()


def test_a_shipped_screen_is_used(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    shipped = tmp_path / "bin" / phlo_monitor.target() / phlo_monitor._name()
    shipped.parent.mkdir(parents=True)
    shipped.write_bytes(b"")
    monkeypatch.setattr(phlo_monitor, "_PACKAGE", tmp_path)
    assert phlo_monitor.binary_path() == shipped


class FakeRegistry:
    """Serves one published screen for this machine."""

    def __init__(self, contents: bytes = b"the screen") -> None:
        self.contents = contents
        self.published: set[str] = set()
        self.reachable = True
        self.requests: list[str] = []

    def __call__(self, request: Request, timeout: float) -> io.BytesIO:
        url = request.full_url
        self.requests.append(url)
        if not self.reachable:
            raise URLError("no route to host")
        if "/token?" in url:
            return io.BytesIO(b'{"token": "anonymous"}')
        # Redirects to blob storage must not carry the registry's token.
        assert request.unredirected_hdrs["Authorization"] == "Bearer anonymous"
        assert "Authorization" not in request.headers
        blob = f"sha256:{hashlib.sha256(b'the screen').hexdigest()}"
        if "/blobs/" in url:
            assert url.endswith(blob)
            return io.BytesIO(self.contents)
        if url.rsplit("/", 1)[1] not in self.published:
            raise HTTPError(url, 404, "Not Found", None, None)  # type: ignore[arg-type]  # reason: urllib accepts None here
        title = f"{phlo_monitor.target()}/{phlo_monitor._name()}"
        layer = {"digest": blob, "annotations": {"org.opencontainers.image.title": title}}
        return io.BytesIO(json.dumps({"layers": [layer]}).encode())


@pytest.fixture
def registry(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> FakeRegistry:
    fake = FakeRegistry()
    monkeypatch.setattr(phlo_monitor, "urlopen", fake)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    return fake


@pytest.fixture
def installed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> str:
    """An install from GitHub: a package that names its source, with no screen."""
    package = tmp_path / "pkg"
    package.mkdir()
    (package / "screen-source").write_text("d" * 64 + "\n")
    monkeypatch.setattr(phlo_monitor, "_PACKAGE", package)
    monkeypatch.setattr(phlo_monitor, "_SOURCE", tmp_path / "go")
    # A Go on the machine is never used, whatever state it is in.
    monkeypatch.setattr(phlo_monitor.shutil, "which", lambda name: "/broken/go")
    return "d" * 64


def test_an_install_without_a_screen_downloads_it_once(
    registry: FakeRegistry, installed: str
) -> None:
    registry.published.add(installed)
    screen = phlo_monitor.binary_path()
    assert screen.read_bytes() == b"the screen"
    assert sys.platform.startswith("win") or screen.stat().st_mode & 0o111
    asked = len(registry.requests)
    assert phlo_monitor.binary_path() == screen
    assert len(registry.requests) == asked


def test_a_damaged_download_is_not_kept(registry: FakeRegistry, installed: str) -> None:
    registry.published.add(installed)
    registry.contents = b"something else"
    with pytest.raises(phlo_monitor.ScreenMissing, match="damaged"):
        phlo_monitor.binary_path()
    registry.contents = b"the screen"
    assert phlo_monitor.binary_path().read_bytes() == b"the screen"


def test_an_unpublished_screen_says_what_to_do(registry: FakeRegistry, installed: str) -> None:
    with pytest.raises(phlo_monitor.ScreenMissing, match="not published.*update phlo"):
        phlo_monitor.binary_path()


def test_without_a_network_it_names_the_address(registry: FakeRegistry, installed: str) -> None:
    registry.reachable = False
    with pytest.raises(phlo_monitor.ScreenMissing, match=r"ghcr\.io"):
        phlo_monitor.binary_path()


def test_without_a_screen_or_source_it_says_to_reinstall(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(phlo_monitor, "_PACKAGE", tmp_path)
    monkeypatch.setattr(phlo_monitor, "_SOURCE", tmp_path / "go")
    with pytest.raises(phlo_monitor.ScreenMissing, match="Reinstall phlo"):
        phlo_monitor.binary_path()


def test_the_source_is_named_alike_on_every_system(tmp_path: Path) -> None:
    unix, windows = tmp_path / "unix", tmp_path / "windows"
    for folder, newline in ((unix, b"\n"), (windows, b"\r\n")):
        folder.mkdir()
        (folder / "main.go").write_bytes(b"package main" + newline)
    # A change to a test alone needs no new screen.
    (windows / "main_test.go").write_bytes(b"package main")
    assert phlo_monitor.source_digest(unix) == phlo_monitor.source_digest(windows)
    (unix / "main.go").write_bytes(b"package main // changed\n")
    assert phlo_monitor.source_digest(unix) != phlo_monitor.source_digest(windows)


def _checkout(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, go_script: str | None) -> Path:
    source = tmp_path / "go"
    source.mkdir()
    (source / "go.mod").write_text("module x\n")
    (source / "main.go").write_text("package main\n")
    go = tmp_path / "tools" / "go"
    go.parent.mkdir()
    if go_script is not None:
        go.write_text("#!/bin/sh\n" + go_script)
        go.chmod(0o755)
    monkeypatch.setattr(phlo_monitor, "_PACKAGE", tmp_path / "pkg")
    monkeypatch.setattr(phlo_monitor, "_SOURCE", source)
    monkeypatch.setattr(phlo_monitor.shutil, "which", lambda name: str(go) if go_script else None)
    return source


def test_an_unchanged_checkout_needs_no_go(
    registry: FakeRegistry, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    source = _checkout(monkeypatch, tmp_path, None)
    registry.published.add(phlo_monitor.source_digest(source))
    assert phlo_monitor.binary_path().read_bytes() == b"the screen"


def test_a_changed_checkout_without_go_says_to_install_it(
    registry: FakeRegistry, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _checkout(monkeypatch, tmp_path, None)
    with pytest.raises(phlo_monitor.ScreenMissing, match="Install Go"):
        phlo_monitor.binary_path()


@pytest.mark.skipif(sys.platform.startswith("win"), reason="the fake go is a shell script")
def test_a_changed_checkout_compiles_once_per_source(
    registry: FakeRegistry, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # The fake go fails as Go does when GOROOT is wrong, counts its runs and
    # writes its -o target.
    monkeypatch.setenv("GOROOT", "/removed/go")
    source = _checkout(
        monkeypatch,
        tmp_path,
        'test -z "$GOROOT" || exit 2\necho run >> "$(dirname "$0")/runs"\n'
        'while [ "$1" != -o ]; do shift; done\necho compiled > "$2"\n',
    )
    built = phlo_monitor.binary_path()
    assert built.read_text() == "compiled\n"
    assert built.parent.parent == tmp_path / "cache" / "phlo-monitor"
    assert phlo_monitor.binary_path() == built
    assert (tmp_path / "tools" / "runs").read_text().count("run") == 1
    (source / "main.go").write_text("package main // changed\n")
    assert phlo_monitor.binary_path() != built


@pytest.mark.skipif(sys.platform.startswith("win"), reason="the fake go is a shell script")
def test_a_failed_compile_says_why(
    registry: FakeRegistry, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _checkout(monkeypatch, tmp_path, 'echo "main.go:1: syntax error" >&2\nexit 1\n')
    with pytest.raises(phlo_monitor.ScreenMissing, match="syntax error"):
        phlo_monitor.binary_path()
