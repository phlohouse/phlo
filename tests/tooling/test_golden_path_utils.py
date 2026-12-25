"""Unit tests for golden-path runner utility functions.

Tests pure functions from scripts/golden_path_common.py — the harness layer
shared by run_golden_path.py and release_golden_path.py — without requiring
Docker or running infrastructure.
"""

import importlib.util
import sys
from pathlib import Path
from typing import Any, cast

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]

# Import the shared harness module
_spec = importlib.util.spec_from_file_location(
    "golden_path_common",
    REPO_ROOT / "scripts" / "golden_path_common.py",
)
assert _spec and _spec.loader
_mod = importlib.util.module_from_spec(_spec)
sys.modules["golden_path_common"] = _mod
_spec.loader.exec_module(_mod)
_mod_any = cast(Any, _mod)

force_remove_directory = _mod_any.force_remove_directory
find_available_port = _mod_any.find_available_port
extract_openmetadata_token = _mod_any.extract_openmetadata_token
read_env_file = _mod_any.read_env_file
upsert_env_file = _mod_any.upsert_env_file
write_file = _mod_any.write_file
cleanup_phlo_containers = getattr(_mod_any, "cleanup_phlo_containers", None)


class TestForceRemoveDirectory:
    """Tests for `force_remove_directory`."""

    def test_returns_true_for_nonexistent(self, tmp_path: Path) -> None:
        """Verify missing directories are treated as successfully removed."""
        assert force_remove_directory(tmp_path / "nope") is True

    def test_removes_existing_directory(self, tmp_path: Path) -> None:
        """Verify existing directories are deleted."""
        target = tmp_path / "subdir"
        target.mkdir()
        (target / "file.txt").write_text("data")
        assert force_remove_directory(target) is True
        assert not target.exists()


class TestFindAvailablePort:
    """Tests for `find_available_port`."""

    def test_returns_port_when_available(self) -> None:
        """Verify an available port is returned within the search window."""
        port = find_available_port(49200, max_tries=5)
        assert port is not None
        assert 49200 <= port < 49205

    def test_returns_none_when_exhausted(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Verify `None` is returned when all probed ports are unavailable."""
        monkeypatch.setattr(_mod._core, "check_port_in_use", lambda _port: True)
        assert find_available_port(9000, max_tries=3) is None


class TestCleanupPhloContainers:
    """Tests for scoped Docker cleanup."""

    def test_stops_and_removes_only_filtered_phlo_containers(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Verify cleanup uses filtered IDs rather than shelling over all containers."""
        calls: list[tuple[list[str] | str, bool]] = []

        def fake_run(cmd: list[str] | str, **kwargs: object) -> object:
            calls.append((cmd, bool(kwargs.get("shell"))))
            if cmd == ["docker", "ps", "-aq", "--filter", "name=phlo"]:
                return type("Result", (), {"stdout": "phlo-1\nphlo-2\n", "returncode": 0})()
            return type("Result", (), {"stdout": "", "returncode": 0})()

        monkeypatch.setattr(_mod.subprocess, "run", fake_run)

        assert callable(cleanup_phlo_containers)
        assert cleanup_phlo_containers() == 2

        assert calls == [
            (["docker", "ps", "-aq", "--filter", "name=phlo"], False),
            (["docker", "stop", "phlo-1", "phlo-2"], False),
            (["docker", "rm", "phlo-1", "phlo-2"], False),
        ]


class TestExtractOpenmetadataToken:
    """Tests for `extract_openmetadata_token`."""

    def test_extracts_access_token(self) -> None:
        """Verify direct `accessToken` values are extracted."""
        assert extract_openmetadata_token({"accessToken": "abc123"}) == "abc123"

    def test_extracts_jwt_token(self) -> None:
        """Verify direct `jwtToken` values are extracted."""
        assert extract_openmetadata_token({"jwtToken": "jwt-val"}) == "jwt-val"

    def test_extracts_nested_token(self) -> None:
        """Verify tokens nested inside dictionaries are extracted."""
        payload = {"data": {"accessToken": "nested-tok"}}
        assert extract_openmetadata_token(payload) == "nested-tok"

    def test_returns_none_for_empty(self) -> None:
        """Verify empty payloads return `None`."""
        assert extract_openmetadata_token({}) is None
        assert extract_openmetadata_token([]) is None

    def test_extracts_from_list(self) -> None:
        """Verify token extraction works for list payloads."""
        assert extract_openmetadata_token([{"token": "list-tok"}]) == "list-tok"


class TestReadEnvFile:
    """Tests for `read_env_file`."""

    def test_parses_key_value_pairs(self, tmp_path: Path) -> None:
        """Verify key-value pairs are parsed from env files."""
        env_file = tmp_path / ".env"
        env_file.write_text("FOO=bar\nBAZ=qux\n")
        result = read_env_file(env_file)
        assert result == {"FOO": "bar", "BAZ": "qux"}

    def test_ignores_comments_and_blanks(self, tmp_path: Path) -> None:
        """Verify comments and blank lines are ignored."""
        env_file = tmp_path / ".env"
        env_file.write_text("# comment\n\nKEY=val\n")
        result = read_env_file(env_file)
        assert result == {"KEY": "val"}

    def test_handles_equals_in_value(self, tmp_path: Path) -> None:
        """Verify values can include `=` characters."""
        env_file = tmp_path / ".env"
        env_file.write_text("DSN=postgres://u:p@host/db?opt=1\n")
        result = read_env_file(env_file)
        assert result["DSN"] == "postgres://u:p@host/db?opt=1"


class TestUpsertEnvFile:
    """Tests for `upsert_env_file`."""

    def test_creates_new_file(self, tmp_path: Path) -> None:
        """Verify upsert creates files when absent."""
        env_file = tmp_path / ".env"
        upsert_env_file(env_file, {"A": "1", "B": "2"})
        result = read_env_file(env_file)
        assert result == {"A": "1", "B": "2"}

    def test_updates_existing_key(self, tmp_path: Path) -> None:
        """Verify existing keys are updated in-place."""
        env_file = tmp_path / ".env"
        env_file.write_text("X=old\nY=keep\n")
        upsert_env_file(env_file, {"X": "new"})
        result = read_env_file(env_file)
        assert result == {"X": "new", "Y": "keep"}

    def test_appends_new_key(self, tmp_path: Path) -> None:
        """Verify new keys are appended when missing."""
        env_file = tmp_path / ".env"
        env_file.write_text("X=1\n")
        upsert_env_file(env_file, {"Z": "3"})
        result = read_env_file(env_file)
        assert result == {"X": "1", "Z": "3"}

    def test_preserves_comments(self, tmp_path: Path) -> None:
        """Verify existing comments remain after updates."""
        env_file = tmp_path / ".env"
        env_file.write_text("# header\nA=1\n")
        upsert_env_file(env_file, {"A": "2"})
        content = env_file.read_text()
        assert "# header" in content


class TestWriteFile:
    """Tests for `write_file`."""

    def test_creates_file_and_parents(self, tmp_path: Path) -> None:
        """Verify file writes create parent directories as needed."""
        target = tmp_path / "deep" / "nested" / "file.txt"
        write_file(target, "hello")
        assert target.read_text() == "hello"


def test_secrets_exec_prefix_follows_what_compose_needs(tmp_path: Path) -> None:
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    compose = phlo_dir / "docker-compose.yml"
    phlo = ["phlo"]

    # A project generated by an earlier release reads its plaintext file directly.
    compose.write_text("secrets:\n  env:\n    file: ./secrets/.env\n")
    assert _mod.secrets_exec_prefix(phlo_dir, phlo) == []

    # The current generator takes the project's secrets from PHLO_PROJECT_SECRETS.
    compose.write_text("secrets:\n  env:\n    environment: PHLO_PROJECT_SECRETS\n")
    assert _mod.secrets_exec_prefix(phlo_dir, phlo) == ["phlo", "secrets", "exec", "--"]

    compose.unlink()
    (phlo_dir / "secrets.sops.env").write_text("")
    assert _mod.secrets_exec_prefix(phlo_dir, phlo) == ["phlo", "secrets", "exec", "--"]


def test_exported_secrets_are_read_as_phlo_writes_them(tmp_path: Path) -> None:
    from phlo.config.dotenv import text_of

    values = {"TOKENS": '{"token": {"subject": "reader"}}', "PASSWORD": "it's #1", "PLAIN": "x"}
    exported = tmp_path / "exported"
    exported.write_text("".join(f"{name}={text_of(value)}\n" for name, value in values.items()))

    assert _mod.decrypted_secrets(tmp_path / ".phlo", ["sh", "-c", f"cat {exported}"]) == values
