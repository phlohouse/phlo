"""Removal notices must name a release, and public exports must be reproducible."""

import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.core_regression
ROOT = Path(__file__).resolve().parents[2]


def test_deprecation_notice_source_audit_names_a_removal_release() -> None:
    """Audit optional-package notice coverage separately from runtime warning tests."""
    paths = [*ROOT.joinpath("src/phlo").rglob("*.py")]
    for package in ROOT.joinpath("packages").iterdir():
        paths.extend(package.joinpath("src").rglob("*.py"))
    helper = ROOT / "src/phlo/deprecation.py"
    for path in paths:
        if path == helper:
            # The helper builds its message from the removal release it validates.
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        assignments = {
            target.id: node.value
            for node in ast.walk(tree)
            if isinstance(node, ast.Assign)
            for target in node.targets
            if isinstance(target, ast.Name)
        }
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            if not isinstance(node.func, ast.Attribute) or node.func.attr != "warn":
                continue
            if not any(
                isinstance(arg, ast.Name) and arg.id == "DeprecationWarning"
                for arg in [*node.args, *(kw.value for kw in node.keywords)]
            ):
                continue
            message = node.args[0]
            if isinstance(message, ast.Name):
                message = assignments[message.id]
            text = "".join(
                part.value
                for part in ast.walk(message)
                if isinstance(part, ast.Constant) and isinstance(part.value, str)
            )
            assert re.search(r"removed in \d+\.\d+\.\d+", text), f"{path}:{node.lineno}: {text}"
    # The 0.19.0 removals left no warning sites; guard against scanning nothing.
    assert len(paths) > 100, "The source audit must scan the package sources"


def test_all_is_a_sorted_tuple_across_hash_seeds() -> None:
    outputs = []
    for seed in ("1", "7", "123"):
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                "import json, phlo; assert isinstance(phlo.__all__, tuple); "
                "print(json.dumps(phlo.__all__))",
            ],
            env={**os.environ, "PYTHONHASHSEED": seed},
            check=True,
            capture_output=True,
            text=True,
        )
        outputs.append(json.loads(result.stdout))
    assert outputs[0] == outputs[1] == outputs[2]
    assert outputs[0] == sorted(set(outputs[0]))
    assert {"ingest", "quality", "transform"} <= set(outputs[0])


_HELPERS = {"warn_deprecated", "deprecated", "deprecated_option_callback"}


def _source_paths() -> list[Path]:
    paths = [*ROOT.joinpath("src/phlo").rglob("*.py")]
    for package in ROOT.joinpath("packages").iterdir():
        paths.extend(package.joinpath("src").rglob("*.py"))
    return paths


def _helper_calls(paths: list[Path]) -> list[tuple[Path, int, str, str]]:
    """Return (path, line, subject, removed_in) for each literal helper call in the sources."""
    calls = []
    for path in paths:
        if path.name == "deprecation.py" and path.parent.name == "phlo":
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            if name not in _HELPERS:
                continue
            keywords = {keyword.arg: keyword.value for keyword in node.keywords}
            subject, removed_in = node.args[0] if node.args else None, keywords.get("removed_in")
            assert isinstance(subject, ast.Constant) and isinstance(removed_in, ast.Constant), (
                f"{path}:{node.lineno}: name the deprecated subject and removal release literally"
            )
            calls.append((path, node.lineno, subject.value, removed_in.value))
    return calls


def test_every_deprecation_call_site_is_in_the_register() -> None:
    register = json.loads(
        ROOT.joinpath("registry/compatibility/register.json").read_text(encoding="utf-8")
    )
    deprecated = {
        entry["subject"]: entry["removed_in"]
        for entry in register["entries"]
        if entry["change"] == "deprecated"
    }
    paths = _source_paths()
    # 0.21.0 removed the last deprecated option; guard against scanning nothing instead.
    assert len(paths) > 100, "The audit must scan the package sources"
    calls = _helper_calls(paths)
    for path, line, subject, removed_in in calls:
        assert deprecated.get(subject) == removed_in, (
            f"{path}:{line}: {subject!r} (removed in {removed_in}) needs a matching "
            "deprecated entry in registry/compatibility/register.json"
        )


def test_the_call_site_audit_recognises_each_helper(tmp_path: Path) -> None:
    source = tmp_path / "module.py"
    source.write_text(
        "\n".join(
            f'{helper}("subject {helper}", removed_in="9.9.9")' for helper in sorted(_HELPERS)
        ),
        encoding="utf-8",
    )
    found = {subject for _, _, subject, _ in _helper_calls([source])}
    assert found == {f"subject {helper}" for helper in _HELPERS}
