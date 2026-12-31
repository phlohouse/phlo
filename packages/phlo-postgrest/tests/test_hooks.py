"""Unit tests for PostgREST lifecycle hooks.

Verifies schema reload signaling after configuration changes, psql subprocess
failure and nonzero-exit logging, and the schemas and grants anonymous callers get.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from click.testing import CliRunner


def test_reload_schema_notifies_postgrest(monkeypatch, tmp_path):
    """Schema reload should use PostgREST's NOTIFY channel."""
    from phlo_postgrest import hooks

    config_dir = tmp_path / ".phlo" / "postgrest" / "conf"
    config_dir.mkdir(parents=True)
    (config_dir / "postgrest.conf").write_text(
        'db-uri = "postgresql://phlo:secret@postgres:5432/phlo"\n'
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(hooks, "_resolve_container_name", lambda service: f"demo-{service}-1")

    captured = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        captured["env"] = kwargs["env"]

        class Result:
            returncode = 0
            stderr = ""

        return Result()

    monkeypatch.setattr(hooks.subprocess, "run", fake_run)

    hooks.reload_schema()

    assert captured["cmd"][:3] == ["docker", "exec", "-e"]
    # Everyone on the computer can read the arguments of a command.
    assert "PGPASSWORD" in captured["cmd"] and "secret" not in " ".join(captured["cmd"])
    assert captured["env"]["PGPASSWORD"] == "secret"
    assert "demo-postgres-1" in captured["cmd"]
    assert "NOTIFY pgrst, 'reload schema';" in captured["cmd"]


def test_run_psql_logs_subprocess_failures(monkeypatch):
    """Low-level subprocess failures should be logged before re-raising."""
    from phlo_postgrest import hooks

    captured = {}

    monkeypatch.setattr(hooks, "_resolve_container_name", lambda service: f"demo-{service}-1")
    monkeypatch.setattr(
        hooks.subprocess,
        "run",
        lambda *args, **kwargs: (_ for _ in ()).throw(subprocess.TimeoutExpired(args[0], 30)),
    )
    monkeypatch.setattr(
        hooks.logger,
        "exception",
        lambda event, **kwargs: captured.update({"event": event, **kwargs}),
    )

    try:
        hooks._run_psql("postgresql://phlo:secret@postgres:5432/phlo", "SELECT 1;")
    except subprocess.TimeoutExpired:
        pass
    else:
        raise AssertionError("TimeoutExpired was not re-raised")

    assert captured["event"] == "postgrest_schema_reload_psql_failed"
    assert captured["postgres_container"] == "demo-postgres-1"
    assert captured["database"] == "phlo"
    assert captured["db_user"] == "phlo"


def test_run_psql_logs_nonzero_exits(monkeypatch):
    """Failed psql exits should log structured context before raising."""
    from phlo_postgrest import hooks

    captured = {}

    monkeypatch.setattr(hooks, "_resolve_container_name", lambda service: f"demo-{service}-1")

    class Result:
        returncode = 1
        stderr = "first line\nsecond line\n"

    monkeypatch.setattr(hooks.subprocess, "run", lambda *args, **kwargs: Result())
    monkeypatch.setattr(
        hooks.logger,
        "error",
        lambda event, **kwargs: captured.update({"event": event, **kwargs}),
    )

    try:
        hooks._run_psql("postgresql://phlo:secret@postgres:5432/phlo", "SELECT 1;")
    except RuntimeError as exc:
        assert str(exc) == "psql failed: first line\nsecond line"
    else:
        raise AssertionError("RuntimeError was not raised")

    assert captured["event"] == "postgrest_schema_reload_psql_failed"
    assert captured["postgres_container"] == "demo-postgres-1"
    assert captured["database"] == "phlo"
    assert captured["db_user"] == "phlo"
    assert captured["return_code"] == 1
    assert captured["stderr_line_count"] == 2


def _write_config(tmp_path, anon_role: str) -> Path:
    config_dir = tmp_path / ".phlo" / "postgrest" / "conf"
    config_dir.mkdir(parents=True)
    config_file = config_dir / "postgrest.conf"
    config_file.write_text(
        'db-uri = "postgresql://phlo:secret@postgres:5432/phlo"\n'
        f'db-anon-role = "{anon_role}"\n'
        'db-schemas = "crm,phlo,polaris_schema,public"\n'
    )
    return config_file


def test_configure_schemas_exposes_published_marts_read_only(monkeypatch, tmp_path):
    """Anonymous callers must not act as the database owner or see internal schemas."""
    from phlo_postgrest import hooks

    config_file = _write_config(tmp_path, anon_role="anon")
    before = config_file.read_text()
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("POSTGRES_MART_SCHEMA", raising=False)
    statements: list[str] = []
    monkeypatch.setattr(hooks, "_run_psql", lambda db_uri, sql: statements.append(sql))

    hooks.configure_schemas()

    (sql,) = statements
    assert "CREATE ROLE anon NOLOGIN" in sql
    assert "GRANT SELECT ON ALL TABLES IN SCHEMA marts TO anon;" in sql
    assert "ALTER DEFAULT PRIVILEGES IN SCHEMA marts GRANT SELECT ON TABLES TO anon;" in sql
    for forbidden in ("INSERT", "UPDATE", "DELETE", "public", "polaris_schema"):
        assert forbidden not in sql
    assert not [line for line in sql.splitlines() if "GRANT" in line and "phlo" in line]
    # `phlo services add` writes the file again, so the setting must not live there.
    assert config_file.read_text() == before


def test_the_exposed_schemas_are_stored_in_the_database(monkeypatch, tmp_path):
    from phlo_postgrest import hooks

    _write_config(tmp_path, anon_role="web_nobody")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("POSTGRES_MART_SCHEMA", "serving")
    monkeypatch.setenv("POSTGRES_DB", "lake-house")
    statements: list[str] = []
    monkeypatch.setattr(hooks, "_run_psql", lambda db_uri, sql: statements.append(sql))

    hooks.configure_schemas()

    (sql,) = statements
    assert 'IN DATABASE "lake-house"' in sql
    assert "SET pgrst.db_schemas = 'serving,api'" in sql
    assert "NOTIFY pgrst, 'reload config'" in sql
    # The anonymous role stays whatever the (overridable) config file names.
    assert "db_anon_role" not in sql


def test_configure_schemas_rejects_an_unsafe_mart_schema(monkeypatch, tmp_path):
    """The mart schema is interpolated into SQL, so only plain identifiers pass."""
    from phlo_postgrest import hooks

    _write_config(tmp_path, anon_role="phlo")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("POSTGRES_MART_SCHEMA", "marts; DROP SCHEMA phlo")
    monkeypatch.setattr(hooks, "_run_psql", lambda db_uri, sql: pytest.fail("ran SQL"))

    with pytest.raises(ValueError, match="POSTGRES_MART_SCHEMA"):
        hooks.configure_schemas()


def test_configure_schemas_runs_as_the_project_postgres_user(monkeypatch, tmp_path):
    """Default privileges follow the role that publishes marts: POSTGRES_USER."""
    from phlo_postgrest import hooks

    _write_config(tmp_path, anon_role="phlo")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("POSTGRES_USER", "lake")
    monkeypatch.setenv("POSTGRES_DB", "lakehouse")
    uris: list[str] = []
    monkeypatch.setattr(hooks, "_run_psql", lambda db_uri, sql: uris.append(db_uri))

    hooks.configure_schemas()

    assert uris == ["postgresql://lake@postgres/lakehouse"]


def test_shipped_config_only_names_schemas_that_exist_on_a_fresh_database() -> None:
    """PostgREST is ready before the post_start hook creates the mart schemas."""
    from phlo_postgrest import hooks

    template = Path(hooks.__file__).parent / "conf" / "postgrest.conf"
    config = hooks._read_config_values(template)

    assert config["db-schemas"] == "public"


def test_a_postgres_that_is_a_process_is_asked_directly(monkeypatch, tmp_path):
    """Without containers for its own services, there is no container to run psql in."""
    from phlo_postgrest import hooks

    (tmp_path / "phlo.yaml").write_text("infrastructure: {container_backend: none}\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("POSTGRES_PORT", "10321")
    monkeypatch.setenv("POSTGRES_PASSWORD", "secret")
    connected = MagicMock()
    connect = MagicMock(return_value=connected)
    monkeypatch.setattr(hooks.psycopg2, "connect", connect)
    monkeypatch.setattr(hooks.subprocess, "run", MagicMock(side_effect=AssertionError))

    hooks._run_psql("postgresql://phlo:other@postgres:5432/shop", "SELECT 1;")

    connect.assert_called_once_with(
        host="127.0.0.1", port=10321, dbname="shop", user="phlo", password="secret"
    )
    connected.cursor().__enter__().execute.assert_called_once_with("SELECT 1;")
    connected.close.assert_called_once_with()


def test_a_setting_is_read_as_postgrest_reads_it(tmp_path):
    from phlo_postgrest import hooks

    config = tmp_path / "postgrest.conf"
    config.write_text(
        "# a comment\n\nnot a setting\n"
        'db-uri = "postgresql://phlo:a#b@postgres/phlo" # the database\n'
        "db-anon-role = 'anon'\n"
        "server-port = 3000 # inside the container\n"
    )

    assert hooks._read_config_values(config) == {
        "db-uri": "postgresql://phlo:a#b@postgres/phlo",
        "db-anon-role": "anon",
        "server-port": "3000",
    }
    assert hooks._read_config_values(tmp_path / "missing.conf") == {}


@pytest.mark.parametrize("uri", ["postgresql://postgres/phlo", "postgresql://phlo@postgres"])
def test_nothing_runs_without_a_user_and_a_database(monkeypatch, uri):
    from phlo_postgrest import hooks

    monkeypatch.setattr(hooks.subprocess, "run", MagicMock(side_effect=AssertionError))
    with pytest.raises(ValueError, match="username and database"):
        hooks._run_psql(uri, "SELECT 1;")


def test_a_project_without_postgrest_has_nothing_to_configure(monkeypatch, tmp_path):
    from phlo_postgrest import hooks

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(hooks, "_run_psql", lambda *_: pytest.fail("ran SQL"))
    hooks.configure_schemas()

    with pytest.raises(FileNotFoundError):
        hooks.reload_schema()
    config_file = _write_config(tmp_path, anon_role="anon")
    config_file.write_text("db-schemas = public\n")
    with pytest.raises(ValueError, match="db-uri"):
        hooks.reload_schema()


def test_the_commands_say_what_happened_or_what_to_run(monkeypatch, tmp_path):
    from phlo_postgrest import cli

    asked: list[dict] = []
    monkeypatch.setattr(cli, "reload_schema", lambda: None)
    monkeypatch.setattr(cli, "generate_views", lambda **given: asked.append(given) or "SELECT 1")

    def run(*arguments):
        return CliRunner().invoke(cli.postgrest, list(arguments))

    assert "Asked PostgREST to read the schema again" in run("reload-schema").output
    assert json.loads(run("reload-schema", "--json").stdout)["data"] == {"reload_requested": True}
    assert run("generate-views").output == "SELECT 1\n"
    assert run("generate-views", "--apply", "--models", "mrt_*").output == ""
    assert (asked[-1]["apply"], asked[-1]["models"], asked[-1]["verbose"]) == (True, "mrt_*", True)
    said = json.loads(run("generate-views", "--json", "--schema", "web").stdout)["data"]
    assert said == {"applied": False, "output": None, "schema": "web", "sql": "SELECT 1"}

    def refuse(**_given):
        raise RuntimeError("password=hunter2")

    monkeypatch.setattr(cli, "reload_schema", refuse)
    monkeypatch.setattr(cli, "generate_views", refuse)
    for command in ("reload-schema", "generate-views"):
        refused = run(command)
        assert refused.exit_code == 1
        assert "Error: could not" in refused.output and "hunter2" not in refused.output
