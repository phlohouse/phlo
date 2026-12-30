"""Which files a change may write: the project's models, and what is said about its tables."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from phlo import descriptions
from phlo.capabilities.model_promotion import TRANSFORMATION_PROVIDER_GROUP
from phlo.changes.records import MAX_FILE_BYTES
from phlo.config.project_file import is_project_file
from phlo.exceptions import PhloConfigError
from phlo.installed_packages import entry_points
from phlo.logging import get_logger
from phlo.project_layout import METRICS, is_part

logger = get_logger(__name__)

# SQL and what describes it. Never Python: the host would run it.
KINDS = frozenset({".sql", ".yml", ".yaml", ".md"})


@dataclass(frozen=True)
class ModelEditor:
    """A transformation provider whose models a change can write."""

    name: str
    # What people call it, such as ``dbt``.
    title: str
    folders: tuple[Path, ...]
    # Whether it can make a new model of a query.
    creates: bool


def model_editors(root: Path) -> list[ModelEditor]:
    """The transformation providers that keep models in this project's files."""
    found: list[ModelEditor] = []
    for entry_point in entry_points(group=TRANSFORMATION_PROVIDER_GROUP):
        try:
            provider = entry_point.load()()
            folders = tuple(_inside(root, provider.get_model_folders(root)))
            promotion = provider.get_model_promotion() if folders else None
        except Exception:  # noqa: BLE001  # reason: one broken provider must not hide another's
            logger.warning("model_folders_unknown", provider=entry_point.name, exc_info=True)
            continue
        if folders:
            title = promotion.label if promotion else entry_point.name
            found.append(
                ModelEditor(entry_point.name, title, folders, creates=promotion is not None)
            )
    return found


def _inside(root: Path, folders: Iterable[Path]) -> Iterator[Path]:
    top = root.resolve()
    for folder in folders:
        here = folder.resolve()
        # The project itself, or a folder outside it, would open far more than models.
        if (here.is_dir() or not here.exists()) and here != top and here.is_relative_to(top):
            yield here


def model_folders(root: Path) -> list[Path]:
    """The folders that hold the project's models, as its transformation providers say."""
    return sorted({folder for editor in model_editors(root) for folder in editor.folders})


def prepare(root: Path, paths: list[str]) -> None:
    """Let the transformation providers make what ``paths`` need, such as a models project."""
    for entry_point in entry_points(group=TRANSFORMATION_PROVIDER_GROUP):
        try:
            provider = entry_point.load()()
        except Exception:  # noqa: BLE001  # reason: one broken provider must not stop another's
            logger.warning("model_provider_unknown", provider=entry_point.name, exc_info=True)
            continue
        provider.before_models(root, paths)


def checked_path(root: Path, path: str) -> Path:
    """The file ``path`` names, when a change may write it."""
    plain = PurePosixPath(path)
    if (
        plain.is_absolute()
        or "\\" in path
        or plain.as_posix() != path
        or any(part == ".." or part.startswith(".") for part in plain.parts)
        or plain.suffix not in KINDS
    ):
        raise _refused(path, f"A change can only write {', '.join(sorted(KINDS))} files")
    target = root / plain
    folders = model_folders(root)
    # Not through a link: a try's copy keeps it, and would write where it leads.
    linked = any((root / part).is_symlink() for part in (plain, *plain.parents[:-1]))
    parent = target.parent.resolve()
    # Only words and metrics, whose folders a project has when it starts using them.
    words = plain.suffix in {".yml", ".yaml"} and (
        plain.parts[0] == descriptions.FOLDER or is_part(plain, METRICS)
    )
    if linked or not (words or any(parent.is_relative_to(folder) for folder in folders)):
        shown = ", ".join(str(folder.relative_to(root.resolve())) for folder in folders)
        raise _refused(path, f"Models are in {shown}" if shown else "This project has no models")
    if is_project_file(root, path):
        raise _refused(path, "phlo.yaml includes it, and settings are not models")
    return target


def read(root: Path, path: str) -> str | None:
    """What a file says now, or None when it is not there."""
    target = checked_path(root, path)
    try:
        # As it is: a change must not turn one kind of line ending into another.
        content = target.read_bytes()
        if len(content) > MAX_FILE_BYTES:
            raise _refused(path, f"It is larger than {MAX_FILE_BYTES // 1024} KB")
        return content.decode("utf-8")
    except FileNotFoundError:
        return None
    except UnicodeDecodeError as exc:
        raise _refused(path, "It is not a text file") from exc


def _refused(path: str, why: str) -> PhloConfigError:
    return PhloConfigError(message=f"A change cannot write {path}", suggestions=[why])
