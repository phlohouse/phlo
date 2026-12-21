"""Tests for Superset hooks configuration.

Pins the precedence rules: explicit env config wins, then query-engine
capability metadata, then settings defaults. URI resolution failure or missing
admin credentials never raises — the hook logs and skips registration.
"""

from __future__ import annotations

import re
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from phlo_superset import hooks


def test_superset_auth_provider_defaults(monkeypatch) -> None:
    """Login provider should default cleanly when unset."""
    monkeypatch.delenv("SUPERSET_AUTH_PROVIDER", raising=False)

    assert hooks._superset_auth_provider() == "db"


def test_superset_database_name_is_configurable(monkeypatch) -> None:
    """Displayed database name should come from configuration when set."""
    monkeypatch.setenv("SUPERSET_DATABASE_NAME", "analytics")

    assert hooks._superset_database_name() == "analytics"


def test_superset_database_name_uses_query_engine_metadata(monkeypatch) -> None:
    """Database name should fall back to query-engine catalog metadata."""
    monkeypatch.delenv("SUPERSET_DATABASE_NAME", raising=False)
    monkeypatch.delenv("SUPERSET_QUERY_ENGINE", raising=False)
    monkeypatch.setattr(hooks, "discover_capabilities", lambda: None)
    monkeypatch.setattr(
        hooks,
        "resolve_capability",
        lambda kind, name=None: type(
            "Resolution", (), {"metadata": {"default_catalog": "iceberg"}}
        )(),
    )

    assert hooks._superset_database_name() == "iceberg"


def test_superset_database_uri_prefers_explicit_config(monkeypatch) -> None:
    """Explicit SQLAlchemy URI should bypass capability discovery."""
    monkeypatch.setenv("SUPERSET_DATABASE_URI", "duckdb:///warehouse.duckdb")

    assert hooks._configured_database_uri() == "duckdb:///warehouse.duckdb"


def test_superset_database_uri_can_be_derived_from_query_engine_metadata(monkeypatch) -> None:
    """Capability metadata should provide a query-engine-neutral database URI."""
    monkeypatch.delenv("SUPERSET_DATABASE_URI", raising=False)
    monkeypatch.setattr(hooks, "discover_capabilities", lambda: None)
    monkeypatch.setattr(
        hooks,
        "resolve_capability",
        lambda capability, name=None: SimpleNamespace(
            metadata={
                "sqlalchemy_uri_template": "trino://{host}:{port}/{default_catalog}",
                "host": "trino",
                "port": 8080,
                "default_catalog": "analytics",
            }
        ),
    )

    assert hooks._discover_query_engine_database_uri() == "trino://trino:8080/analytics"


def test_superset_database_uri_fails_without_config_or_metadata(monkeypatch) -> None:
    """Superset setup should fail clearly when no neutral database URI can be resolved."""
    monkeypatch.delenv("SUPERSET_DATABASE_URI", raising=False)
    monkeypatch.setattr(hooks, "discover_capabilities", lambda: None)
    monkeypatch.setattr(hooks, "resolve_capability", lambda capability, name=None: None)

    with pytest.raises(RuntimeError, match="SUPERSET_DATABASE_URI"):
        hooks._discover_query_engine_database_uri()


def test_superset_admin_credentials_fall_back_to_settings(monkeypatch, tmp_path) -> None:
    """Missing configuration must not resolve to a known admin password."""
    monkeypatch.delenv("SUPERSET_ADMIN_USER", raising=False)
    monkeypatch.delenv("SUPERSET_ADMIN_PASSWORD", raising=False)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    hooks.get_settings.cache_clear()

    assert hooks._superset_admin_credentials() == ("admin", "")


def test_add_query_engine_database_handles_database_uri_resolution_failure(monkeypatch) -> None:
    """Hook should log and return when no database URI can be resolved."""
    monkeypatch.setenv("SUPERSET_ADMIN_USER", "test-admin")
    monkeypatch.setenv("SUPERSET_ADMIN_PASSWORD", "test-password")
    session = Mock()
    session.headers = {}
    login_response = Mock()
    login_response.raise_for_status.return_value = None
    login_response.json.return_value = {"access_token": "token"}
    csrf_response = Mock()
    csrf_response.json.return_value = {"result": "csrf"}
    list_response = Mock()
    list_response.json.return_value = {"result": []}
    session.post.return_value = login_response
    session.get.side_effect = [csrf_response, list_response]

    monkeypatch.setattr(
        hooks.requests, "get", lambda *_args, **_kwargs: SimpleNamespace(status_code=200)
    )
    monkeypatch.setattr(hooks.requests, "Session", lambda: session)
    monkeypatch.setattr(hooks, "_superset_database_name", lambda: "analytics")
    monkeypatch.setattr(hooks, "_configured_database_uri", lambda: None)
    monkeypatch.setattr(
        hooks,
        "_discover_query_engine_database_uri",
        lambda: (_ for _ in ()).throw(RuntimeError("missing uri metadata")),
    )

    # The failure is reported, so `phlo services start` can warn about it.
    assert hooks.add_query_engine_database() is False

    assert session.post.call_count == 1


def test_add_query_engine_database_uses_settings_when_env_missing(monkeypatch, tmp_path) -> None:
    """Hook startup should use the saved secret when process env vars are absent."""
    monkeypatch.delenv("SUPERSET_ADMIN_USER", raising=False)
    monkeypatch.delenv("SUPERSET_ADMIN_PASSWORD", raising=False)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    secrets_dir = tmp_path / ".phlo" / "secrets"
    secrets_dir.mkdir(parents=True)
    (secrets_dir / ".env").write_text("SUPERSET_ADMIN_PASSWORD=saved-secret\n")
    hooks.get_settings.cache_clear()
    session = Mock()
    session.headers = {}
    login_response = Mock()
    login_response.raise_for_status.return_value = None
    login_response.json.return_value = {"access_token": "token"}
    csrf_response = Mock()
    csrf_response.json.return_value = {"result": "csrf"}
    list_response = Mock()
    list_response.json.return_value = {"result": []}
    create_response = Mock()
    create_response.raise_for_status.return_value = None
    session.post.side_effect = [login_response, create_response]
    session.get.side_effect = [csrf_response, list_response]

    monkeypatch.setattr(
        hooks.requests, "get", lambda *_args, **_kwargs: SimpleNamespace(status_code=200)
    )
    monkeypatch.setattr(hooks.requests, "Session", lambda: session)
    monkeypatch.setattr(hooks, "_superset_database_name", lambda: "analytics")
    monkeypatch.setattr(hooks, "_configured_database_uri", lambda: "trino://trino:8080/iceberg")

    hooks.add_query_engine_database()

    assert session.post.call_args_list[0].kwargs["json"]["username"] == "admin"
    assert session.post.call_args_list[0].kwargs["json"]["password"] == "saved-secret"


def test_add_query_engine_database_returns_when_admin_credentials_missing(monkeypatch) -> None:
    """Hook should preserve its no-raise contract when credentials are missing."""
    monkeypatch.delenv("SUPERSET_ADMIN_USER", raising=False)
    monkeypatch.delenv("SUPERSET_ADMIN_PASSWORD", raising=False)
    monkeypatch.setattr(
        hooks,
        "get_settings",
        lambda: SimpleNamespace(superset_admin_user="", superset_admin_password=""),
    )
    session_factory = Mock()
    monkeypatch.setattr(hooks.requests, "Session", session_factory)

    hooks.add_query_engine_database()

    session_factory.assert_not_called()


def test_the_manifest_registers_a_read_only_connection_on_the_service_network() -> None:
    """The hook runs on the host, but Superset connects from its container."""
    from pathlib import Path

    import yaml

    manifest = yaml.safe_load(
        (Path(hooks.__file__).parent / "service.yaml").read_text(encoding="utf-8")
    )
    hook, publish = manifest["hooks"]["post_start"]
    # Publishing semantic models runs after the database it points at exists.
    assert publish["command"][-1] == "publish-semantic-models"
    assert (
        publish["environment"]["SUPERSET_DATABASE_NAME"]
        == hook["environment"]["SUPERSET_DATABASE_NAME"]
    )
    assert hook["environment"]["SUPERSET_DATABASE_URI"] == "trino://superset@trino:8080/iceberg"
    assert "SUPERSET_URL" not in hook["environment"]
    # The upstream image has no Trino driver; the container installs a pinned one.
    command = manifest["compose"]["command"]
    pins = re.findall(r"([a-z][a-z0-9-]*)==([0-9.]+)", command)
    assert dict(pins)["trino"]
    # orjson 3.12+ carries PYSEC-2026-4404; phlo holds it below 3.12 everywhere.
    assert tuple(int(part) for part in dict(pins)["orjson"].split(".")[:2]) < (3, 12)
    # The install is skipped only when a stamp naming every current pin exists,
    # so a volume installed with older pins gets the new ones.
    stamp = "/app/superset_home/drivers/.pins-" + "-".join(f"{n}-{v}" for n, v in pins)
    assert command.count(f"test -f {stamp} ||") == 1
    assert f"touch {stamp}" in command
    assert "rm -rf /app/superset_home/drivers" in command
    assert manifest["compose"]["environment"]["PYTHONPATH"] == "/app/superset_home/drivers"


def test_the_connection_is_synchronous_and_read_only(monkeypatch) -> None:
    monkeypatch.setenv("SUPERSET_ADMIN_USER", "test-admin")
    monkeypatch.setenv("SUPERSET_ADMIN_PASSWORD", "test-password")
    monkeypatch.setenv("SUPERSET_URL", "http://superset.test")
    session = Mock()
    session.headers = {}
    ok = Mock()
    ok.raise_for_status.return_value = None
    ok.json.return_value = {"access_token": "token", "result": []}
    session.post.return_value = ok
    session.get.return_value = ok
    monkeypatch.setattr(
        hooks.requests, "get", lambda *_args, **_kwargs: SimpleNamespace(status_code=200)
    )
    monkeypatch.setattr(hooks.requests, "Session", lambda: session)
    monkeypatch.setattr(hooks, "_superset_database_name", lambda: "iceberg")
    monkeypatch.setattr(hooks, "_configured_database_uri", lambda: "trino://superset@trino:8080/x")

    assert hooks.add_query_engine_database() is True

    payload = session.post.call_args_list[-1].kwargs["json"]
    assert payload["allow_run_async"] is False
    assert payload["allow_dml"] is False
    assert payload["allow_ctas"] is False
    assert payload["allow_cvas"] is False


def _signed_in(monkeypatch, *, health: object = None) -> Mock:
    """A Superset that answers health checks and accepts the admin login."""
    monkeypatch.setenv("SUPERSET_ADMIN_USER", "test-admin")
    monkeypatch.setenv("SUPERSET_ADMIN_PASSWORD", "test-password")
    monkeypatch.setenv("SUPERSET_URL", "http://superset.test")
    # A module-local clock: patching time.sleep itself would leak process-wide.
    clock = SimpleNamespace(sleep=lambda _seconds: None, perf_counter=time.perf_counter)
    monkeypatch.setattr(hooks, "time", clock)
    monkeypatch.setattr(
        hooks.requests,
        "get",
        health or (lambda *_args, **_kwargs: SimpleNamespace(status_code=200)),
    )
    session = Mock()
    session.headers = {}
    ok = Mock()
    ok.raise_for_status.return_value = None
    ok.json.return_value = {"access_token": "token", "result": []}
    session.post.return_value = ok
    session.get.return_value = ok
    monkeypatch.setattr(hooks.requests, "Session", lambda: session)
    monkeypatch.setattr(hooks, "_superset_database_name", lambda: "iceberg")
    monkeypatch.setattr(hooks, "_configured_database_uri", lambda: "trino://superset@trino:8080/x")
    return session


def test_an_unreachable_superset_fails_the_hook(monkeypatch) -> None:
    """A Superset that never answers its health check is a failure, not a skip."""

    def down(*_args, **_kwargs):
        raise hooks.requests.ConnectionError("refused")

    session = _signed_in(monkeypatch, health=down)

    assert hooks.add_query_engine_database() is False
    session.post.assert_not_called()


def test_a_refused_login_fails_the_hook(monkeypatch) -> None:
    session = _signed_in(monkeypatch)
    session.post.return_value.raise_for_status.side_effect = hooks.requests.HTTPError("401")

    assert hooks.add_query_engine_database() is False


def test_an_already_registered_database_is_not_created_twice(monkeypatch) -> None:
    session = _signed_in(monkeypatch)
    session.get.return_value.json.return_value = {
        "access_token": "token",
        "result": [{"database_name": "iceberg", "id": 7}],
    }

    assert hooks.add_query_engine_database() is True
    # Only the login was posted; no second connection was created.
    assert session.post.call_count == 1


def test_a_rejected_connection_fails_the_hook(monkeypatch) -> None:
    session = _signed_in(monkeypatch)
    login = Mock()
    login.raise_for_status.return_value = None
    login.json.return_value = {"access_token": "token"}
    rejected = Mock()
    rejected.raise_for_status.side_effect = hooks.requests.HTTPError("422")
    session.post.side_effect = [login, rejected]

    assert hooks.add_query_engine_database() is False


def test_an_unresolvable_database_name_fails_the_hook(monkeypatch) -> None:
    _signed_in(monkeypatch)

    def unresolved():
        raise RuntimeError("no query engine")

    monkeypatch.setattr(hooks, "_superset_database_name", unresolved)

    assert hooks.add_query_engine_database() is False


def test_an_existing_connection_is_brought_up_to_date(monkeypatch) -> None:
    """Turning TLS or query sign-in on later updates the registered connection."""
    session = _signed_in(monkeypatch)
    session.get.return_value.json.return_value = {
        "access_token": "token",
        "result": [{"database_name": "iceberg", "id": 7}],
    }

    assert hooks.add_query_engine_database() is True
    assert session.put.call_args.args[0].endswith("/api/v1/database/7")


def _project_env(monkeypatch, **env: str) -> None:
    monkeypatch.setattr(hooks, "load_project_env", lambda: dict(env))


def test_the_stack_trino_is_reached_over_https_and_signed_in(monkeypatch) -> None:
    _project_env(
        monkeypatch,
        PHLO_TLS_ENABLED="true",
        PHLO_QUERY_AUTH="true",
        SUPERSET_TRINO_PASSWORD="p@ss/word-1234567",
    )

    uri, extra = hooks._stack_connection("trino://superset@trino:8080/iceberg")

    assert uri == "trino://superset:p%40ss%2Fword-1234567@trino:8080/iceberg"
    assert extra["engine_params"]["connect_args"] == {
        "http_scheme": "https",
        "verify": "/etc/phlo/tls/ca-bundle.crt",
    }
    assert hooks._masked(uri) == "trino://superset:***@trino:8080/iceberg"


def test_sign_in_without_the_password_names_the_fix(monkeypatch) -> None:
    _project_env(monkeypatch, PHLO_TLS_ENABLED="true", PHLO_QUERY_AUTH="true")

    with pytest.raises(RuntimeError, match="SUPERSET_TRINO_PASSWORD"):
        hooks._stack_connection("trino://superset@trino:8080/iceberg")


def test_other_databases_are_left_untouched(monkeypatch) -> None:
    _project_env(monkeypatch, PHLO_TLS_ENABLED="true", PHLO_QUERY_AUTH="true")

    uri, extra = hooks._stack_connection("postgresql://u@postgres:5432/db")

    assert uri == "postgresql://u@postgres:5432/db"
    assert "engine_params" not in extra
