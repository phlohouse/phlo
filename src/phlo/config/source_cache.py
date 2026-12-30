"""Reuse parsed environment and dotenv inputs while they are unchanged.

phlo reads its settings afresh on purpose: a changed environment variable or
a rewritten ``.phlo/.env`` takes effect without a restart, and a failed
lookup is never sticky. Each construction of a pydantic-settings model parses
the whole process environment again and re-reads and re-interpolates every
dotenv file, and a single API request or definitions load builds hundreds of
models, so the same unchanged inputs were parsed hundreds of times.

This module keeps those reads fresh but cheap. A parse is reused only while
its inputs are provably the same:

- the process environment is compared with the snapshot the parse came from
  (a C-level dict comparison), so any ``os.environ`` change, including one a
  test makes with ``monkeypatch.setenv``, starts a new generation;
- a dotenv file is identified by its path, size, inode and modification and
  change times, together with the environment generation, because dotenv
  interpolation (``${VAR}``) reads the process environment.

Field analysis (which environment names a field reads and whether its
value is JSON) depends only on the field, its settings class and the
source's prefix and case options, so it is computed once per field.

Only regular files are cached; a FIFO or a missing file is read as before.
Callers always receive a fresh ``dict``, so a caller that mutates its result
cannot change what another caller sees.
"""

from __future__ import annotations

import functools
import os
import stat
import threading
from collections import OrderedDict
from copy import deepcopy
from enum import Enum
from pathlib import Path, PurePath
from types import NoneType
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, SecretStr
from pydantic_settings import DotEnvSettingsSource, EnvSettingsSource
from pydantic_settings.sources import PydanticBaseEnvSettingsSource

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

_DOTENV_CACHE_SIZE = 128
_FIELD_CACHE_SIZE = 4096

_lock = threading.Lock()
_environ_snapshot: dict[Any, Any] | None = None
_environ_generation = 0
_env_cache: dict[tuple[Any, ...], tuple[dict[str, str | None], bool]] = {}
_dotenv_cache: OrderedDict[tuple[Any, ...], dict[str, str | None]] = OrderedDict()
_field_cache: OrderedDict[tuple[Any, ...], tuple[Any, Any]] = OrderedDict()
_installed = False
_fallback: Callable[[], Mapping[str, str]] | None = None


def _environ_data() -> Mapping[Any, Any] | None:
    """Return the dict that backs ``os.environ``, or None if it is not exposed."""
    data = getattr(os.environ, "_data", None)
    return data if isinstance(data, dict) else None


def environ_generation() -> int | None:
    """Return a number that changes whenever the process environment changes.

    None means the environment cannot be compared cheaply on this
    interpreter, and callers must not cache.
    """
    global _environ_snapshot, _environ_generation
    data = _environ_data()
    if data is None:
        return None
    with _lock:
        if _environ_snapshot is None or data != _environ_snapshot:
            _environ_snapshot = dict(data)
            _environ_generation += 1
            _env_cache.clear()
        return _environ_generation


def _file_identity(path: Path) -> tuple[Any, ...] | None:
    """Identify a regular file's current contents without reading it."""
    try:
        info = path.stat()
    except OSError:
        return None
    if not stat.S_ISREG(info.st_mode):
        return None
    return (info.st_ino, info.st_dev, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def fall_back_on(values: Callable[[], Mapping[str, str]] | None) -> None:
    """Give settings that read only the process environment the project's ``env:`` too.

    In a service, phlo puts ``env:`` of phlo.yaml in the environment. A command that someone
    types has only their shell's, so without this it would go by other settings than the
    service. The environment wins, and models that read the project's files do without.
    ``values`` returns the same object for as long as nothing changed.
    """
    global _fallback
    _fallback = values


def _fallback_for(source: EnvSettingsSource) -> Mapping[str, str]:
    if (
        _fallback is None
        or type(source) is not EnvSettingsSource
        or getattr(source.settings_cls, "reads_project_files", False)
    ):
        return {}
    return _fallback()


def _with_fallback(
    source: EnvSettingsSource, values: dict[str, str | None]
) -> dict[str, str | None]:
    for name, value in _fallback_for(source).items():
        if not (source.env_ignore_empty and value == ""):
            values.setdefault(name if source.case_sensitive else name.lower(), value)
    return values


def _cached_load_env_vars(original: Callable[[Any], Mapping[str, str | None]]) -> Any:
    @functools.wraps(original)
    def _load_env_vars(self: EnvSettingsSource) -> Mapping[str, str | None]:
        generation = environ_generation()
        if generation is None:
            return _with_fallback(self, dict(original(self)))
        key = (
            generation,
            self.case_sensitive,
            self.env_ignore_empty,
            self.env_parse_none_str,
        )
        with _lock:
            cached = _env_cache.get(key)
        if cached is None:
            # pydantic-settings 2.16+ switches the source to case-insensitive
            # matching on Windows while loading. Remember that switch with the
            # values, or a cache hit would leave the source case-sensitive and
            # look up upper-case names among lower-cased ones.
            cached = (dict(original(self)), self.case_sensitive)
            with _lock:
                if generation == _environ_generation:
                    _env_cache[key] = cached
        values, case_sensitive = cached
        self.case_sensitive = case_sensitive
        return _with_fallback(self, dict(values))

    return _load_env_vars


def _cached_read_env_file(original: Callable[..., Mapping[str, str | None]]) -> Any:
    @functools.wraps(original)
    def _static_read_env_file(
        file_path: Path,
        *,
        encoding: str | None = None,
        case_sensitive: bool = False,
        ignore_empty: bool = False,
        parse_none_str: str | None = None,
    ) -> Mapping[str, str | None]:
        def read() -> Mapping[str, str | None]:
            return original(
                file_path,
                encoding=encoding,
                case_sensitive=case_sensitive,
                ignore_empty=ignore_empty,
                parse_none_str=parse_none_str,
            )

        identity = _file_identity(Path(file_path))
        generation = environ_generation()
        if identity is None or generation is None:
            return read()
        key = (
            os.fspath(file_path),
            identity,
            generation,
            encoding,
            case_sensitive,
            ignore_empty,
            parse_none_str,
        )
        with _lock:
            cached = _dotenv_cache.get(key)
            if cached is not None:
                _dotenv_cache.move_to_end(key)
        if cached is None:
            cached = dict(read())
            # A file rewritten while it was being read must not be cached
            # under the identity it had before the write.
            if _file_identity(Path(file_path)) == identity:
                with _lock:
                    _dotenv_cache[key] = cached
                    while len(_dotenv_cache) > _DOTENV_CACHE_SIZE:
                        _dotenv_cache.popitem(last=False)
        return dict(cached)

    return _static_read_env_file


def _field_memo(key: tuple[Any, ...], field: Any, compute: Callable[[], Any]) -> Any:
    """Return ``compute()`` for this exact field object, computed once.

    The entry keeps the field it was computed for and is used only when the
    caller passes that same object, so a reused ``id`` never matches.
    """
    with _lock:
        hit = _field_cache.get(key)
        if hit is not None and hit[0] is field:
            _field_cache.move_to_end(key)
            return hit[1]
    value = compute()
    with _lock:
        _field_cache[key] = (field, value)
        while len(_field_cache) > _FIELD_CACHE_SIZE:
            _field_cache.popitem(last=False)
    return value


def _cached_field_is_complex(original: Callable[[Any, Any], tuple[bool, bool]]) -> Any:
    @functools.wraps(original)
    def _field_is_complex(self: EnvSettingsSource, field: Any) -> tuple[bool, bool]:
        key = ("complex", type(self), id(field))
        return _field_memo(key, field, lambda: original(self, field))

    return _field_is_complex


def _cached_extract_field_info(original: Callable[..., list[tuple[str, str, bool]]]) -> Any:
    @functools.wraps(original)
    def _extract_field_info(self: Any, field: Any, field_name: str) -> list[tuple[str, str, bool]]:
        config = self.config
        key = (
            "names",
            type(self),
            self.settings_cls,
            id(field),
            field_name,
            self.case_sensitive,
            self.env_prefix,
            getattr(self, "env_prefix_target", None),
            config.get("populate_by_name", False),
            config.get("validate_by_name", False),
        )
        return list(_field_memo(key, field, lambda: tuple(original(self, field, field_name))))

    return _extract_field_info


def per_environment[T](factory: Callable[[], T]) -> Callable[[], T]:
    """Build ``factory()`` once per environment generation.

    For settings that read only the process environment: the value is built
    again as soon as any environment variable changes, so it is as fresh as
    building it on every call. Each caller gets a copy, so one that changes its
    result, lists included, cannot change what another caller sees.
    """
    slot: list[tuple[tuple[int, Mapping[str, str] | None], T, Callable[[], T]]] = []

    @functools.wraps(factory)
    def build() -> T:
        generation = environ_generation()
        if generation is None:
            return factory()
        current = slot[0] if slot else None
        # The project's values are the same object for as long as nothing changed.
        project = _fallback() if _fallback is not None else None
        if current is None or current[0][0] != generation or current[0][1] is not project:
            value = factory()
            current = ((generation, project), value, _copier(value))
            slot[:] = [current]
        return current[2]()

    return build


# Values that nobody can change, so a copy of a model can hold the same ones.
_UNCHANGEABLE = (str, bytes, int, float, complex, bool, NoneType, SecretStr, PurePath, Enum)


def _copier[T](value: T) -> Callable[[], T]:
    """Return what makes copies of ``value`` that share nothing that can be changed.

    A request asks for settings many times. Nearly every field of them is text, a number
    or nothing, and a deep copy looks into each one again.
    """
    if not isinstance(value, BaseModel):
        return lambda: value
    held = {
        name: item for name, item in value.__dict__.items() if not isinstance(item, _UNCHANGEABLE)
    }
    if value.__pydantic_extra__ or value.__pydantic_private__:
        return lambda: value.model_copy(deep=True)

    def copy_of() -> T:
        made = value.model_copy()
        made.__dict__.update({name: deepcopy(item) for name, item in held.items()})
        return made

    return copy_of


def clear() -> None:
    """Forget every cached parse (the next read parses its inputs again)."""
    global _environ_snapshot
    with _lock:
        _environ_snapshot = None
        _env_cache.clear()
        _dotenv_cache.clear()
        _field_cache.clear()


def install() -> None:
    """Route pydantic-settings' environment and dotenv reads through the caches.

    Idempotent. Every settings model in the process benefits, including
    those in plugin packages, without changing how any of them resolves a
    value.
    """
    global _installed
    with _lock:
        if _installed:
            return
        _installed = True
    replacements: tuple[tuple[type[Any], str, Any], ...] = (
        (EnvSettingsSource, "_load_env_vars", _cached_load_env_vars),
        (EnvSettingsSource, "_field_is_complex", _cached_field_is_complex),
        (PydanticBaseEnvSettingsSource, "_extract_field_info", _cached_extract_field_info),
        (
            DotEnvSettingsSource,
            "_static_read_env_file",
            lambda reader: staticmethod(_cached_read_env_file(reader)),
        ),
    )
    for owner, name, wrap in replacements:
        setattr(owner, name, wrap(getattr(owner, name)))
