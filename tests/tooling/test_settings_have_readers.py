"""A setting that can be set but that nothing reads looks as if it worked."""

import ast
import importlib.util
import os
import re
from collections import defaultdict
from functools import cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "generate_reference_docs", ROOT / "scripts/generate_reference_docs.py"
)
assert SPEC is not None and SPEC.loader is not None
generator = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(generator)
_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_TEXT = {".cfg", ".conf", ".j2", ".js", ".json", ".properties", ".sh", ".sql", ".toml", ".ts"}
_TEXT |= {".tpl", ".tsx", ".xml", ".yaml", ".yml"}
_SKIPPED = {"node_modules", "dist", "__pycache__"}
# Known to do nothing. Remove a name here together with the variable itself.
_KNOWN_UNREAD = {
    "CLICKHOUSE_HTTPS_PORT",
    "CLICKHOUSE_MAX_MEMORY_USAGE",
    "CLICKHOUSE_MAX_SERVER_MEMORY_USAGE_RATIO",
    "CLICKHOUSE_TLS_CERT_FILE",
    "CLICKHOUSE_TLS_KEY_FILE",
}
_KEY = re.compile(r"\s*([A-Za-z_][A-Za-z0-9_]*):")


def _prose(tree: ast.AST) -> set[int]:
    """The strings that only tell people something: docstrings and descriptions."""
    texts = [node.value for node in ast.walk(tree) if isinstance(node, ast.Expr)]
    texts += [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.keyword) and node.arg == "description"
    ]
    return {id(text) for text in texts if isinstance(text, ast.Constant)}


@cache
def _readers() -> dict[str, set[tuple[str, int]]]:
    """Every name that the source reads, with the file and line.

    In Python that is an attribute that is read, or a word in a string. In
    other files it is any word, but not the key of `NAME: value`: that sets
    the variable.
    """
    found: dict[str, set[tuple[str, int]]] = defaultdict(set)
    for base in generator.roots(ROOT):
        for current, dirs, files in os.walk(base):
            dirs[:] = [name for name in dirs if name not in _SKIPPED]
            current_path = Path(current)
            for filename in files:
                path = current_path / filename
                name = str(path.relative_to(ROOT))
                if path.suffix == ".py":
                    tree = ast.parse(path.read_text())
                    skipped = _prose(tree)
                    for node in ast.walk(tree):
                        if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
                            found[node.attr].add((name, node.lineno))
                        elif (
                            isinstance(node, ast.Constant)
                            and isinstance(node.value, str)
                            and id(node) not in skipped
                        ):
                            for word in _WORD.findall(node.value):
                                found[word].add((name, node.lineno))
                elif path.suffix in _TEXT or path.name.startswith("Dockerfile"):
                    for number, line in enumerate(path.read_text().splitlines(), 1):
                        if line.lstrip().startswith("#"):
                            continue
                        key = _KEY.match(line)
                        if key and key[1] == "description":
                            continue
                        for word in _WORD.findall(line[key.end() :] if key else line):
                            found[word].add((name, number))
    return found


def _settings() -> list[tuple[str, str, tuple[int, int], set[str]]]:
    """Each settings field: its name, file, the lines of its class, and what to look for."""
    fields = []
    for path, class_name in generator.setting_candidates(ROOT):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ClassDef) and node.name == class_name:
                own = (node.lineno, node.end_lineno or node.lineno)
                for item in node.body:
                    if (
                        isinstance(item, ast.AnnAssign)
                        and isinstance(item.target, ast.Name)
                        and not item.target.id.startswith("_")
                    ):
                        name = item.target.id
                        aliases = set(re.findall(r"['\"]([A-Z][A-Z0-9_]+)['\"]", ast.unparse(item)))
                        fields.append(
                            (
                                f"{class_name}.{name}",
                                str(path.relative_to(ROOT)),
                                own,
                                {name, name.upper(), *aliases},
                            )
                        )
    return fields


@cache
def _attribute_reads(path: str) -> set[tuple[str, int]]:
    return {
        (node.attr, node.lineno)
        for node in ast.walk(ast.parse((ROOT / path).read_text()))
        if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load)
    }


def test_every_settings_field_has_a_reader() -> None:
    settings = _settings()
    assert len(settings) > 300

    unread = []
    for label, path, (first, last), names in settings:
        in_class = {
            line for name, line in _attribute_reads(path) if name in names and first <= line <= last
        }
        # In its own class a string only names the field, for a validator.
        elsewhere = {
            place
            for name in names
            for place in _readers()[name]
            if place[0] != path or not first <= place[1] <= last
        }
        if not in_class and not elsewhere:
            unread.append(label)

    assert unread == []


def test_every_variable_of_a_service_has_a_reader() -> None:
    read = _readers()
    unread = []
    for path in sorted(ROOT.glob("packages/*/src/*/*.yaml")):
        document = yaml.safe_load(path.read_text())
        declared = document.get("env_vars") if isinstance(document, dict) else None
        # A settings class has the field in lower case; the other test covers it.
        unread += [name for name in declared or {} if not (read[name] or read[name.lower()])]

    assert set(unread) - _KNOWN_UNREAD == set()
