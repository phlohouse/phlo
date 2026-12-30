"""The stencils of a project: ``stencils/<name>.stencil.yaml``."""

from __future__ import annotations

from typing import TYPE_CHECKING
from zipfile import BadZipFile

import yaml
from openpyxl.utils.exceptions import InvalidFileException
from phlo.yaml_reader import load_yaml_once
from stencilpy.errors import StencilError, VersionError
from stencilpy.inspection import Inspection, inspect_workbook, match_schema
from stencilpy.schema import StencilSchema
from stencilpy.sources import to_in_memory

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

FOLDER = "stencils"
SUFFIX = ".stencil.yaml"


class StencilInvalid(ValueError):
    """A stencil that cannot be read. The message names its file."""


class FitsNone(ValueError):
    """A workbook that no stencil is for."""


class NotAWorkbook(ValueError):
    """Bytes that Excel did not save, or that need a password."""


def stencil_path(root: Path, name: str) -> Path:
    """Return the file of the stencil called ``name``."""
    return root / FOLDER / f"{name}{SUFFIX}"


def stencil_paths(root: Path) -> list[Path]:
    """Return the files of the project's stencils, by name."""
    return sorted((root / FOLDER).glob(f"*{SUFFIX}"))


def parse_stencil(path: Path, text: str) -> StencilSchema:
    """Read ``text`` as the stencil in ``path``, which need not be there."""
    try:
        schema = StencilSchema.from_dict(load_yaml_once(text))
    except (StencilError, ValueError, TypeError, yaml.YAMLError) as exc:
        raise StencilInvalid(f"{FOLDER}/{path.name}: {exc}") from exc
    schema.source_path = path
    return schema


def inspect(schemas: Sequence[StencilSchema], workbook: bytes) -> Inspection:
    """Read a workbook with the stencil that fits it."""
    source = to_in_memory(workbook)
    try:
        schema, version = match_schema(schemas, source)
    except (BadZipFile, KeyError, InvalidFileException) as exc:
        raise NotAWorkbook("It is not an Excel workbook, or it has a password") from exc
    except VersionError as exc:
        names = ", ".join(schema_name(schema) for schema in schemas)
        raise FitsNone(f"It fits none of the stencils: {names}") from exc
    return inspect_workbook(schema, version, source)


def schema_name(schema: StencilSchema) -> str:
    """Return what a stencil is called: the name of its file."""
    assert schema.source_path is not None
    return schema.source_path.name.removesuffix(SUFFIX)
