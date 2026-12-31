"""The pinned engine is read from its published image, digest by digest."""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import tarfile
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request

import pytest
from phlo.exceptions import PhloCapabilitySetupError

from phlo_transform import engine_download
from phlo_transform.engine_download import download_engine

REPOSITORY = "registry.test/phlo/engine"


def _layer(name: str, contents: bytes) -> bytes:
    buffer = io.BytesIO()
    # Without a time in it, the same contents make the same bytes in a later second too.
    with (
        gzip.GzipFile(fileobj=buffer, mode="wb", mtime=0) as packed,
        tarfile.open(fileobj=packed, mode="w") as archive,
    ):
        info = tarfile.TarInfo(name)
        info.size = len(contents)
        archive.addfile(info, io.BytesIO(contents))
    return buffer.getvalue()


class FakeRegistry:
    """Serves an image with one engine for each platform it is given."""

    def __init__(self, layers: dict[tuple[str, str], bytes]) -> None:
        self.objects: dict[str, bytes] = {}
        manifests = []
        for (system, architecture), layer in layers.items():
            blob = self.add(layer)
            manifest = self.add(json.dumps({"layers": [{"digest": blob}]}).encode())
            platform = {"os": system, "architecture": architecture}
            manifests.append({"digest": manifest, "platform": platform})
        self.digest = self.add(json.dumps({"manifests": manifests}).encode())
        self.requests: list[str] = []

    def add(self, body: bytes) -> str:
        digest = f"sha256:{hashlib.sha256(body).hexdigest()}"
        self.objects[digest] = body
        return digest

    def __call__(self, request: Request | str, timeout: float) -> io.BytesIO:
        if isinstance(request, str):
            return io.BytesIO(b'{"token": "anonymous"}')
        # Redirects to blob storage must not carry the registry's token.
        assert request.unredirected_hdrs["Authorization"] == "Bearer anonymous"
        assert "Authorization" not in request.headers
        self.requests.append(request.full_url)
        return io.BytesIO(self.objects[request.full_url.rsplit("/", 1)[1]])


@pytest.fixture
def registry(monkeypatch: pytest.MonkeyPatch) -> FakeRegistry:
    fake = FakeRegistry(
        {
            ("linux", "amd64"): _layer("phlo-transform", b"linux engine"),
            ("darwin", "arm64"): _layer("phlo-transform", b"mac engine"),
            ("windows", "amd64"): _layer("Files/phlo-transform.exe", b"windows engine"),
        }
    )
    monkeypatch.setattr(engine_download, "urlopen", fake)
    return fake


@pytest.mark.parametrize(
    ("system", "machine", "executable", "contents"),
    [
        ("Linux", "x86_64", "phlo-transform", b"linux engine"),
        ("Darwin", "arm64", "phlo-transform", b"mac engine"),
        ("Windows", "AMD64", "phlo-transform.exe", b"windows engine"),
    ],
)
def test_each_machine_gets_its_own_engine(
    registry: FakeRegistry,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    system: str,
    machine: str,
    executable: str,
    contents: bytes,
) -> None:
    monkeypatch.setattr(engine_download.platform, "system", lambda: system)
    monkeypatch.setattr(engine_download.platform, "machine", lambda: machine)
    target = tmp_path / "bin" / "engine"

    assert download_engine(REPOSITORY, registry.digest, executable, target) == target

    assert target.read_bytes() == contents
    assert target.stat().st_mode & 0o111
    # Nothing half-written is left; the tag keeps the folder out of backups.
    assert {path.name for path in target.parent.iterdir()} == {"engine", "CACHEDIR.TAG"}


def _linux(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(engine_download.platform, "system", lambda: "Linux")
    monkeypatch.setattr(engine_download.platform, "machine", lambda: "x86_64")


def test_a_changed_layer_is_refused(
    registry: FakeRegistry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _linux(monkeypatch)
    for digest, body in registry.objects.items():
        if body == _layer("phlo-transform", b"linux engine"):
            registry.objects[digest] = _layer("phlo-transform", b"someone else's engine")
    target = tmp_path / "engine"

    with pytest.raises(PhloCapabilitySetupError, match="checksum mismatch"):
        download_engine(REPOSITORY, registry.digest, "phlo-transform", target)

    assert not target.exists()


def test_a_machine_without_an_engine_is_told_so(
    registry: FakeRegistry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(engine_download.platform, "system", lambda: "Plan9")
    monkeypatch.setattr(engine_download.platform, "machine", lambda: "pdp11")

    with pytest.raises(PhloCapabilitySetupError, match="no published engine for plan9/pdp11"):
        download_engine(REPOSITORY, registry.digest, "phlo-transform", tmp_path / "engine")


def test_no_network_says_what_to_do(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _linux(monkeypatch)

    def offline(request: Request | str, timeout: float) -> io.BytesIO:
        raise URLError("no route to host")

    monkeypatch.setattr(engine_download, "urlopen", offline)

    with pytest.raises(PhloCapabilitySetupError, match="no route to host") as error:
        download_engine(REPOSITORY, "sha256:00", "phlo-transform", tmp_path / "engine")

    assert any("--from-source" in suggestion for suggestion in error.value.suggestions or [])
