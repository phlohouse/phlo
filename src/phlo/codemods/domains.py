"""Move a project from folders for each step to a folder for each domain.

An older project keeps its code by step, in ``workflows/ingestion/`` and ``workflows/schemas/``,
and its models, metrics and reports in folders of their own. :func:`plan` works out where each
file goes under ``domains/<domain>/`` (:mod:`phlo.project_layout`), and changes the imports,
paths, settings and commands that named the old places. It only reads. :func:`apply` writes.

A domain is told from the folder that a file is in, the ``group`` that its assets have and the
tables that it reads. What fits several domains goes in ``domains/shared/``. No table gets
another name.
"""

from __future__ import annotations

import ast
import os
import re
import shlex
from collections import Counter
from collections.abc import Generator, Iterable, Iterator, Mapping
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from difflib import unified_diff
from pathlib import Path, PurePosixPath

import yaml

from phlo.domains import names_a_stage
from phlo.exceptions import PhloConfigError
from phlo.project_layout import (
    CHECKS,
    DOMAINS,
    EXPORTS,
    INGEST,
    METRICS,
    REPORTS,
    SCHEMAS,
    SHARED,
    TRANSFORM,
    folder_name,
)
from phlo.yaml_edit import YamlNotEditable, put_deep
from phlo.yaml_reader import load_yaml

OLD = "workflows"

_SKIPPED = frozenset({"__pycache__", "node_modules", "site-packages", "dist", "build", "target"})
_TEXT = frozenset(
    [
        ".cfg",
        ".env",
        ".example",
        ".ini",
        ".ipynb",
        ".json",
        ".md",
        ".mdx",
        ".mmd",
        ".py",
        ".sh",
        ".sql",
        ".toml",
        ".txt",
        ".yaml",
        ".yml",
    ]
)
_TEXT_NAMES = frozenset(
    {"Dockerfile", "Justfile", "Makefile", "justfile", ".gitignore", ".dockerignore", ".sqlfluff"}
)
_LOCKS = frozenset({"uv.lock", "package-lock.json"})
_MAX_BYTES = 2 * 1024 * 1024
# The folders of the old layout that name a step, and the part of a domain each one became.
_STEPS: Mapping[str, str] = {
    "ingestion": INGEST,
    "ingest": INGEST,
    "sources": INGEST,
    "sql": INGEST,
    "quality": CHECKS,
    "checks": CHECKS,
    "publishing": EXPORTS,
    "exports": EXPORTS,
    "schedules": "schedules",
}
# The same inside a folder for one topic, as folders and as files.
_FOLDERS = {
    "dbt": f"{TRANSFORM}/dbt",
    "ingestion": INGEST,
    "models": TRANSFORM,
    "quality": CHECKS,
    "transforms": TRANSFORM,
}
_FILES = {"ingestion.py": f"{INGEST}.py", "quality.py": f"{CHECKS}.py"}
# phlo writes these itself, for files that people upload.
_WRITTEN_BY_PHLO = frozenset({"uploads", "files"})
_WORDS: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(pattern), new)
    for pattern, new in (
        (r"\bphlo workflow (create|check)\b", r"phlo pipeline \1"),
        (r"\bphlo materialize\b(?![-\w])", "phlo run"),
        (r"([\"']phlo[\"'],\s*[\"'])materialize([\"'])", r"\1run\2"),
        (r"([\"']phlo[\"'],\s*[\"'])workflow([\"'])", r"\1pipeline\2"),
        (rf"([\"']){OLD}\.\1", rf"\1{DOMAINS}.\1"),
        (rf"(WORKFLOWS_PATH[\"']?\s*[:=]\s*[\"']?){OLD}\b", rf"\1{DOMAINS}"),
        (r"\bPHLO_WORKFLOWS_PATH\b", "PHLO_DOMAINS_PATH"),
        (r"\bWORKFLOWS_PATH\b", "DOMAINS_PATH"),
        (r"--workflows-path\b", "--domains-path"),
        # What phlo itself wrote in the README and phlo.toml of a new project.
        (rf"\b{OLD}/NAME/transforms/", f"{DOMAINS}/NAME/{TRANSFORM}/"),
        (rf"\b{OLD}/( +)# Workflow definitions", rf"{DOMAINS}/  \1# One folder for each domain"),
        (r"\bphlo dataset (inspect|list|transition)\b", r"phlo products \1"),
        (r"\bPHLO_DATASET_STATE_STORE\b", "PHLO_DATA_PRODUCT_STATE_STORE"),
        (r"\bdataset_state_store\b", "data_product_state_store"),
        (r"\basset_materialize\b", "asset_run"),
        # Permissions, and not the call of a method of something named dataset.
        (r"(?<![\w.])dataset\.(read|query|write|publish|manage)\b(?!\s*\()", r"table.\1"),
    )
)
# What a permission is for, in the files that hold them.
_POLICY = re.compile(r"\bid_pattern\s*:")
_POLICY_TYPE = re.compile(r"(\btype:\s*[\"']?)dataset\b")
# Not the folder where GitHub has its own workflows.
_GITHUB = re.compile(r"\.github/workflows")
_OLD_MODULE = re.compile(rf"(?<![\w./-]){OLD}((?:\.[A-Za-z_]\w*)+)")
_OLD_PATH = re.compile(rf"(?<![\w.-])(?<![\w]/){OLD}/")


# ``"workflows" / "schemas" / "shop.py"``.
_JOINED = re.compile(rf"([\"']){OLD}\1((?:\s*/\s*\1[\w.-]+\1)*)")


@dataclass(frozen=True, slots=True)
class Edit:
    """One file whose text changes, by its new path."""

    path: str
    was_at: str
    before: str
    after: str

    def diff(self) -> str:
        """The change as a unified diff."""
        return "".join(
            unified_diff(
                self.before.splitlines(keepends=True),
                self.after.splitlines(keepends=True),
                fromfile=self.was_at,
                tofile=self.path,
            )
        )


@dataclass(slots=True)
class Plan:
    """What the move would do."""

    root: Path
    moves: dict[str, str] = field(default_factory=dict)
    edits: list[Edit] = field(default_factory=list)
    created: dict[str, str] = field(default_factory=dict)
    # Files with nothing in them that only made a folder a package.
    dropped: list[str] = field(default_factory=list)
    # What a person has to look at.
    notes: list[str] = field(default_factory=list)

    @property
    def needed(self) -> bool:
        """Whether there is anything to do."""
        return bool(self.moves or self.edits or self.created or self.dropped)


def plan(root: Path, domain: str | None = None) -> Plan:
    """Work out the move of the project at ``root``. Writes nothing.

    ``domain`` is where the files go that no folder for a topic holds. Without it, they go by
    their group and their tables.

    Raises PhloConfigError when two files would end up in one place, or when one of them
    may not be changed by who runs this.
    """
    return _Planner(root.resolve(), domain).plan()


def apply(planned: Plan) -> None:
    """Write what ``planned`` says: the new files first, and only then the old ones go."""
    root = planned.root
    texts = {edit.path: edit.after for edit in planned.edits} | planned.created
    for old, new in planned.moves.items():
        target = root / new
        target.parent.mkdir(parents=True, exist_ok=True)
        if new in texts:
            target.write_bytes(texts.pop(new).encode())
            target.chmod((root / old).stat().st_mode & 0o777)
            (root / old).unlink()
        else:
            (root / old).replace(target)
    for path, text in texts.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_bytes(text.encode())
    for path in planned.dropped:
        (root / path).unlink()
    for name in (OLD, "transforms", "semantic", "reports", "tests"):
        remove_empty(root / name)


@contextmanager
def moved(root: Path) -> Generator[Plan]:
    """Move the project at ``root``, and put every file back when the work in here fails."""
    planned = plan(root)
    root = planned.root
    old = {*planned.moves, *planned.dropped, *(edit.was_at for edit in planned.edits)}
    kept = {path: ((root / path).read_bytes(), (root / path).stat().st_mode) for path in old}
    new = {*planned.moves.values(), *planned.created} - old
    try:
        apply(planned)
        yield planned
    except BaseException:
        for path in new:
            (root / path).unlink(missing_ok=True)
        for path, (content, mode) in kept.items():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_bytes(content)
            (root / path).chmod(mode & 0o777)
        remove_empty(root / DOMAINS)
        raise


def remove_empty(folder: Path) -> None:
    """Remove ``folder`` when no file is left in it, with its empty folders and compiled files.

    Compiled files that a container wrote as root stay: only root can remove them.
    """
    if not folder.is_dir() or folder.is_symlink():
        return
    for path in list(folder.iterdir()):
        if path.name == "__pycache__":
            with suppress(PermissionError):
                for compiled in path.glob("*.pyc"):
                    compiled.unlink()
            remove_empty(path)
        elif path.is_dir():
            remove_empty(path)
    if not any(folder.iterdir()):
        with suppress(PermissionError):
            folder.rmdir()


class _Planner:
    def __init__(self, root: Path, domain: str | None) -> None:
        self.root = root
        self.said = domain
        self.result = Plan(root)
        self.files = sorted(_files(root))
        self.texts: dict[str, str] = {}
        self.unreadable: set[str] = set()
        # Which domain each table is in, by ``schema.table`` and by its own name.
        self.tables: dict[str, set[str]] = {}
        self.known: set[str] = set()

    def plan(self) -> Plan:
        self._read_domains()
        moves = self.result.moves
        for path in self.files:
            if (new := self._place(path)) is not None and new != path:
                moves[path] = new
        self._drop_place_holders()
        self._keep_model_names()
        self._refuse_collisions()
        modules = self._modules()
        for path in self.files:
            if path not in self.result.dropped and _is_text(self.root / path):
                self._edit(path, modules)
        self._add_packages()
        self._refuse_files_of_others()
        return self.result

    # Which domains there are, and which tables they have.

    def _text(self, path: str) -> str:
        if path not in self.texts:
            try:
                self.texts[path] = (self.root / path).read_bytes().decode()
            except PermissionError:
                self.texts[path] = ""
                self.unreadable.add(path)
            except (OSError, UnicodeDecodeError):
                self.texts[path] = ""
        return self.texts[path]

    def _read_domains(self) -> None:
        loads = []
        for path in self.files:
            parts = PurePosixPath(path).parts
            if parts[0] != OLD or not path.endswith(".py") or parts[-1] == "__init__.py":
                continue
            text = self._text(path)
            step = parts[1] in _STEPS or len(parts) == 2
            if step and not _loads(text):
                continue
            if (domain := self._domain_of_load(parts, text)) is not None:
                loads.append((path, domain, text))
        self.known = {domain for _, domain, _ in loads}
        for path, domain, text in loads:
            for table in [PurePosixPath(path).stem, *_tables_loaded(text)]:
                self._remember(table, domain)
        self._read_models()

    def _domain_of_load(self, parts: tuple[str, ...], text: str) -> str | None:
        if parts[1] in _WRITTEN_BY_PHLO:
            return None
        if parts[1] in ("ingestion", "ingest") and len(parts) > 3:
            return folder_name(parts[2])
        if parts[1] == DOMAINS and len(parts) > 3:
            return folder_name(parts[2])
        if len(parts) > 2 and parts[1] not in _STEPS and not names_a_stage(parts[1]):
            return None if parts[1] in ("schemas", "transforms", SHARED) else folder_name(parts[1])
        if self.said:
            return self.said
        if group := _group(text):
            return folder_name(group)
        if parts[1] == "sources" and len(parts) > 3:
            return folder_name(parts[2])
        return folder_name(PurePosixPath(parts[-1]).stem) if _loads(text) else None

    def _remember(self, table: str, domain: str) -> None:
        self.tables.setdefault(table.lower(), set()).add(domain)

    def _read_models(self) -> None:
        """Place each native model with the tables that it reads, however far back they are."""
        waiting = {
            path: _tables_read(self._text(path))
            for path in self.files
            if path.startswith("transforms/") and path.endswith(".sql")
        }
        for _ in range(len(waiting)):
            before = len(waiting)
            for path, reads in list(waiting.items()):
                own = {_model_name(other) for other in waiting if other != path}
                if reads & own:
                    continue
                domain = self._domain_of_tables(reads) or self._only()
                self._remember(_model_name(path), domain or SHARED)
                del waiting[path]
            if len(waiting) == before:
                break
        for path in waiting:  # They read each other.
            self._remember(_model_name(path), self._only() or SHARED)

    def _only(self) -> str | None:
        if self.said:
            return self.said
        return next(iter(self.known)) if len(self.known) == 1 else None

    def _domain_of_tables(self, tables: Iterable[str]) -> str | None:
        found: set[str] = set()
        for table in tables:
            name = table.lower()
            found |= self.tables.get(name) or self.tables.get(name.rpartition(".")[2]) or set()
        return found.pop() if len(found) == 1 else None

    def _infer(self, path: str) -> str:
        """The domain of a file that is in no domain's folder."""
        text = self._text(path)
        stem = PurePosixPath(path).stem
        group = _group(text)
        if group and folder_name(group) in self.known:
            return folder_name(group)
        if domain := self._only():
            return domain
        if stem in self.known:
            return stem
        named = {
            table
            for table in self.tables
            if re.search(rf"(?<![\w]){re.escape(table)}(?![\w])", f"{stem}\n{text}", re.IGNORECASE)
        }
        return self._domain_of_tables(named) or SHARED

    # Where each file goes.

    def _place(self, path: str) -> str | None:
        first, *rest = PurePosixPath(path).parts
        if first == OLD:
            return self._place_code(path, rest)
        if first == "transforms" and rest and (self.root / "phlo.toml").is_file():
            return self._place_model(path, rest)
        if first == "tests" and path.endswith(".sql") and (self.root / "phlo.toml").is_file():
            return f"{DOMAINS}/{self._infer(path)}/{CHECKS}/{'/'.join(rest)}"
        if first == "semantic" and path.endswith((".yml", ".yaml")):
            return f"{DOMAINS}/{self._infer(path)}/{METRICS}/{'/'.join(rest)}"
        if first == "reports" and rest and not rest[0].startswith("."):
            return f"{DOMAINS}/{self._domain_of_report(path)}/{REPORTS}/{'/'.join(rest)}"
        return None

    def _place_code(self, path: str, rest: list[str]) -> str:
        if len(rest) == 1:
            if rest[0] == "__init__.py":
                return f"{DOMAINS}/__init__.py"
            return self._place_step(path, _step_of(self._text(path)), rest)
        head, *tail = rest
        if head in _WRITTEN_BY_PHLO:
            return f"{DOMAINS}/{head}/{INGEST}/{'/'.join(tail)}"
        if head == "transforms":
            return self._place_project(tail)
        if head == "schemas":
            return self._place_schema(path, tail)
        if head in ("ingestion", "ingest", "sql") and len(tail) > 1:
            return f"{DOMAINS}/{folder_name(tail[0])}/{INGEST}/{'/'.join(tail[1:])}"
        if head == DOMAINS and len(tail) > 1:
            head, *tail = tail
        elif head in _STEPS:
            return self._place_step(path, _STEPS[head], tail)
        elif names_a_stage(head) and head != SHARED:
            tail = [name for name in tail if name != "models"]
            return f"{DOMAINS}/{self._only() or SHARED}/{TRANSFORM}/{head}/{'/'.join(tail)}"
        # A folder for one topic already.
        tail[0] = (_FOLDERS if len(tail) > 1 else _FILES).get(tail[0], tail[0])
        return f"{DOMAINS}/{head}/{'/'.join(tail)}"

    def _place_step(self, path: str, part: str, tail: list[str]) -> str:
        if tail[-1] == "__init__.py":
            domain = self._only() or SHARED
        elif part == INGEST:
            parts = PurePosixPath(path).parts
            domain = self._domain_of_load(parts, self._text(path)) or self._infer(path)
        else:
            domain = self._infer(path)
        if len(tail) > 1 and tail[0] == domain:
            tail = tail[1:]
        return f"{DOMAINS}/{domain}/{part}/{'/'.join(tail)}"

    def _place_project(self, tail: list[str]) -> str:
        # The dbt project gets a folder of its own, and so does a workspace of phlo-transform.
        if (self.root / OLD / "transforms" / "dbt" / "dbt_project.yml").is_file() and (
            # ast-grep-ignore: no-tool-name-check, reason: the name of a folder
            tail[0] == "dbt"
        ):
            return "/".join(tail)
        return "/".join(["transforms", *tail])

    def _place_schema(self, path: str, tail: list[str]) -> str:
        if tail == ["__init__.py"]:
            return f"{DOMAINS}/schemas/__init__.py"
        name = "/".join(tail)
        stem = tail[0].removesuffix(".py")
        domain = folder_name(stem) if folder_name(stem) in self.known else self._of_readers(stem)
        same = [
            other
            for other in self.files
            if other.startswith(f"{OLD}/schemas/")
            and not other.endswith("__init__.py")
            and other != path
            and self._schema_domain(other) == domain
        ]
        if len(tail) == 1 and not same:
            return f"{DOMAINS}/{domain}/{SCHEMAS}"
        return f"{DOMAINS}/{domain}/schemas/{name}"

    def _schema_domain(self, path: str) -> str:
        stem = PurePosixPath(path).parts[2].removesuffix(".py")
        return folder_name(stem) if folder_name(stem) in self.known else self._of_readers(stem)

    def _of_readers(self, stem: str) -> str:
        """The domain whose loads import the schemas in ``stem``."""
        if domain := self._only():
            return domain
        named = re.compile(rf"schemas(\.| import .*\b){re.escape(stem)}\b")
        found = set()
        for path in self.files:
            parts = PurePosixPath(path).parts
            if parts[0] == OLD and len(parts) > 1 and path.endswith(".py"):
                text = self._text(path)
                if named.search(text) and (domain := self._domain_of_load(parts, text)):
                    found.add(domain)
        return found.pop() if len(found) == 1 else SHARED

    def _place_model(self, path: str, rest: list[str]) -> str | None:
        if rest[0] == "phlo.toml" or (self.root / "transforms" / "phlo.toml").is_file():
            return None  # A workspace of its own.
        folder = "/".join(rest[:-1])
        if any(
            (self.root / "transforms" / parent / "transform.toml").is_file()
            for parent in [PurePosixPath(folder), *PurePosixPath(folder).parents]
        ):
            note = "transforms/ stays as it is where a transform.toml says how it is built."
            if note not in self.result.notes:
                self.result.notes.append(note)
            return None
        if not path.endswith(".sql"):
            models = [
                other
                for other in self.files
                if other.startswith(f"transforms/{folder}/" if folder else "transforms/")
                and other.endswith(".sql")
            ]
            domains = {self._model_domain(other) for other in models}
            domain = domains.pop() if len(domains) == 1 else SHARED
        else:
            domain = self._model_domain(path)
        # A model with no folder is in the schema called default, and keeps that.
        return f"{DOMAINS}/{domain}/{TRANSFORM}/{folder or 'default'}/{rest[-1]}"

    def _model_domain(self, path: str) -> str:
        return next(iter(self.tables.get(_model_name(path)) or {SHARED}))

    def _domain_of_report(self, path: str) -> str:
        reports = [
            file for file in self.files if file.startswith("reports/") and file.endswith(".md")
        ]
        if any(PurePosixPath(file).name.startswith("_") for file in reports):
            # They include one another, which works within one folder only.
            domains = {
                self._infer(file)
                for file in reports
                if not PurePosixPath(file).name.startswith("_")
            }
            return domains.pop() if len(domains) == 1 else SHARED
        report = str(PurePosixPath(path).with_suffix(".md"))
        return self._infer(report if report in self.files else path)

    # What follows from the moves.

    def _drop_place_holders(self) -> None:
        for old in [
            old for old in self.result.moves if old.endswith(("/__init__.py", "/.gitkeep"))
        ]:
            kept = old == f"{OLD}/__init__.py"
            if kept or (old.endswith(".py") and _has_code(self._text(old))):
                continue
            del self.result.moves[old]
            self.result.dropped.append(old)

    def _keep_model_names(self) -> None:
        """A folder in ``workflows/X/transforms`` was part of a model's name, and now names its
        schema. Say in transform.toml that X still is the schema."""
        nested: set[str] = set()
        for old, new in self.result.moves.items():
            parts = PurePosixPath(old).parts
            if (
                len(parts) > 4
                and parts[0] == OLD
                and parts[2] == "transforms"
                and old.endswith(".sql")
                and not _in_dbt_project(self.root / old, self.root)
            ):
                nested.add("/".join(PurePosixPath(new).parts[:3]))
        for folder in sorted(nested):
            toml = f"{folder}/transform.toml"
            line = f'namespace = "{PurePosixPath(folder).parts[1]}"\n'
            old = next((old for old, new in self.result.moves.items() if new == toml), None)
            if old is None:
                self.result.created[toml] = line
            elif not re.search(r"^namespace\s*=", self._text(old), re.MULTILINE):
                self.texts[f"{old}\0"] = line

    def _refuse_collisions(self) -> None:
        moves = self.result.moves
        counted = Counter(moves.values())
        for old, new in moves.items():
            if counted[new] > 1:
                others = ", ".join(sorted(path for path, to in moves.items() if to == new))
                raise PhloConfigError(
                    message=f"{others} would all become {new}",
                    suggestions=["Give one of them another name first"],
                )
            if (self.root / new).exists() and new not in moves:
                raise PhloConfigError(
                    message=f"{old} would become {new}, which is there already",
                    suggestions=["Move or rename one of the two first"],
                )

    def _refuse_files_of_others(self) -> None:
        """A container that runs as root leaves files that only root can change. Say so before
        anything has moved, and not halfway."""
        planned = self.result
        gone = [*planned.moves, *planned.dropped]
        written = [edit.was_at for edit in planned.edits if edit.was_at not in planned.moves]
        new = [*planned.moves.values(), *planned.created]
        folders = {_folder_there(self.root, path) for path in (*gone, *new)}
        locked = [path for path in written if not os.access(self.root / path, os.W_OK)]
        locked += self.unreadable.intersection(gone)
        planned.notes += [
            f"{path} is not yours to read. Check it for the old folders."
            for path in sorted(self.unreadable.difference(gone))
        ]
        locked += [
            folder.relative_to(self.root).as_posix()
            for folder in folders
            if not os.access(folder, os.W_OK | os.X_OK)
        ]
        if locked:
            names = " ".join(shlex.quote(path) for path in sorted(locked))
            raise PhloConfigError(
                message=f"You may not change {', '.join(sorted(locked))}",
                suggestions=[f"Make them yours: sudo chown -R $(id -u):$(id -g) {names}"],
            )

    def _modules(self) -> dict[str, str]:
        found = {OLD: DOMAINS}
        if (self.root / OLD / DOMAINS).is_dir():
            found[f"{OLD}.{DOMAINS}"] = DOMAINS
        for old, new in self.result.moves.items():
            if old.endswith(".py"):
                found[_module(old)] = _module(new)
        return found

    def _add_packages(self) -> None:
        if any(new.startswith(f"{DOMAINS}/") for new in self.result.moves.values()):
            top = f"{DOMAINS}/__init__.py"
            if f"{OLD}/__init__.py" not in self.result.moves and not (self.root / top).exists():
                self.result.created[top] = '"""One folder for each domain of the project."""\n'

    # What names the old places.

    def _edit(self, path: str, modules: Mapping[str, str]) -> None:
        before = self._text(path)
        new = self.result.moves.get(path, path)
        after = _GITHUB.sub("\0", before)
        if path.endswith(".py"):
            after = self._with_imports(path, after, modules)
            after = self._with_parents(path, new, after)
        after = _OLD_MODULE.sub(lambda match: _renamed(match[0], modules), after)
        after = self._with_paths(path, after)
        for pattern, word in _WORDS:
            after = pattern.sub(word, after)
        if _POLICY.search(after):
            after = _POLICY_TYPE.sub(r"\1table", after)
        if PurePosixPath(path).name == "pyproject.toml":
            after = re.sub(rf'"{OLD}(\*|\.\*)?"', rf'"{DOMAINS}\1"', after)
        if path in ("phlo.yaml", "phlo.yml"):
            after = self._with_settings(after)
        if path.endswith((".yml", ".yaml")) and path != new:
            after = self._with_relative_paths(path, new, after)
        after = after.replace("\0", ".github/workflows")
        if prefix := self.texts.get(f"{path}\0"):
            after = prefix + after
        if after != before:
            self.result.edits.append(Edit(new, path, before, after))

    def _with_imports(self, path: str, text: str, modules: Mapping[str, str]) -> str:
        """Point ``from`` imports at the new modules, one line for each that a name is in."""
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError):
            if OLD in text:
                self.result.notes.append(f"{path} is not Python that can be read. Check it.")
            return text
        lines = text.splitlines(keepends=True)
        # The old package of the file, which a relative import starts from.
        package = _module(path).split(".")
        if not path.endswith("__init__.py"):
            package = package[:-1]
        nodes = [node for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
        for node in sorted(nodes, key=lambda node: node.lineno, reverse=True):
            module = node.module or ""
            if node.level:
                if path not in self.result.moves:
                    continue
                kept = package[: len(package) - node.level + 1]
                module = ".".join([*kept, *([module] if module else [])])
            if module.split(".")[0] != OLD:
                continue
            assert node.end_lineno is not None and node.end_col_offset is not None
            first, last = lines[node.lineno - 1], lines[node.end_lineno - 1]
            head = first.encode()[: node.col_offset].decode()
            rest = last.encode()[node.end_col_offset :].decode()
            if not any(f"{module}.{name.name}" in modules for name in node.names):
                # The names are still in one place, so the line keeps its shape.
                source = head + re.sub(
                    r"^from\s+[\w.]+", f"from {_renamed(module, modules)}", first[len(head) :]
                )
                lines[node.lineno - 1] = source
                continue
            new = _import_lines(module, node.names, modules)
            joined = f"\n{head}".join(new) if not head.strip() else "; ".join(new)
            lines[node.lineno - 1 : node.end_lineno] = [f"{head}{joined}{rest}"]
        return "".join(lines)

    def _with_parents(self, path: str, new: str, text: str) -> str:
        """Count the folders up to the project again where a file moved deeper."""
        was, now = len(PurePosixPath(path).parts) - 1, len(PurePosixPath(new).parts) - 1
        if was == now or "__file__" not in text:
            return text

        def deeper(match: re.Match[str]) -> str:
            up = int(match[2])
            if up == was:
                return f"{match[1]}[{now}]"
            self.result.notes.append(
                f"{new} finds a file {up} folders above itself, and is now in another folder."
            )
            return match[0]

        sql = re.sub(
            r"Path\(__file__\)\.resolve\(\)\.parents\[2\] / [\"']sql[\"'] / [\"']\w+[\"']",
            "Path(__file__).resolve().parent",
            text,
        )
        return re.sub(r"(__file__\)(?:\.resolve\(\))?\.parents)\[(\d+)\]", deeper, sql)

    def _with_paths(self, path: str, text: str) -> str:
        if not any(name in text for name in (OLD, "transforms", "semantic", "reports", "tests/")):
            return text
        names = dict(self.result.moves)
        # A folder whose files all went to one place.
        for folder, target in self._moved_folders().items():
            names.setdefault(folder, target)
        found = re.compile(
            r"(?<![\w.-])(?<!\w/)("
            + "|".join(re.escape(name) for name in sorted(names, key=len, reverse=True))
            + r")(?![\w-])"
        )
        text = found.sub(lambda match: names[match[1]], text) if names else text
        if path.endswith(".py"):
            if any(not match[2] for match in _JOINED.finditer(text)):
                self.result.notes.append(
                    f"{self.result.moves.get(path, path)} looks for files under the old "
                    f"{OLD}/ folder. Check that it still finds them."
                )
            text = _JOINED.sub(lambda match: _joined(match, names), text)
        text = text.replace(f"/{SCHEMAS}/", f"/{SCHEMAS}")
        text = _OLD_PATH.sub(f"{DOMAINS}/", text)
        text = re.sub(rf"\b{DOMAINS}/transforms/dbt\b", "dbt", text)
        # ``workflows/*/transforms`` and ``workflows/$name/transforms``.
        return re.sub(
            rf"\b({DOMAINS}/[^\s/]*[*$<{{][^\s/]*)/transforms\b", rf"\1/{TRANSFORM}", text
        )

    def _moved_folders(self) -> dict[str, str]:
        targets: dict[str, set[str]] = {}
        for old, new in self.result.moves.items():
            here, there = PurePosixPath(old), PurePosixPath(new)
            for parent, target in zip(here.parents, there.parents, strict=False):
                if len(parent.parts) > 1:
                    targets.setdefault(parent.as_posix(), set()).add(target.as_posix())
        folders = {old: new.copy().pop() for old, new in targets.items() if len(new) == 1}
        schemas = [
            new for old, new in self.result.moves.items() if old.startswith(f"{OLD}/schemas/")
        ]
        if len(schemas) == 1:
            folders[f"{OLD}/schemas"] = schemas[0]
        return {old: new for old, new in folders.items() if new not in (".", DOMAINS)}

    def _with_relative_paths(self, path: str, new: str, text: str) -> str:
        """Count again the paths in a settings file that lead out of its folder."""
        folders = {**self._moved_folders(), **self.result.moves}

        def moved(match: re.Match[str]) -> str:
            target = os.path.normpath(PurePosixPath(path).parent / match[0])
            if not (self.root / target).exists():
                return match[0]
            to = folders.get(target, target)
            return os.path.relpath(to, PurePosixPath(new).parent)

        return re.sub(r"(?<![\w/.])(?:\.\./)+[\w./-]*\w", moved, text)

    def _with_settings(self, text: str) -> str:
        """Put ``workflows.<name>.settings`` with the other settings."""
        try:
            config = load_yaml(text)
        except yaml.YAMLError:
            self.result.notes.append("phlo.yaml cannot be read, so its settings stay as they are.")
            return text
        own = config.get(OLD) if isinstance(config, dict) else None
        if not isinstance(own, dict):
            return text
        changed = _without_block(text, OLD)
        for name, entry in own.items():
            values = entry.get("settings") if isinstance(entry, dict) else None
            for key, value in values.items() if isinstance(values, dict) else ():
                try:
                    changed = put_deep(changed, ["settings", str(name), str(key)], value)
                except YamlNotEditable:
                    self.result.notes.append(
                        f"Move the {OLD}: settings in phlo.yaml to settings: by hand."
                    )
                    return text
        return changed


def _files(root: Path) -> Iterator[str]:
    for folder, folders, names in os.walk(root):
        here = Path(folder)
        folders[:] = [
            name
            for name in folders
            if name not in _SKIPPED
            and not name.endswith((".egg-info", ".dist-info"))
            and (not name.startswith(".") or name in {".github", ".agents"})
            and not (here / name).is_symlink()
            and not (here / name / "pyvenv.cfg").exists()
        ]
        for name in names:
            path = here / name
            if path.is_file() and not path.is_symlink() and name not in _LOCKS:
                yield path.relative_to(root).as_posix()


def _folder_there(root: Path, path: str) -> Path:
    """The folder that ``path`` is in, or the nearest one above it that exists."""
    folder = (root / path).parent
    while not folder.is_dir():
        folder = folder.parent
    return folder


def _is_text(path: Path) -> bool:
    named = path.suffix in _TEXT or path.name in _TEXT_NAMES or path.name.startswith(".env")
    return named and path.stat().st_size <= _MAX_BYTES


def _has_code(text: str) -> bool:
    try:
        body = ast.parse(text).body
    except (SyntaxError, ValueError):
        return True
    return any(
        not (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)) for node in body
    )


def _loads(text: str) -> bool:
    return bool(re.search(r"@\s*(phlo\.)?(ingest(ion)?\b|phlo_ingestion|flow\b)", text))


def _step_of(text: str) -> str:
    """The part of a domain that a file directly in ``workflows/`` is."""
    if not _loads(text):
        if re.search(r"@\s*phlo\.export\b", text):
            return EXPORTS
        if re.search(r"@\s*phlo\.(quality|check)\b", text):
            return CHECKS
    return INGEST


def _group(text: str) -> str | None:
    """The one topic that a file's assets are grouped by."""
    groups = {
        name
        for name in re.findall(r"\bgroup\s*=\s*[\"'](\w+)[\"']", text)
        if not names_a_stage(name)
    }
    return groups.pop() if len(groups) == 1 else None


def _tables_loaded(text: str) -> set[str]:
    return set(re.findall(r"\b(?:table_name|table|name)\s*=\s*[\"']([\w.]+)[\"']", text))


def _tables_read(sql: str) -> set[str]:
    plain = re.sub(r"--[^\n]*|/\*.*?\*/", " ", sql, flags=re.DOTALL)
    return {
        name.lower().replace('"', "")
        for name in re.findall(r"\b(?:from|join)\s+([\w\".]+)", plain, re.IGNORECASE)
        if "." in name
    }


def _model_name(path: str) -> str:
    parts = PurePosixPath(path).with_suffix("").parts[1:]
    return ".".join(parts if len(parts) > 1 else ("default", *parts)).lower()


def _in_dbt_project(path: Path, root: Path) -> bool:
    return any(
        (parent / "dbt_project.yml").is_file()
        for parent in path.parents
        if parent.is_relative_to(root)
    )


def _module(path: str) -> str:
    parts = PurePosixPath(path).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _renamed(name: str, modules: Mapping[str, str]) -> str:
    """A dotted name with its longest known module renamed."""
    parts = name.split(".")
    for end in range(len(parts), 0, -1):
        if new := modules.get(".".join(parts[:end])):
            return ".".join([new, *parts[end:]])
    return name


def _import_lines(module: str, names: Iterable[ast.alias], modules: Mapping[str, str]) -> list[str]:
    lines: list[str] = []
    rest: list[str] = []
    for name in names:
        if new := modules.get(f"{module}.{name.name}"):
            package, _, last = new.rpartition(".")
            called = name.asname or name.name
            lines.append(f"from {package} import {last}{'' if called == last else f' as {called}'}")
        else:
            rest.append(f"{name.name} as {name.asname}" if name.asname else name.name)
    if rest:
        source = _renamed(module, modules)
        line = f"from {source} import {', '.join(rest)}"
        if len(line) > 88:
            line = f"from {source} import (\n    " + ",\n    ".join(rest) + ",\n)"
        lines.append(line)
    return lines


def _joined(match: re.Match[str], names: Mapping[str, str]) -> str:
    """A path that is put together with slashes, with its longest known part moved."""
    parts = [OLD, *re.findall(r"[\w.-]+", match[2])]
    for end in range(len(parts), 0, -1):
        if new := names.get("/".join(parts[:end])):
            break
    else:
        end, new = 1, DOMAINS
    quote = match[1]
    return " / ".join(f"{quote}{part}{quote}" for part in [*new.split("/"), *parts[end:]])


def _without_block(text: str, key: str) -> str:
    """YAML text without one of its top-level keys."""
    kept: list[str] = []
    # Comments and empty lines after the block, which belong to what comes next.
    after: list[str] = []
    inside = False
    for line in text.splitlines(keepends=True):
        if re.match(rf"{re.escape(key)}\s*:", line):
            inside = True
            continue
        if inside and (line.startswith("#") or not line.strip()):
            after.append(line)
            continue
        if inside and re.match(r"[^\s-]", line):
            inside = False
            kept += after
        after.clear()
        if not inside:
            kept.append(line)
    return "".join(kept + after)


__all__ = ["OLD", "Edit", "Plan", "apply", "plan"]
