"""A wheel built from plain sources, as a GitHub install does, gets its web server built.

``scripts/check_observatory_wheel.py`` checks the wheel itself, in CI and in a release.
"""

from __future__ import annotations

import runpy
from pathlib import Path

import pytest
import setuptools
from setuptools.command.build_py import build_py

PROJECT = Path(__file__).resolve().parents[1]


@pytest.fixture
def web(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An empty package folder, for a build backend that would look at this checkout's."""
    monkeypatch.syspath_prepend(str(PROJECT))
    import build_backend

    monkeypatch.setattr(build_backend, "PACKAGE", tmp_path)
    return tmp_path


def _add_server(web: Path) -> None:
    server = web / ".output" / "server" / "index.mjs"
    server.parent.mkdir(parents=True)
    server.touch()


def test_only_a_wheel_without_a_server_asks_for_node(
    web: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import build_backend

    monkeypatch.setattr(
        build_backend.build_meta, "get_requires_for_build_wheel", lambda _settings: ["wheel"]
    )
    assert build_backend.get_requires_for_build_wheel() == ["wheel", build_backend.NODE]
    _add_server(web)
    assert build_backend.get_requires_for_build_wheel() == ["wheel"]


@pytest.mark.parametrize(
    "editable,has_server,built", [(False, False, 1), (False, True, 0), (True, False, 0)]
)
def test_the_server_is_built_only_when_a_wheel_lacks_it(
    web: Path,
    monkeypatch: pytest.MonkeyPatch,
    editable: bool,
    has_server: bool,
    built: int,
) -> None:
    if has_server:
        _add_server(web)
    commands: dict[str, type[build_py]] = {}
    monkeypatch.setattr(setuptools, "setup", lambda **options: commands.update(options["cmdclass"]))
    monkeypatch.setattr(build_py, "run", lambda _self: None)
    module = runpy.run_path(str(PROJECT / "setup.py"))
    calls: list[Path] = []
    command = commands["build_py"]
    monkeypatch.setitem(command.run.__globals__, "build_server", calls.append)
    build = command(setuptools.Distribution())
    build.build_lib, build.editable_mode = "lib", editable
    build.run()
    assert calls == [Path("lib/phlo_observatory/.output")] * built
    assert module["PACKAGE"] == web
