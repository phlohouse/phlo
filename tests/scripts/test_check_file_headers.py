"""The file header check stops a docstring that would break the docs site."""

import importlib.util
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "check_file_headers", Path(__file__).resolve().parents[2] / "scripts/check_file_headers.py"
)
check_file_headers = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check_file_headers)


@pytest.mark.parametrize(
    ("docstring", "code"),
    [
        ("``phlo backfill`` for orchestrators.", 1),
        ("``phlo backfill``: for orchestrators.", 0),
        ("Run ``phlo backfill``.", 0),
        ("Key a text.\n\n    key = <hash of body>", 1),
        ("Key a text.\n\nThe key is ``<hash of body>``.", 0),
    ],
)
def test_a_module_docstring_has_to_work_as_a_page_description(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, docstring: str, code: int
) -> None:
    monkeypatch.chdir(tmp_path)
    module = Path("src/phlo/new.py")
    module.parent.mkdir(parents=True)
    module.write_text(f'"""{docstring}"""\n')
    assert check_file_headers.main([str(module)]) == code
