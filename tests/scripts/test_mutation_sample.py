"""The planted-bug sample: which bugs it plants, which tests judge them and how it scores."""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "mutation_sample", Path(__file__).resolve().parents[2] / "scripts/mutation_sample.py"
)
assert SPEC and SPEC.loader
sample = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = sample
SPEC.loader.exec_module(sample)


@pytest.mark.parametrize(
    ("line", "bugs"),
    [
        ("return a < b", {"return a <= b", "return None"}),
        ("return a and b", {"return a or b", "return None"}),
        ("return not a", {"return a", "return None"}),
        ("return a - 1", {"return a + 1", "return a - 2", "return None"}),
        ("if a: b()", {"if False: b()", "if a: pass"}),
        ("raise KeyError(a)", {"pass"}),
        ("a.append(b)", {"pass"}),
        ("c = {'é': True}", {"c = {'é': False}"}),
        ("logger.info('done', count=1)", set()),
        ("return None", set()),
        ("return (a) == (b)", {"return None"}),
        ("return f'{a + 1}'", {"return None"}),
    ],
)
def test_one_line_gets_these_bugs(line: str, bugs: set[str]) -> None:
    source = f"def f(a, b=1):\n    '''Say 1.'''\n    {line}\n"

    planted = {
        sample.apply(source, mutant).splitlines()[2].strip()
        for mutant in sample.mutants_of("src/x.py", source)
    }

    assert planted == bugs


def test_only_the_code_inside_functions_gets_bugs() -> None:
    source = "LIMIT = 3\nclass A:\n    size: int = 4\n    def f(self, n=5):\n        return 6\n"

    assert {mutant.was for mutant in sample.mutants_of("src/x.py", source)} == {"6"}


def test_a_bug_is_judged_by_one_quick_test_of_each_file_first() -> None:
    times = {"a::slow": 80.0, "a::quick": 1.0, "b::long": 30.0, "c::huge": 500.0}
    tests = {"a.py::slow", "a.py::quick", "b.py::long", "c.py::huge"}

    assert sample.tests_within(tests, times, 90) == ["a.py::quick", "b.py::long"]
    assert sample.tests_within({"c.py::huge"}, times, 90) == ["c.py::huge"]


def test_tests_that_fail_without_a_bug_judge_nothing(tmp_path: Path) -> None:
    junit = tmp_path / "junit.xml"
    junit.write_text(
        '<testsuites><testsuite><testcase classname="tests.test_a.TestB" name="test_c[x.py::1]">'
        '<failure/></testcase><testcase classname="tests.test_a" name="test_d" time="2.5"/>'
        "</testsuite></testsuites>"
    )

    assert sample.failed(junit) == {
        sample.junit_name("tests/test_a.py::TestB::test_c[x.py::1]"),
    }
    assert sample.durations(junit)[sample.junit_name("tests/test_a.py::test_d")] == 2.5


def _shard(path: Path, outcomes: list[str], *, unreached: int = 0) -> Path:
    bug = {"path": "src/phlo/a.py", "line": 3, "kind": "number", "was": "1", "text": "2"}
    path.write_text(
        json.dumps(
            {
                "reached": {"core": 90},
                "unreached": {"core": unreached},
                "results": [{**bug, "area": "core", "outcome": outcome} for outcome in outcomes],
            }
        )
    )
    return path


def test_the_score_counts_places_that_no_test_reaches_as_missed(tmp_path: Path) -> None:
    shards = [
        _shard(tmp_path / "0.json", ["caught"] * 5, unreached=10),
        _shard(tmp_path / "1.json", ["caught"] * 3 + ["missed"] * 2, unreached=10),
    ]

    text, enough = sample.report(shards, 72)

    assert "caught: 72%" in text
    assert "| core | 10 | 80% | 90% |" in text
    assert "### Missed (2)" in text
    assert "src/phlo/a.py:3 number: `1` -> `2`" in text
    assert enough
    assert not sample.report(shards, 73)[1]


def test_a_run_in_which_pytest_broke_proves_nothing(tmp_path: Path) -> None:
    assert not sample.report([_shard(tmp_path / "0.json", ["error"] * 3)], 0)[1]
    assert not sample.report([_shard(tmp_path / "1.json", ["caught"] * 9 + ["error"])], 0)[1]


def test_a_planted_bug_is_caught_or_missed_and_the_file_put_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The whole way: map the lines of a small project, plant every bug, score it."""
    import subprocess

    (tmp_path / "src/shop").mkdir(parents=True)
    module = tmp_path / "src/shop/price.py"
    source = "def total(price, count):\n    note = 'x' if count > 9 else 'y'\n"
    source += "    return price * count\n\n\ndef never():\n    return 1\n"
    module.write_text(source)
    (tmp_path / "test_price.py").write_text(
        "import sys\nsys.path.insert(0, 'src')\nfrom shop.price import total\n\n\n"
        "def test_total():\n    assert total(2, 3) == 6\n"
    )
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "--cov=src/shop",
            "--cov-context=test",
            "--cov-report=",
            "--junitxml=junit.xml",
            "test_price.py",
        ],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        env={"PATH": "", "COVERAGE_FILE": str(tmp_path / "map")},
    )
    monkeypatch.setattr(sample, "ROOT", tmp_path)
    # As on a machine so fast that every write falls in the second of the first one.
    first, write = module.stat().st_mtime, Path.write_text

    def write_in_that_second(self: Path, text: str) -> int:
        written = write(self, text)
        os.utime(self, (first, first))
        return written

    monkeypatch.setattr(Path, "write_text", write_in_that_second)

    output = tmp_path / "out.json"
    arguments = ["plant", "--coverage", str(tmp_path / "map"), "--junit"]
    assert sample.main([*arguments, str(tmp_path / "junit.xml"), "--output", str(output)]) == 0

    written = json.loads(output.read_text())
    outcomes = {result["was"]: result["outcome"] for result in written["results"]}
    assert outcomes == {
        " > ": "missed",
        "9": "missed",
        "count > 9": "missed",
        " * ": "caught",
        "price * count": "caught",
    }
    assert written["reached"] == {"core": 5}
    assert written["unreached"] == {"core": 2}
    assert module.read_text() == source
    assert not (tmp_path / ".mutation-tests").exists()


@pytest.mark.parametrize(
    ("body", "outcome"),
    [
        ("def test_it(): pass", "missed"),
        ("def test_it(): assert False", "caught"),
        ("raise AttributeError('gone')\ndef test_it(): pass", "caught"),
        ("def test_other(): pass", "error"),
    ],
)
def test_a_bug_counts_as_caught_when_a_test_fails_or_no_longer_imports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, body: str, outcome: str
) -> None:
    (tmp_path / "test_one.py").write_text(body)
    (tmp_path / "pytest.ini").write_text("[pytest]\n")
    monkeypatch.setattr(sample, "ROOT", tmp_path)
    assert sample.run_tests(["test_one.py::test_it"]) == outcome
