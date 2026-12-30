"""Moving data out of a container onto its volume, when Docker or Podman refuses a step."""

from __future__ import annotations

import io
import subprocess
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest

from phlo.infrastructure import container_backend
from phlo.upgrade import engine
from phlo.upgrade.engine import CommandResult, ComposeStack, UpgradeError
from phlo.upgrade.migrations import DataAdoption

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

REFUSED = CommandResult(1, "", "no space left")
ADOPTION = DataAdoption(
    id="catalog.data",
    service="catalog-db",
    path="/var/lib/catalog",
    volume="catalog-data",
    description="the catalogue",
)


class Tool:
    """The command line: what was run on it, and what it answers."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.ran: list[list[str]] = []
        self.answers: dict[str, CommandResult] = {}

    def __call__(
        self, argv: Sequence[str], *, cwd: Path, timeout: float | None = None
    ) -> CommandResult:
        assert cwd == self.root
        self.ran.append(list(argv))
        said = " ".join(argv)
        return next(
            (answer for start, answer in self.answers.items() if start in said),
            CommandResult(0, "ok", ""),
        )


@pytest.fixture
def tool(tmp_path: Path) -> Tool:
    (tmp_path / "phlo.yaml").write_text("format_version: 2\nname: lake\n")
    return Tool(tmp_path)


@pytest.fixture
def stack(tool: Tool, monkeypatch: pytest.MonkeyPatch) -> ComposeStack:
    monkeypatch.setattr(
        container_backend,
        "select_project_container_backend",
        lambda: SimpleNamespace(name="podman"),
    )
    return ComposeStack(tool.root, tool)


@pytest.fixture
def adopted(stack: ComposeStack, tool: Tool) -> ComposeStack:
    """A stack whose catalogue still keeps its data inside its container."""
    tool.answers = {
        "volume inspect": CommandResult(1, "", "no such volume"),
        "service=catalog-db": CommandResult(0, "lake-db-1\n", ""),
        "service=postgres": CommandResult(0, "", ""),
        ".Config.Image": CommandResult(0, "catalog:1\n", ""),
    }
    return stack


@pytest.mark.parametrize(
    ("step", "said"),
    [
        ("service=catalog-db", "could not list catalog-db containers"),
        (".Config.Image", "could not inspect lake-db-1"),
        ("podman stop", "could not stop lake-db-1"),
        ("volume create", "could not create volume lake_catalog-data"),
    ],
)
def test_data_is_not_copied_after_a_step_that_failed(
    adopted: ComposeStack, tool: Tool, monkeypatch: pytest.MonkeyPatch, step: str, said: str
) -> None:
    def copy(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("copied")

    monkeypatch.setattr(engine.subprocess, "Popen", copy)
    tool.answers[step] = REFUSED
    with pytest.raises(UpgradeError, match=f"{said}:\nno space left"):
        adopted.adopt(ADOPTION)
    assert not any(command[1:3] == ["volume", "rm"] for command in tool.ran)


@pytest.mark.parametrize(
    ("source", "target", "said"),
    [((1, b"no such path"), (0, b""), "no such path"), ((0, b""), (2, b"disk full"), "disk full")],
)
def test_a_copy_that_failed_on_either_side_leaves_no_volume(
    adopted: ComposeStack,
    tool: Tool,
    monkeypatch: pytest.MonkeyPatch,
    source: tuple[int, bytes],
    target: tuple[int, bytes],
    said: str,
) -> None:
    process = SimpleNamespace(
        stdout=io.BytesIO(b""),
        stderr=io.BytesIO(source[1]),
        wait=lambda timeout=None: source[0],
        poll=lambda: source[0],
    )
    monkeypatch.setattr(engine.subprocess, "Popen", lambda *_a, **_k: process)
    monkeypatch.setattr(
        engine.subprocess,
        "run",
        lambda argv, **_k: subprocess.CompletedProcess(argv, target[0], b"", target[1]),
    )
    with pytest.raises(UpgradeError, match=f"could not move the catalogue onto.*\n{said}"):
        adopted.adopt(ADOPTION)
    assert tool.ran[-2:] == [
        ["podman", "rm", "--force", "lake-adopt-catalog-data"],
        ["podman", "volume", "rm", "lake_catalog-data"],
    ]
