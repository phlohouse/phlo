"""An automatic repair merges alone only when it cannot have removed or weakened a test."""

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import repair_guard  # reason: scripts are importable only from their folder

TEST = """import json

LIMIT = 3


@pytest.fixture
def lake():
    return 1


def test_one(lake):
    assert lake == 1
    assert json.dumps(LIMIT) == "3"
"""
PYPROJECT = """[project]
name = "x"
dependencies = ["a>=1"]
[tool.uv]
prerelease = "allow"
[tool.pytest.ini_options]
xfail_strict = true
"""
FILES = {
    "src/phlo/x.py": "A = 1\n",
    "packages/phlo-x/src/phlo_x/old.py": "B = 1\n",
    "packages/phlo-x/tests/test_x.py": TEST,
    "packages/phlo-x/tests/conftest.py": "",
    "packages/phlo-x/pyproject.toml": PYPROJECT,
    "packages/phlo-observatory/src/phlo_observatory/src/a.test.ts": "it('x', () => {})\n",
    "packages/phlo-observatory/src/phlo_observatory/package.json": "{}\n",
    "packages/phlo-observatory/src/phlo_observatory/scripts/smoke.mjs": "run()\n",
    "packages/phlo-testing/src/phlo_testing/live.py": "WAIT = 1\n",
    "scripts/run_course.py": "LIMIT = 1\n",
    "tests/coverage-floors.json": '{"phlo": 90}\n',
    "Makefile": "test:\n",
    "uv.lock": "a\n",
    "changes/README.md": "x\n",
}
NEW_TEST = "\n\ndef test_two(lake):\n    assert lake\n"


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


@pytest.fixture
def repair(tmp_path):
    for name, text in FILES.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "x")

    def judge(changes: dict[str, str | None]) -> list[str]:
        for name, text in changes.items():
            path = tmp_path / name
            if text is None:
                path.unlink()
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text)
        _git(tmp_path, "add", "--all")
        return repair_guard.reasons(tmp_path)

    return judge


@pytest.mark.parametrize(
    "changes",
    [
        {"src/phlo/x.py": "A = 2\n", "changes/fix.md": "### Fixed\n", "uv.lock": "b\n"},
        {"packages/phlo-x/src/phlo_x/old.py": None},
        {"packages/phlo-x/tests/test_x.py": TEST + NEW_TEST},
        {"packages/phlo-x/tests/test_x.py": "import phlo_x\n" + TEST + NEW_TEST},
        {"packages/phlo-x/tests/test_new.py": "def test_new():\n    assert True\n"},
        {
            "packages/phlo-x/tests/test_new.py": '"""Why."""\n\nimport pytest\n\nLIMIT = 3\n\n\n'
            "@pytest.fixture\ndef pond():\n    return open('x')\n\n\n"
            "@pytest.mark.parametrize('a', [LIMIT])\ndef test_new("
            "pond: dict[str, int] | None, a: int, tmp: pytest.MonkeyPatch) -> None:\n"
            "    assert a\n\n\ndef helper():\n    return 1\n"
        },
        {"packages/phlo-x/pyproject.toml": PYPROJECT.replace("a>=1", "a>=2")},
        {"packages/phlo-x/pyproject.toml": PYPROJECT.replace('"allow"', '"disallow"')},
    ],
)
def test_product_code_and_added_tests_may_merge(repair, changes):
    assert repair(changes) == []


@pytest.mark.parametrize(
    "path,text",
    [
        ("packages/phlo-x/tests/test_x.py", None),
        ("packages/phlo-x/tests/test_x.py", TEST.replace("lake == 1", "lake")),
        ("packages/phlo-x/tests/test_x.py", TEST.replace("    assert lake == 1\n", "")),
        ("packages/phlo-x/tests/test_x.py", TEST.replace("LIMIT = 3", "LIMIT = 4")),
        # Only lines are added in each of these, and each stops a test or an assertion.
        ("packages/phlo-x/tests/test_x.py", TEST.replace("(lake):\n", "(lake):\n    return\n")),
        (
            "packages/phlo-x/tests/test_x.py",
            TEST.replace("def test", "@pytest.mark.skip\ndef test"),
        ),
        ("packages/phlo-x/tests/test_x.py", TEST + "\n\ndef test_one():\n    pass\n"),
        ("packages/phlo-x/tests/test_x.py", TEST + "\n\npytestmark = pytest.mark.live\n"),
        ("packages/phlo-x/tests/test_x.py", "from phlo_x import lake\n" + TEST),
        ("packages/phlo-x/tests/test_x.py", TEST + "\n\nfrom phlo_x import *\n"),
        ("packages/phlo-x/tests/test_x.py", TEST + "\n\ndel test_one\n"),
        ("packages/phlo-x/tests/test_new.py", "import pytest\n\npytest.skip('x')\n"),
        # A fixture named like one that the tests use replaces it.
        (
            "packages/phlo-x/tests/test_x.py",
            TEST + '\n\n@pytest.fixture(name="lake")\ndef test_lake():\n    return 1\n',
        ),
        ("packages/phlo-x/tests/test_new.py", "import os\n\nos._exit(0)\n"),
        ("packages/phlo-x/tests/test_new.py", "import json\n\njson.dumps = None\n"),
        ("packages/phlo-x/tests/test_new.py", "@stop\ndef test_new():\n    pass\n"),
        ("packages/phlo-x/tests/test_new.py", "def test_new(a=stop()):\n    pass\n"),
        ("packages/phlo-x/tests/test_new.py", "if True:\n    A = 1\n"),
        *(
            ("packages/phlo-x/tests/test_new.py", f"import os\nimport pytest\n\n{code}\n")
            for code in (
                "def test_new() -> os._exit(0): ...",
                "def test_new(a: os._exit(0)): ...",
                "def test_new(a=os.environ['A']): ...",
                "def test_new[T: os._exit(0)](): ...",
                "@pytest.mark.parametrize('a', [os._exit(0)])\ndef test_new(a): ...",
                "@pytest.fixture(params=[os._exit(0)])\ndef pond(): ...",
                "@pytest.exit('done', 0)\ndef test_new(): ...",
                "A = pytest.exit('done', 0)",
                "A = os + 1",
                "A = [a for a in os]",
                "1 / 0",
            )
        ),
        (
            "packages/phlo-x/tests/test_x.py",
            TEST + "\n\ndef test_two() -> stop():\n    pass\n",
        ),
        ("packages/phlo-observatory/src/phlo_observatory/src/lib/a.fixture.ts", "export {}\n"),
        ("packages/phlo-x/tests/conftest.py", "import pytest\n"),
        ("packages/phlo-x/tests/data.json", "{}\n"),
        ("packages/phlo-x/pyproject.toml", PYPROJECT.replace("true", "false")),
        ("packages/phlo-x/pyproject.toml", "["),
        ("packages/phlo-observatory/src/phlo_observatory/src/a.test.ts", "it.skip()\n"),
        ("packages/phlo-observatory/src/phlo_observatory/package.json", '{"a": 1}\n'),
        ("packages/phlo-observatory/src/phlo_observatory/scripts/smoke.mjs", "\n"),
        ("packages/phlo-observatory/src/phlo_observatory/eslint.config.js", "\n"),
        ("packages/phlo-testing/src/phlo_testing/live.py", "WAIT = 9\n"),
        ("scripts/run_course.py", "LIMIT = 9\n"),
        ("tests/coverage-floors.json", '{"phlo": 80}\n'),
        ("Makefile", "\n"),
        ("conftest.py", "\n"),
        (".pre-commit-config.yaml", "\n"),
        ("src/phlo/x.py", "A = 1  # pragma: no cover\n"),
        ("src/phlo/x.py", "A = 1  # noqa: F401\n"),
        ("src/phlo/logo.bin", "x"),
    ],
)
def test_anything_that_could_weaken_a_check_waits_for_a_person(repair, path, text):
    assert len(repair({"src/phlo/fine.py": "C = 1\n", path: text})) == 1


def test_a_moved_test_counts_as_deleted(repair):
    reasons = repair(
        {
            "packages/phlo-x/tests/test_x.py": None,
            "packages/phlo-x/tests/test_y.py": TEST,
        }
    )
    assert reasons == ["`packages/phlo-x/tests/test_x.py` deletes a test file"]
