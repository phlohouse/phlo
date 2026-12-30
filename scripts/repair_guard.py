"""Decide whether a repair of main may merge without a person.

A repair may never remove or weaken a test. Every test and check has to stay as it was, so
this allows only what it knows to be harmless, and names a reason for anything else:

- product code, documentation and release notes, without a comment that silences a check;
- lock files, and in ``pyproject.toml`` anything but the settings of tools;
- new Python test files that only define things, and in an existing one only new tests and
  imports.

It reads the staged change of a checkout, before the change is published.
"""

from __future__ import annotations

import ast
import re
import subprocess
import tomllib
from pathlib import Path, PurePosixPath

# Comments that make a check look away.
SILENCERS = re.compile(
    r"pragma: no cover|\bnoqa\b|type: ignore|ty: ignore|pyright: ignore|ts-ignore|ts-expect-error"
    r"|ts-nocheck|eslint-disable|prettier-ignore|\bnosec\b|nosemgrep|istanbul ignore|v8 ignore"
    r"|\bnolint\b|#!?\[allow",
    re.IGNORECASE,
)
# What can keep a test from running or from failing.
ESCAPES = re.compile(r"skip|xfail|flaky|rerun|autouse|pytestmark|pytest_plugins|collect_ignore")
CODE = frozenset(
    [
        ".py",
        ".ts",
        ".tsx",
        ".js",
        ".jsx",
        ".mjs",
        ".css",
        ".html",
        ".go",
        ".rs",
        ".sql",
        ".yaml",
        ".yml",
        ".json",
        ".toml",
        ".sh",
        ".ps1",
        ".jinja",
        ".j2",
        ".txt",
    ]
)
TEST_PARTS = frozenset({"test", "tests", "testing", "phlo-testing", "phlo_testing", "fixtures"})
TEST_FILE = re.compile(r"^(conftest.*|test_.*|.*_test)\.\w+$|\.(test|spec)\.\w+$|fixture|mock")
# Settings of checks that lie beside product code.
CHECK_SETTINGS = re.compile(
    r"^(package|tsconfig.*|knip)\.jsonc?$|\.config\.\w+$|^bunfig\.toml$|^\.|^(Makefile|pytest\.ini|tox\.ini|setup\.cfg)$"
)


def _git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=root, capture_output=True, check=True, text=True, errors="replace"
    ).stdout


def _tools(text: str) -> dict:
    """The settings of every tool but uv, whose sources and versions a repair may change."""
    tools = tomllib.loads(text).get("tool", {})
    return {name: value for name, value in tools.items() if name != "uv"}


def _plain(node: ast.AST, *, annotation: bool = False) -> bool:
    """Whether Python can evaluate this without running code that the file brings along."""
    if isinstance(node, ast.Constant | ast.Name | ast.expr_context):
        return True
    if isinstance(node, ast.Attribute | ast.Call):
        named = node.func if isinstance(node, ast.Call) else node
        if not re.fullmatch(r"pytest(\.\w+)+", ast.unparse(named)):
            return False
        if isinstance(node, ast.Attribute):
            return True
        if not re.match(r"pytest\.(param$|fixture$|mark\.)", ast.unparse(named)):
            return False
        values = [*node.args, *(keyword.value for keyword in node.keywords)]
        return all(_plain(value) for value in values)
    kinds = ast.Tuple | ast.List | ast.Set | ast.Dict
    if annotation:
        kinds |= ast.Subscript | ast.BinOp | ast.BitOr
    if isinstance(node, ast.UnaryOp):
        return isinstance(node.op, ast.USub) and isinstance(node.operand, ast.Constant)
    return isinstance(node, kinds) and all(
        _plain(child, annotation=annotation) for child in ast.iter_child_nodes(node)
    )


def _runs_code(node: ast.stmt) -> bool:
    """Whether a statement of a test file does more than import, name a constant or define.

    Pytest runs the rest while it collects, where it can stop or change the whole run.
    """
    if isinstance(node, ast.Import | ast.ImportFrom):
        return False
    if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
        if node.type_params:
            return True
        mark = r"pytest\.mark\." if node.name.startswith("test_") else r"pytest\.fixture\b"
        arguments = [part for part in ast.walk(node.args) if isinstance(part, ast.arg)]
        annotations = [node.returns, *(argument.annotation for argument in arguments)]
        return not (
            all(re.match(mark, ast.unparse(part)) and _plain(part) for part in node.decorator_list)
            and all(_plain(part) for part in (*node.args.defaults, *node.args.kw_defaults) if part)
            and all(_plain(part, annotation=True) for part in annotations if part)
        )
    if isinstance(node, ast.Assign):
        return not (all(isinstance(to, ast.Name) for to in node.targets) and _plain(node.value))
    # What is left to allow is the text at the top.
    return not (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant))


def unsafe(new: str) -> str | None:
    """Say what a new Python test file could do to other tests, if anything."""
    try:
        body = ast.parse(new).body
    except SyntaxError:
        return "cannot be read as Python"
    if ESCAPES.search(new):
        return "can skip its own tests"
    return "runs code while tests are collected" if any(map(_runs_code, body)) else None


def _bound(node: ast.stmt) -> list[str]:
    if isinstance(node, ast.Import | ast.ImportFrom):
        return [alias.asname or alias.name.split(".")[0] for alias in node.names]
    return [node.name] if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) else []


def weakened(old: str, new: str) -> str | None:
    """Say how a Python test file changed beyond gaining imports and tests, if it did."""
    try:
        before, after = ast.parse(old).body, ast.parse(new).body
    except SyntaxError:
        return "cannot be read as Python"
    kept = [ast.dump(node) for node in before]
    position = 0
    for node in after:
        if position < len(kept) and ast.dump(node) == kept[position]:
            position += 1
            continue
        names = _bound(node)
        is_test = (
            isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
            and node.name.startswith("test_")
            and not ESCAPES.search(ast.unparse(node))
            and not _runs_code(node)
        )
        if not names or not (is_test or isinstance(node, ast.Import | ast.ImportFrom)):
            return "changes something other than imports and new tests"
        # A second definition of a name replaces the first, and an import can hide a fixture.
        if "*" in names or any(re.search(rf"\b{re.escape(name)}\b", old) for name in names):
            return "gives a name that the file already uses a new meaning"
    return None if position == len(kept) else "removes or changes a test or what it uses"


def _reason(root: Path, status: str, path: str) -> str | None:
    pure = PurePosixPath(path)
    name, folders = pure.name, pure.parts[:-1]
    if status not in {"A", "M", "D"}:
        return "changes the kind of a file"
    if TEST_FILE.search(name) or TEST_PARTS & set(folders):
        if status == "D":
            return "deletes a test file"
        if not re.fullmatch(r"test_\w+\.py", name):
            return "changes what tests use"
        new = _git(root, "show", f":{path}")
        if status == "A":
            return unsafe(new)
        return weakened(_git(root, "show", f"HEAD:{path}"), new)
    if name == "pyproject.toml" and status == "M":
        try:
            same = _tools(_git(root, "show", f"HEAD:{path}")) == _tools(
                _git(root, "show", f":{path}")
            )
        except tomllib.TOMLDecodeError:
            return "cannot be read as TOML"
        return None if same else "changes the settings of a tool"
    if name in {"uv.lock", "package-lock.json"}:
        return None
    if folders[:1] in {("docs",), ("changes",)} and pure.suffix == ".md":
        return None
    product = folders[:1] == ("src",) or (
        folders[:1] == ("packages",) and folders[2:3] in {("src",), ("observatory_ui",)}
    )
    if not product or "scripts" in folders or CHECK_SETTINGS.search(name):
        return "is not product code, and may be part of a check"
    return None if pure.suffix in CODE else "is a kind of file that a person should see"


def reasons(root: Path) -> list[str]:
    """Return why a person has to look at the staged change; none means that it may merge."""
    fields = _git(root, "diff", "--cached", "--name-status", "--no-renames", "-z").split("\0")
    found = [
        f"`{path}` {reason}"
        for status, path in zip(fields[::2], fields[1::2], strict=False)
        if (reason := _reason(root, status, path))
    ]
    # In a test file such a comment hides nothing about phlo, and its tests were judged above.
    code = [path for path in fields[1::2] if not TEST_FILE.search(PurePosixPath(path).name)]
    diff = _git(root, "diff", "--cached", "--unified=0", "--no-ext-diff", "--", *code)
    added = [line for line in diff.splitlines() if line.startswith("+") and line[:4] != "+++ "]
    if code and any(SILENCERS.search(line) for line in added):
        found.append("a new comment silences a check")
    return found
