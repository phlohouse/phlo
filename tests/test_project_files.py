"""Which files of a project pages may read, and which they never name."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from phlo import project_files
from phlo.project_files import ProjectFileRefused

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def root(tmp_path: Path) -> Path:
    for path, text in {
        "phlo.yaml": "name: shop\n",
        "domains/shop.py": "import phlo\n",
        "source/payments/2026-12-20.csv": "id\n1\n",
        ".env": "PASSWORD=x\n",
        ".phlo/secrets/.env": "PASSWORD=x\n",
        "domains/secrets.py": "PASSWORD = 'x'\n",
        "keys/server.pem": "x\n",
        "__pycache__/shop.py": "x\n",
    }.items():
        file = tmp_path / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)
    (tmp_path / "outside").symlink_to("/etc")
    return tmp_path


def test_the_nearest_files_come_first_and_secrets_not_at_all(root: Path) -> None:
    found = [one.path for one in project_files.list_folder(root)]
    assert found == [
        "domains",
        "keys",
        "phlo.yaml",
        "source",
        "domains/shop.py",
        "source/payments",
        "source/payments/2026-12-20.csv",
    ]
    assert [one.path for one in project_files.list_folder(root, "source/", most=1)] == [
        "source/payments"
    ]


@pytest.mark.parametrize(
    "path",
    [
        ".env",
        ".phlo/secrets/.env",
        "domains/secrets.py",
        "keys/server.pem",
        "../shop.py",
        "/etc/hostname",
        "domains/../.env",
        "outside/hostname",
        "nothing.py",
        "domains",
        "a\\b.py",
    ],
)
def test_what_a_page_may_not_open(root: Path, path: str) -> None:
    with pytest.raises(ProjectFileRefused):
        project_files.read_text(root, path)


def test_only_text_of_a_sensible_size_opens(root: Path) -> None:
    assert project_files.read_text(root, "./domains/shop.py") == "import phlo\n"
    assert project_files.read_if_there(root, "domains/new.py") is None
    (root / "long.csv").write_text("x" * (project_files.MAX_TEXT_BYTES + 1))
    (root / "shop.db").write_bytes(b"\xff\x00\xfe")
    for path, why in (("long.csv", "larger than"), ("shop.db", "not a text file")):
        with pytest.raises(ProjectFileRefused, match=why):
            project_files.read_text(root, path)


def test_code_is_told_from_data() -> None:
    assert [
        path
        for path in ("a.py", "models/b.SQL", "Dockerfile", "source/c.csv", "shop.db", "d")
        if project_files.is_code(path)
    ] == ["a.py", "models/b.SQL", "Dockerfile"]
