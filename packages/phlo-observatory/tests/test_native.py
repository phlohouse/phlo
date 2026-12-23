"""How the ``observatory`` service serves the web UI without a container."""

from __future__ import annotations

from pathlib import Path

import pytest

from phlo_observatory import native


@pytest.fixture
def package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(native, "SOURCE", tmp_path)
    monkeypatch.setattr(native, "SERVER", tmp_path / ".output" / "server" / "index.mjs")
    monkeypatch.setattr(native, "_VITE", tmp_path / "vite.js")
    monkeypatch.setattr(native, "node", lambda: "/bin/node")
    return tmp_path


def test_a_published_package_runs_its_built_server(package: Path) -> None:
    native.SERVER.parent.mkdir(parents=True)
    native.SERVER.touch()
    native._VITE.touch()
    assert native.command("127.0.0.1", "3001") == ["/bin/node", str(native.SERVER)]


def test_a_source_checkout_runs_the_development_server(package: Path) -> None:
    native._VITE.touch()
    command = native.command("127.0.0.1", "3001")
    assert command[1:] == [str(native._VITE), "dev", "--host", "127.0.0.1", "--port", "3001"]


def test_a_package_that_cannot_serve_says_how_to_build_it(package: Path) -> None:
    with pytest.raises(native.NativeObservatoryError, match="make observatory-server"):
        native.command("127.0.0.1", "3001")


def test_the_web_server_gets_none_of_the_projects_secrets(
    package: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    native.SERVER.parent.mkdir(parents=True)
    native.SERVER.touch()
    monkeypatch.setenv("POSTGRES_PASSWORD", "secret")
    monkeypatch.setenv("PHLO_API_URL", "http://127.0.0.1:4000")
    monkeypatch.chdir(package)
    started: list[dict[str, str]] = []
    monkeypatch.setattr(native.os, "execve", lambda _path, _args, env: started.append(env))
    native.main()
    assert started[0]["PHLO_API_URL"] == "http://127.0.0.1:4000"
    assert started[0]["NODE_ENV"] == "production"
    assert "POSTGRES_PASSWORD" not in started[0]
