#!/usr/bin/env python3
"""Plant one-line bugs across phlo and report how many the tests catch.

``mutation.yml`` proves a few modules that must have no gap. This asks a wider question:
of bugs planted at random anywhere in phlo, what share does the suite notice?

It needs a coverage file that says which test ran each line::

    COVERAGE_FILE=/tmp/map python -m pytest -n 4 -m "not integration" \\
        --cov=phlo --cov-context=test --cov-report= --junitxml=/tmp/map.xml
    python scripts/mutation_sample.py plant --coverage /tmp/map --junit /tmp/map.xml --count 100
    python scripts/mutation_sample.py report mutation-sample.json

Every planted bug changes a file of this checkout for as long as its tests run, so use a
checkout that nothing else is using. The file is put back afterwards.
"""

from __future__ import annotations

import argparse
import ast
import json
import math
import os
import random
import signal
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass
from functools import cache
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
#: A bug counts as missed once tests worth this many seconds have passed.
TEST_BUDGET_SECONDS = 90.0
#: Added to the budget for starting pytest and for tests that a bug makes slower.
STARTUP_SECONDS = 90.0

COMPARE = {
    ast.Eq: "!=",
    ast.NotEq: "==",
    ast.Lt: "<=",
    ast.LtE: "<",
    ast.Gt: ">=",
    ast.GtE: ">",
    ast.Is: "is not",
    ast.IsNot: "is",
    ast.In: "not in",
    ast.NotIn: "in",
}
ARITHMETIC = {ast.Add: "-", ast.Sub: "+", ast.Mult: "/", ast.Div: "*", ast.FloorDiv: "*"}
#: Calls whose removal or arguments change only what is written to a log.
LOG_METHODS = {"debug", "info", "warning", "error", "exception", "critical", "log"}


@dataclass(frozen=True)
class Mutant:
    """One planted bug: replace ``source[start:end]`` of a file by ``text``."""

    path: str
    line: int
    kind: str
    start: int
    end: int
    text: str
    was: str


def _is_log_call(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in LOG_METHODS
        and "log" in ast.unparse(node.func.value).lower()
    )


def _in_functions(tree: ast.Module) -> Iterator[ast.AST]:
    """Walk statements of function bodies, without annotations, defaults or log calls."""

    def walk(node: ast.AST) -> Iterator[ast.AST]:
        # What only a log or a message shows is not looked at.
        if _is_log_call(node) or isinstance(node, ast.JoinedStr):
            return
        yield node
        for name, value in ast.iter_fields(node):
            if name in {"annotation", "returns", "decorator_list", "args"} and not isinstance(
                node, ast.Call
            ):
                continue
            for child in value if isinstance(value, list) else [value]:
                if isinstance(child, ast.AST):
                    yield from walk(child)

    def functions(node: ast.AST) -> Iterator[ast.AST]:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
                for statement in child.body:
                    yield from walk(statement)
            else:
                yield from functions(child)

    yield from functions(tree)


def _is_text(node: ast.AST) -> bool:
    return isinstance(node, ast.JoinedStr) or (
        isinstance(node, ast.Constant) and isinstance(node.value, str)
    )


class _Planter:
    """Collect the bugs that can be planted in one file."""

    def __init__(self, path: str, source: str) -> None:
        self.path = path
        self.data = source.encode()
        self.found: dict[tuple[int, int, str], Mutant] = {}
        self._starts = [0]
        for line in self.data.splitlines(keepends=True):
            self._starts.append(self._starts[-1] + len(line))

    def span(self, node: ast.AST) -> tuple[int, int]:
        """Return where a node begins and ends in the file."""
        return (
            self._starts[node.lineno - 1] + node.col_offset,
            self._starts[node.end_lineno - 1] + node.end_col_offset,
        )

    def add(self, node: ast.AST, kind: str, start: int, end: int, text: str) -> None:
        """Keep one bug, unless it changes nothing."""
        was = self.data[start:end].decode()
        if was.strip() != text.strip():
            self.found.setdefault(
                (start, end, text), Mutant(self.path, node.lineno, kind, start, end, text, was)
            )

    def between(self, left: ast.AST, right: ast.AST) -> tuple[int, int, str]:
        """Return the place and text between two operands."""
        start, end = self.span(left)[1], self.span(right)[0]
        return start, end, self.data[start:end].decode()

    def compare(self, node: ast.Compare) -> None:
        """Turn a comparison round."""
        if len(node.ops) != 1 or type(node.ops[0]) not in COMPARE:
            return
        start, end, text = self.between(node.left, node.comparators[0])
        # A bracket or comment in between belongs to an operand.
        if not set(text) & set("()#\n"):
            self.add(node, "comparison", start, end, f" {COMPARE[type(node.ops[0])]} ")

    def bool_op(self, node: ast.BoolOp) -> None:
        """Swap the first ``and`` for ``or``, or the other way round."""
        start, end, text = self.between(node.values[0], node.values[1])
        old, new = ("and", "or") if isinstance(node.op, ast.And) else ("or", "and")
        if text.count(old) == 1 and "#" not in text:
            self.add(node, "and/or", start, end, text.replace(old, new))

    def unary_op(self, node: ast.UnaryOp) -> None:
        """Remove a ``not``."""
        start, end = self.span(node)[0], self.span(node.operand)[0]
        if isinstance(node.op, ast.Not) and self.data[start:end].strip() == b"not":
            self.add(node, "not removed", start, end, "")

    def bin_op(self, node: ast.BinOp) -> None:
        """Swap plus for minus and the like, but not where text is joined."""
        if type(node.op) not in ARITHMETIC or _is_text(node.left) or _is_text(node.right):
            return
        start, end, text = self.between(node.left, node.right)
        if not set(text) & set("()#\n"):
            self.add(node, "arithmetic", start, end, f" {ARITHMETIC[type(node.op)]} ")

    def constant(self, node: ast.Constant) -> None:
        """Turn a truth value round, or add one to a number."""
        if isinstance(node.value, bool):
            self.add(node, "true/false", *self.span(node), str(not node.value))
        elif type(node.value) is int:
            self.add(node, "number", *self.span(node), str(node.value + 1))

    def condition(self, node: ast.If | ast.IfExp) -> None:
        """Make a condition never true."""
        if not isinstance(node.test, ast.Constant):
            self.add(node, "condition always false", *self.span(node.test), "False")

    def returned(self, node: ast.Return) -> None:
        """Return nothing."""
        if node.value is not None:
            self.add(node, "returns nothing", *self.span(node.value), "None")

    def expression(self, node: ast.Expr) -> None:
        """Leave out a call made only for what it does."""
        if isinstance(node.value, ast.Call | ast.Await) and not _is_log_call(node.value):
            self.add(node, "call removed", *self.span(node), "pass")

    def raised(self, node: ast.Raise) -> None:
        """Go on where an error should stop."""
        if node.exc is not None:
            self.add(node, "error not raised", *self.span(node), "pass")

    def loop_control(self, node: ast.Break | ast.Continue) -> None:
        """Leave out a ``break`` or ``continue``."""
        self.add(node, "loop control", *self.span(node), "pass")


_PLANT: dict[type[ast.AST], Callable[[_Planter, Any], None]] = {
    ast.Compare: _Planter.compare,
    ast.BoolOp: _Planter.bool_op,
    ast.UnaryOp: _Planter.unary_op,
    ast.BinOp: _Planter.bin_op,
    ast.Constant: _Planter.constant,
    ast.If: _Planter.condition,
    ast.IfExp: _Planter.condition,
    ast.Return: _Planter.returned,
    ast.Expr: _Planter.expression,
    ast.Raise: _Planter.raised,
    ast.Break: _Planter.loop_control,
    ast.Continue: _Planter.loop_control,
}


def compiles(source: str) -> bool:
    """Say whether the source is still valid Python."""
    try:
        compile(source, "planted", "exec")
    except (SyntaxError, ValueError):
        return False
    return True


def mutants_of(path: str, source: str) -> list[Mutant]:
    """Return every bug that can be planted in the functions of one file."""
    planter = _Planter(path, source)
    for node in _in_functions(ast.parse(source)):
        if plant := _PLANT.get(type(node)):
            plant(planter, node)
    return list(planter.found.values())


def apply(source: str, mutant: Mutant) -> str:
    """Return the source with the bug in it."""
    data = source.encode()
    return (data[: mutant.start] + mutant.text.encode() + data[mutant.end :]).decode()


def area_of(path: str) -> str:
    """Name the package that a file belongs to, or ``core``."""
    parts = Path(path).parts
    return parts[1] if parts[0] == "packages" else "core"


def durations(junit: Path | None) -> dict[str, float]:
    """Return seconds by ``module::test`` from a JUnit report."""
    if junit is None:
        return {}
    return {
        f"{case.get('classname')}::{case.get('name')}": float(case.get("time") or 0)
        for case in ET.parse(junit).getroot().iter("testcase")
    }


def failed(junit: Path | None) -> set[str]:
    """Return the tests that already fail without a bug, which therefore prove nothing."""
    if junit is None:
        return set()
    return {
        f"{case.get('classname')}::{case.get('name')}"
        for case in ET.parse(junit).getroot().iter("testcase")
        if case.find("failure") is not None or case.find("error") is not None
    }


def junit_name(test: str) -> str:
    """Return the name that a JUnit report gives to a pytest id."""
    path, _, rest = test.partition("::")
    *classes, name = rest.split("[", 1)[0].split("::")
    if "[" in rest:
        name += "[" + rest.split("[", 1)[1]
    module = ".".join([path.removesuffix(".py").replace("/", "."), *classes])
    return f"{module}::{name}"


def tests_within(tests: set[str], times: dict[str, float], budget: float) -> list[str]:
    """Take one test of each file first, then the quickest, for as long as the budget lasts."""
    by_file: dict[str, list[tuple[float, str]]] = defaultdict(list)
    for test in tests:
        by_file[test.partition("::")[0]].append((times.get(junit_name(test), 1.0), test))
    ranked = sorted(
        (rank, cost, test)
        for group in by_file.values()
        for rank, (cost, test) in enumerate(sorted(group))
    )
    chosen, spent = [], 0.0
    for _, cost, test in ranked:
        if chosen and spent + cost > budget:
            continue
        chosen.append(test)
        spent += cost
    return chosen


def run_tests(tests: list[str]) -> str:
    """Return ``caught``, ``missed`` or ``error`` for the tests on the changed file."""
    listing = ROOT / ".mutation-tests"
    listing.write_text("\n".join(tests))
    command = [
        sys.executable,
        "-m",
        "pytest",
        "-x",
        "-q",
        "--no-header",
        "--tb=no",
        "-p",
        "no:cacheprovider",
        "-p",
        "no:randomly",
        "-m",
        "",
        f"@{listing}",
    ]
    process = subprocess.Popen(
        command,
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=True,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )
    try:
        output, _ = process.communicate(timeout=TEST_BUDGET_SECONDS + STARTUP_SECONDS)
    except subprocess.TimeoutExpired:
        return "caught"
    finally:
        end_group(process.pid)
        process.wait()
        listing.unlink(missing_ok=True)
    if process.returncode == 0:
        return "missed"
    # 1 is a failed test. After 2 and "no collectors" a module no longer imports.
    # Anything else says nothing.
    if process.returncode in {1, 2} or "found no collectors for" in output:
        return "caught"
    print(output[-2000:], file=sys.stderr)
    return "error"


def end_group(pid: int) -> None:
    """End what the tests left running."""
    try:
        os.killpg(pid, signal.SIGKILL)
    except ProcessLookupError:
        return


def candidates(
    coverage: Path, junit: Path | None, areas: list[str] | None
) -> tuple[list[tuple[Mutant, frozenset[str]]], Counter[str], Counter[str]]:
    """Return the bugs on tested lines with their tests, and how many lie on which lines.

    The two counts, by area, are of bugs that some test reaches and of bugs that none does.
    """
    from coverage import CoverageData

    data = CoverageData(str(coverage.resolve()))
    data.read()
    broken = failed(junit)
    name_in_junit = cache(junit_name)
    pool: list[tuple[Mutant, frozenset[str]]] = []
    reached: Counter[str] = Counter()
    unreached: Counter[str] = Counter()
    for file in sorted(data.measured_files()):
        path = Path(file).relative_to(ROOT).as_posix()
        if (areas and area_of(path) not in areas) or not Path(file).exists():
            continue
        if not path.startswith("src/") and "/src/" not in path:
            continue
        by_line = {
            line: frozenset(
                test
                for test in {context.rsplit("|", 1)[0] for context in contexts}
                if test and name_in_junit(test) not in broken
            )
            for line, contexts in data.contexts_by_lineno(file).items()
        }
        for mutant in mutants_of(path, Path(file).read_text()):
            if tests := by_line.get(mutant.line):
                reached[area_of(path)] += 1
                pool.append((mutant, tests))
            else:
                unreached[area_of(path)] += 1
    return pool, reached, unreached


def plant(args: argparse.Namespace) -> int:
    """Plant the bugs of one shard and write what became of each."""
    pool, reached, unreached = candidates(args.coverage, args.junit, args.area)
    # Every shard draws the same sample and takes its own part of it.
    random.Random(args.seed).shuffle(pool)
    chosen = pool[: args.count][args.shard :: args.shards]
    times = durations(args.junit)
    results = []
    for number, (mutant, tests) in enumerate(chosen, 1):
        file = ROOT / mutant.path
        source = file.read_text()
        planted = apply(source, mutant)
        if not compiles(planted):
            continue
        started = time.monotonic()
        later = file.stat().st_mtime + 2
        try:
            file.write_text(planted)
            # Python runs its compiled copy of the source while size and second are the same.
            os.utime(file, (later, later))
            outcome = run_tests(tests_within(tests, times, TEST_BUDGET_SECONDS))
        finally:
            file.write_text(source)
        seconds = round(time.monotonic() - started, 1)
        results.append(
            {**asdict(mutant), "area": area_of(mutant.path), "outcome": outcome, "seconds": seconds}
        )
        print(f"{number}/{len(chosen)} {outcome} {describe(results[-1])}", flush=True)
        args.output.write_text(
            json.dumps({"reached": reached, "unreached": unreached, "results": results}, indent=1)
        )
    return 0


def describe(result: dict[str, Any]) -> str:
    """Name one bug by its place and what it changes."""
    change = f"`{' '.join(result['was'].split())[:60]}` -> `{result['text'].strip() or 'nothing'}`"
    return f"{result['path']}:{result['line']} {result['kind']}: {change}"


def report(files: list[Path], floor: float) -> tuple[str, bool]:
    """Return the score of all shards as Markdown, and whether it reaches the floor.

    A bug on a line that no test runs is missed for certain, so the score is the share
    caught on tested lines times the share of bugs that lie on tested lines.
    """
    shards = [json.loads(file.read_text()) for file in files]
    results = [result for shard in shards for result in shard["results"]]
    judged = [result for result in results if result["outcome"] != "error"]
    if not judged:
        return "No planted bug was judged.", False
    reached, unreached = Counter(shards[0]["reached"]), Counter(shards[0]["unreached"])
    share = reached.total() / (reached.total() + unreached.total())
    caught = sum(result["outcome"] == "caught" for result in judged) / len(judged)
    score = 100 * caught * share
    error = 196 * share * math.sqrt(caught * (1 - caught) / len(judged))
    lines = [
        f"## Planted bugs caught: {score:.0f}% (±{error:.0f}, at least {floor:.0f} wanted)",
        "",
        f"{caught:.0%} of {len(judged)} bugs on tested lines were caught, and {share:.0%} of "
        "all places for a bug are on tested lines.",
        "",
        "| Area | Planted | Caught | Places on tested lines |",
        "| --- | --- | --- | --- |",
    ]
    for area in sorted(reached | unreached):
        here = [result["outcome"] == "caught" for result in judged if result["area"] == area]
        places = reached[area] / (reached[area] + unreached[area])
        rate = f"{sum(here) / len(here):.0%}" if here else "none planted"
        lines.append(f"| {area} | {len(here)} | {rate} | {places:.0%} |")
    missed = [describe(result) for result in judged if result["outcome"] == "missed"]
    lines += ["", f"### Missed ({len(missed)})", "", *(f"- {line}" for line in sorted(missed))]
    broken = len(results) - len(judged)
    if broken:
        lines += ["", f"{broken} could not be judged: pytest itself failed."]
    return "\n".join(lines) + "\n", score >= floor and broken <= len(results) / 20


def main(argv: list[str] | None = None) -> int:
    """Run the command that the arguments name."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    planting = commands.add_parser("plant", help="plant bugs and run the tests that reach them")
    planting.add_argument("--coverage", type=Path, required=True)
    planting.add_argument("--junit", type=Path)
    planting.add_argument("--count", type=int, default=100, help="bugs over all shards")
    planting.add_argument("--seed", type=int, default=0)
    planting.add_argument("--shard", type=int, default=0)
    planting.add_argument("--shards", type=int, default=1)
    planting.add_argument("--area", action="append", help="core or a package; all without it")
    planting.add_argument("--output", type=Path, default=Path("mutation-sample.json"))
    reporting = commands.add_parser("report", help="score the results of all shards")
    reporting.add_argument("results", type=Path, nargs="+")
    reporting.add_argument("--floor", type=float, default=0, help="fail below this percentage")
    args = parser.parse_args(argv)
    if args.command == "plant":
        return plant(args)
    text, enough = report(args.results, args.floor)
    print(text)
    return 0 if enough else 1


if __name__ == "__main__":
    sys.exit(main())
