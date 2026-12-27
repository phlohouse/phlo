"""Cached settings inputs stay exactly as fresh as reading them on every call."""

from __future__ import annotations

import os
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from phlo.config import source_cache
from phlo.config.base import BaseConfig
from phlo.config.env import resolve_project_root, use_project_env_in_commands
from phlo.config.layout import SHARED_LAYOUT_MARKER
from phlo.config.process import get_process_settings


class _EnvOnly(BaseSettings):
    model_config = SettingsConfigDict(case_sensitive=False, extra="ignore", env_file=None)

    source_cache_probe: str | None = None
    source_cache_list: list[str] = Field(default_factory=list)


class _ProjectConfig(BaseConfig):
    source_cache_probe: str | None = None
    source_cache_other: str | None = None


def _write_env(tmp_path, text: str) -> None:
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir(exist_ok=True)
    (phlo_dir / ".env").write_text(text)


def test_installed_for_every_settings_model():
    from pydantic_settings import DotEnvSettingsSource, EnvSettingsSource

    assert hasattr(EnvSettingsSource._load_env_vars, "__wrapped__")
    assert hasattr(DotEnvSettingsSource._static_read_env_file, "__wrapped__")


def test_environment_change_is_seen_at_once(monkeypatch):
    monkeypatch.setenv("SOURCE_CACHE_PROBE", "one")
    assert _EnvOnly().source_cache_probe == "one"
    monkeypatch.setenv("SOURCE_CACHE_PROBE", "two")
    assert _EnvOnly().source_cache_probe == "two"
    monkeypatch.delenv("SOURCE_CACHE_PROBE")
    assert _EnvOnly().source_cache_probe is None


def test_direct_environ_assignment_is_seen(monkeypatch):
    monkeypatch.delenv("SOURCE_CACHE_PROBE", raising=False)
    assert _EnvOnly().source_cache_probe is None
    os.environ["SOURCE_CACHE_PROBE"] = "direct"
    try:
        assert _EnvOnly().source_cache_probe == "direct"
    finally:
        del os.environ["SOURCE_CACHE_PROBE"]
    assert _EnvOnly().source_cache_probe is None


def test_complex_field_still_parses_json(monkeypatch):
    monkeypatch.setenv("SOURCE_CACHE_LIST", '["a", "b"]')
    assert _EnvOnly().source_cache_list == ["a", "b"]
    monkeypatch.setenv("SOURCE_CACHE_LIST", '["c"]')
    assert _EnvOnly().source_cache_list == ["c"]


def test_rewritten_dotenv_is_seen_even_with_the_same_size(tmp_path, monkeypatch):
    monkeypatch.delenv("SOURCE_CACHE_PROBE", raising=False)
    _write_env(tmp_path, "SOURCE_CACHE_PROBE=aaaa\n")
    assert _ProjectConfig(_project_root=tmp_path).source_cache_probe == "aaaa"
    written = (tmp_path / ".phlo" / ".env").stat()
    _write_env(tmp_path, "SOURCE_CACHE_PROBE=bbbb\n")
    # Two writes within one tick of the file system's clock get the same time.
    os.utime(tmp_path / ".phlo" / ".env", ns=(written.st_atime_ns, written.st_mtime_ns + 1_000_000))
    assert _ProjectConfig(_project_root=tmp_path).source_cache_probe == "bbbb"


def test_dollar_signs_in_project_files_are_part_of_the_value(tmp_path, monkeypatch):
    monkeypatch.setenv("SOURCE_CACHE_BASE", "filled in")
    _write_env(tmp_path, "SOURCE_CACHE_OTHER=a$b${SOURCE_CACHE_BASE}\n")
    assert _ProjectConfig(_project_root=tmp_path).source_cache_other == "a$b${SOURCE_CACHE_BASE}"


def test_removed_dotenv_is_seen(tmp_path, monkeypatch):
    monkeypatch.delenv("SOURCE_CACHE_PROBE", raising=False)
    _write_env(tmp_path, "SOURCE_CACHE_PROBE=present\n")
    assert _ProjectConfig(_project_root=tmp_path).source_cache_probe == "present"
    (tmp_path / ".phlo" / ".env").unlink()
    assert _ProjectConfig(_project_root=tmp_path).source_cache_probe is None


def test_phlo_yaml_env_is_read_without_generated_files_and_loses_to_them(tmp_path, monkeypatch):
    monkeypatch.delenv("SOURCE_CACHE_PROBE", raising=False)
    config = tmp_path / "phlo.yaml"
    config.write_text("env:\n  SOURCE_CACHE_PROBE: yaml\n", encoding="utf-8")
    assert _ProjectConfig(_project_root=tmp_path).source_cache_probe == "yaml"
    config.write_text("env:\n  SOURCE_CACHE_PROBE: changed\n", encoding="utf-8")
    assert _ProjectConfig(_project_root=tmp_path).source_cache_probe == "changed"
    _write_env(tmp_path, "SOURCE_CACHE_PROBE=generated\n")
    assert _ProjectConfig(_project_root=tmp_path).source_cache_probe == "generated"


def test_callers_cannot_change_what_others_read(tmp_path, monkeypatch):
    from pydantic_settings import DotEnvSettingsSource, EnvSettingsSource

    monkeypatch.setenv("SOURCE_CACHE_PROBE", "kept")
    first = EnvSettingsSource(_EnvOnly)
    first.env_vars["source_cache_probe"] = "changed"  # type: ignore[index]  # reason: simulate a caller mutating its copy
    assert EnvSettingsSource(_EnvOnly).env_vars["source_cache_probe"] == "kept"

    _write_env(tmp_path, "SOURCE_CACHE_OTHER=file\n")
    path = tmp_path / ".phlo" / ".env"
    read = DotEnvSettingsSource._static_read_env_file(path)
    read["source_cache_other"] = "changed"  # type: ignore[index]  # reason: simulate a caller mutating its copy
    assert DotEnvSettingsSource._static_read_env_file(path)["source_cache_other"] == "file"


def test_process_settings_follow_the_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("PHLO_AUTHZ_TOKEN", "first")
    assert get_process_settings().phlo_authz_token.get_secret_value() == "first"
    monkeypatch.setenv("PHLO_AUTHZ_TOKEN", "second")
    assert get_process_settings().phlo_authz_token.get_secret_value() == "second"
    assert get_process_settings() is not get_process_settings()

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    assert resolve_project_root() == tmp_path.resolve()
    monkeypatch.delenv("PHLO_PROJECT_PATH")
    assert resolve_project_root() == Path.cwd().resolve()


def test_clear_forgets_everything(monkeypatch):
    monkeypatch.setenv("SOURCE_CACHE_PROBE", "before")
    assert _EnvOnly().source_cache_probe == "before"
    assert source_cache._env_cache
    source_cache.clear()
    assert not source_cache._env_cache
    assert not source_cache._dotenv_cache
    assert source_cache._environ_snapshot is None
    assert _EnvOnly().source_cache_probe == "before"


def test_per_environment_results_do_not_share_lists(monkeypatch):
    monkeypatch.setenv("SOURCE_CACHE_LIST", '["a"]')
    build = source_cache.per_environment(_EnvOnly)
    first = build()
    assert first.source_cache_list is not None
    first.source_cache_list.append("changed")
    assert build().source_cache_list == ["a"]


def test_a_cache_hit_keeps_the_case_switch_the_loader_made(monkeypatch):
    """pydantic-settings 2.16+ turns case-sensitive matching off on Windows while loading.

    The second, cached read must switch the source the same way, or upper-case
    names are looked up among lower-cased values (Windows nightly, audit writers
    in spawned processes used the working directory as the project).
    """

    def windows_loader(source):
        source.case_sensitive = False
        return {key.lower(): value for key, value in os.environ.items()}

    load = source_cache._cached_load_env_vars(windows_loader)
    monkeypatch.setenv("SOURCE_CACHE_CASE_PROBE", "value")

    class _Source:
        case_sensitive = True
        env_ignore_empty = False
        env_parse_none_str = None

    first, second = _Source(), _Source()
    assert load(first)["source_cache_case_probe"] == "value"
    assert first.case_sensitive is False
    assert load(second)["source_cache_case_probe"] == "value"
    assert second.case_sensitive is False


def test_phlo_yaml_env_counts_for_settings_that_read_only_the_environment(tmp_path, monkeypatch):
    class Typed(BaseSettings):
        model_config = SettingsConfigDict(case_sensitive=True)
        limit: int = Field(5, validation_alias="PHLO_TYPED_LIMIT")
        other: str = Field("default", validation_alias="NOT_OURS")

    monkeypatch.chdir(tmp_path)
    (tmp_path / "phlo.yaml").write_text("env: {PHLO_TYPED_LIMIT: 7, NOT_OURS: x}\n")
    cached = source_cache.per_environment(Typed)
    assert Typed().limit == cached().limit == 5
    try:
        use_project_env_in_commands()
        assert (Typed().limit, Typed().other, cached().limit) == (7, "default", 7)
        (tmp_path / "phlo.yaml").write_text("env: {PHLO_TYPED_LIMIT: 1000}\n")
        assert Typed().limit == cached().limit == 1000
        (tmp_path / ".phlo" / "overrides").mkdir(parents=True)
        (tmp_path / ".phlo" / ".gitignore").write_text(SHARED_LAYOUT_MARKER + "\n")
        (tmp_path / ".phlo" / "overrides" / ".env").write_text("PHLO_TYPED_LIMIT=9\n")
        assert Typed().limit == 9
        monkeypatch.setenv("PHLO_TYPED_LIMIT", "11")
        assert Typed().limit == cached().limit == 11
    finally:
        source_cache.fall_back_on(None)


def test_each_caller_gets_settings_of_its_own(monkeypatch):
    monkeypatch.setenv("SOURCE_CACHE_LIST", '["a"]')
    made = []

    def settings() -> _EnvOnly:
        made.append(1)
        return _EnvOnly()

    cached = source_cache.per_environment(settings)
    first = cached()
    first.source_cache_list.append("mine")
    first.source_cache_probe = "mine"

    second = cached()
    assert (second.source_cache_list, second.source_cache_probe) == (["a"], None)
    assert len(made) == 1
