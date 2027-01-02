"""A fresh lakehouse works without hand-set settings: actions, sign-in, upgrades."""

from __future__ import annotations

import errno
import socket
from dataclasses import replace
from pathlib import Path

import click
import pytest
import yaml

from phlo.cli.commands.services import init as init_module
from phlo.cli.commands.services import start as start_module
from phlo.cli.commands.services import utils as utils_module
from phlo.cli.commands.services.ports import _is_host_port_available
from phlo.cli.commands.services.preflight import prepare_observatory_start
from phlo.cli.commands.services.upgrade import _bake_derived_defaults
from phlo.cli.commands.services.utils import (
    apply_action_defaults,
    apply_notebook_defaults,
    grant_dev_access,
)
from phlo.infrastructure.sign_in import local_subject
from phlo.plugins.compose.env import (
    generate_local_secret,
    missing_generated_secrets,
    render_env,
)
from tests.support import FakeDiscovery, _service

pytestmark = pytest.mark.usefixtures("installed_once")

# The default stack's data providers (each capability's family default).
DEFAULT_API_EXTRAS = "iceberg,nessie,trino"

API = _service("phlo-api")
DAGSTER = _service("dagster")
DAEMON = _service("dagster-daemon")
KERNELS = _service("phlo-notebook-kernels")


def test_generated_single_api_stack_turns_actions_on() -> None:
    """Verify the assertions that hold for the generated stack are recorded."""
    result = apply_action_defaults([API, DAGSTER, DAEMON], {})
    assert result["PHLO_V1_ACTIONS_SINGLE_REPLICA"] == "1"
    assert result["PHLO_V1_ACTIONS_SINGLE_PROCESS"] == "1"
    assert result["PHLO_V1_ACTIONS_REF_TAG_CONTRACT"] == "1"


def test_the_ref_tag_contract_follows_the_active_orchestrator(monkeypatch) -> None:
    """Verify the orchestrator, not a service name in phlo, declares the ref/tag contract."""
    import phlo.orchestrators.selection as selection

    class Airflowish:
        def run_ref_tag_services(self) -> frozenset[str]:
            return frozenset({"airflow", "airflow-scheduler"})

    monkeypatch.setattr(selection, "get_active_orchestrator", lambda name=None: Airflowish())
    stack = [API, _service("airflow"), _service("airflow-scheduler")]
    assert apply_action_defaults(stack, {})["PHLO_V1_ACTIONS_REF_TAG_CONTRACT"] == "1"
    assert "PHLO_V1_ACTIONS_REF_TAG_CONTRACT" not in apply_action_defaults(
        [API, DAGSTER, DAEMON], {}
    )


def test_more_api_workers_keep_the_single_process_assertion_off() -> None:
    """Verify a raised WEB_CONCURRENCY or shared controls are never overridden."""
    workers = apply_action_defaults([API, DAGSTER, DAEMON], {"WEB_CONCURRENCY": "4"})
    assert "PHLO_V1_ACTIONS_SINGLE_PROCESS" not in workers
    shared = apply_action_defaults(
        [API], {"PHLO_API_OPERATION_CONTROLS_DB_URL": "postgresql://controls"}
    )
    assert "PHLO_V1_ACTIONS_SINGLE_REPLICA" not in shared
    assert "PHLO_V1_ACTIONS_REF_TAG_CONTRACT" not in shared
    explicit = apply_action_defaults([API], {"PHLO_V1_ACTIONS_SINGLE_REPLICA": "0"})
    assert explicit["PHLO_V1_ACTIONS_SINGLE_REPLICA"] == "0"


def test_without_the_api_nothing_is_asserted() -> None:
    """Verify a stack without phlo-api gets no API settings."""
    assert apply_action_defaults([DAGSTER, DAEMON], {}) == {}


def test_notebooks_keep_the_default_providers(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify adding notebooks does not drop the default API providers."""
    monkeypatch.setattr(utils_module, "installed_query_engines", lambda: ())
    monkeypatch.setattr(utils_module, "installed_authoring_providers", lambda: ())
    monkeypatch.setattr(utils_module, "installed_api_plugins", lambda: ())
    result = apply_notebook_defaults([API, KERNELS], {})
    assert result["PHLO_API_EXTRAS"] == f"{DEFAULT_API_EXTRAS},notebooks"


def test_installed_query_engines_reach_the_api_image(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify a second installed engine (DuckDB next to Trino) gets its API extra."""
    monkeypatch.setattr(utils_module, "installed_query_engines", lambda: ("duckdb", "trino"))
    monkeypatch.setattr(utils_module, "installed_authoring_providers", lambda: ())
    monkeypatch.setattr(utils_module, "installed_api_plugins", lambda: ())
    result = apply_notebook_defaults([API], {})
    assert result["PHLO_API_EXTRAS"] == f"{DEFAULT_API_EXTRAS},duckdb"


def test_installed_authoring_providers_reach_the_api_image(monkeypatch: pytest.MonkeyPatch) -> None:
    """An installed ingestion package's source kinds reach the Sources page."""
    monkeypatch.setattr(utils_module, "installed_query_engines", lambda: ())
    monkeypatch.setattr(utils_module, "installed_authoring_providers", lambda: ("dlt", "sling"))
    monkeypatch.setattr(utils_module, "installed_api_plugins", lambda: ())
    result = apply_notebook_defaults([API], {})
    assert result["PHLO_API_EXTRAS"] == f"{DEFAULT_API_EXTRAS},dlt,sling"


def test_workspace_ingestion_providers_are_discovered() -> None:
    """The workspace installs phlo-dlt and phlo-sling; each has an API extra."""
    assert {"dlt", "sling"} <= set(utils_module.installed_authoring_providers())


def test_a_service_the_api_has_an_extra_for_reaches_the_api_image(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Running ClickStack gives the API its provider; an unrelated service adds nothing."""
    monkeypatch.setattr(utils_module, "installed_query_engines", lambda: ())
    monkeypatch.setattr(utils_module, "installed_authoring_providers", lambda: ())
    monkeypatch.setattr(utils_module, "installed_api_plugins", lambda: ())
    clickstack = _service("clickstack")
    hasura = _service("hasura")

    result = apply_notebook_defaults([API, clickstack, hasura], {})
    assert result["PHLO_API_EXTRAS"] == f"{DEFAULT_API_EXTRAS},clickstack"
    plain = apply_notebook_defaults([API, hasura], {})
    assert plain["PHLO_API_EXTRAS"] == DEFAULT_API_EXTRAS

    with_notebooks = apply_notebook_defaults([API, KERNELS, clickstack], {})
    assert with_notebooks["PHLO_API_EXTRAS"] == f"{DEFAULT_API_EXTRAS},clickstack,notebooks"


def test_an_installed_profile_service_brings_its_extra_only_once_enabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Installed profile services are all rendered; only the enabled ones run."""
    monkeypatch.setattr(utils_module, "installed_query_engines", lambda: ())
    monkeypatch.setattr(utils_module, "installed_authoring_providers", lambda: ())
    monkeypatch.setattr(utils_module, "installed_api_plugins", lambda: ())
    clickstack = replace(_service("clickstack"), profile="observability")

    idle = apply_notebook_defaults([API, KERNELS, clickstack], {}, {"services": {}})
    assert idle["PHLO_API_EXTRAS"] == f"{DEFAULT_API_EXTRAS},notebooks"

    enabled = apply_notebook_defaults(
        [API, KERNELS, clickstack], {}, {"services": {"enabled": ["clickstack"]}}
    )
    assert enabled["PHLO_API_EXTRAS"] == f"{DEFAULT_API_EXTRAS},clickstack,notebooks"
    assert utils_module.selected_service_extras([clickstack]) == ("clickstack",)


def test_the_orchestrator_and_object_store_services_bring_their_extras(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Dagster and MinIO reach the API image as services, not from a list in phlo."""
    monkeypatch.setattr(utils_module, "installed_query_engines", lambda: ())
    monkeypatch.setattr(utils_module, "installed_authoring_providers", lambda: ("dlt",))
    monkeypatch.setattr(utils_module, "installed_api_plugins", lambda: ())
    result = apply_notebook_defaults([API, DAGSTER, _service("minio")], {})
    assert result["PHLO_API_EXTRAS"] == f"{DEFAULT_API_EXTRAS},dlt,dagster,minio"


def test_service_extras_need_phlo_api_metadata(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without phlo-api installed there are no extras to choose from."""
    import importlib.metadata

    def missing(name: str) -> None:
        raise importlib.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(importlib.metadata, "metadata", missing)
    clickstack = _service("clickstack")
    assert utils_module.selected_service_extras([clickstack]) == ()


def test_dev_identity_can_operate_its_own_lakehouse(tmp_path: Path) -> None:
    """Verify the generated dev identity gains the local operator actions.

    It is the admin of its own lakehouse: the host's short list, people, programs and settings.
    """
    path = tmp_path / "access" / "policies.yaml"
    path.parent.mkdir(parents=True)
    path.write_text(
        yaml.safe_dump({"policies": [{"policy_id": "observatory-dev-discovery"}]}),
        encoding="utf-8",
    )
    assert grant_dev_access(tmp_path, [API], ["sandbox"]) is True
    policies = yaml.safe_load(path.read_text(encoding="utf-8"))["policies"]
    actions = {policy.get("action") for policy in policies}
    assert {"asset.execute", "asset.manage", "catalog.manage", "run.manage"} <= actions
    managed = {
        policy["resource"]["type"] for policy in policies if policy.get("action") == "admin.manage"
    }
    assert managed == {"host", "admin", "member", "service_account"}
    assert "settings.manage" not in actions


def test_dev_identity_can_write_source_pipelines_into_its_project(tmp_path: Path) -> None:
    """The Sources page writes reviewed pipeline files; only the project resource opens."""
    path = tmp_path / "access" / "policies.yaml"
    path.parent.mkdir(parents=True)
    path.write_text(
        yaml.safe_dump({"policies": [{"policy_id": "observatory-dev-discovery"}]}),
        encoding="utf-8",
    )
    assert grant_dev_access(tmp_path, [API], ["sandbox"]) is True
    policies = yaml.safe_load(path.read_text(encoding="utf-8"))["policies"]
    assert {
        "action": "object.write",
        "resource": {"type": "project", "id_pattern": "project"},
    } in [{"action": p.get("action"), "resource": p.get("resource")} for p in policies]


def test_upgrade_carries_derived_settings_in_compose_not_env_files() -> None:
    """Verify derived settings become Compose defaults and other references stay."""
    rendered = {
        "services": {
            "phlo-api": {
                "build": {"args": {"PHLO_API_EXTRAS": "${PHLO_API_EXTRAS-dagster,dlt}"}},
                "environment": {
                    "PHLO_V1_PREVIEW_TRINO_URL": "${PHLO_V1_PREVIEW_TRINO_URL:-}",
                    "PHLO_V1_PREVIEW_CATALOGS": "${PHLO_V1_PREVIEW_CATALOGS:-}",
                    "WEB_CONCURRENCY": "${WEB_CONCURRENCY:-1}",
                    "PHLO_V1_QUERY_SINGLE_REPLICA": "fixed",
                },
            },
            "dex": {
                "environment": {
                    "PHLO_SIGN_IN_ISSUER": "${PHLO_SIGN_IN_ISSUER:?Run phlo services init}",
                },
            },
        }
    }
    _bake_derived_defaults(
        rendered,
        {
            "PHLO_API_EXTRAS": "dagster,dlt,trino",
            "PHLO_V1_PREVIEW_TRINO_URL": "https://trino-preview:8443",
            "PHLO_V1_PREVIEW_CATALOGS": '{"dev":{"catalog":"preview_dev"}}',
            "PHLO_V1_QUERY_SINGLE_REPLICA": "1",
            "PHLO_SIGN_IN_ISSUER": "http://localhost:5556/dex",
        },
    )
    # A required setting the upgrade derives no longer stops Compose.
    assert rendered["services"]["dex"]["environment"]["PHLO_SIGN_IN_ISSUER"] == (
        "${PHLO_SIGN_IN_ISSUER:-http://localhost:5556/dex}"
    )
    api = rendered["services"]["phlo-api"]
    assert api["build"]["args"]["PHLO_API_EXTRAS"] == "${PHLO_API_EXTRAS:-dagster,dlt,trino}"
    environment = api["environment"]
    assert environment["PHLO_V1_PREVIEW_TRINO_URL"] == (
        "${PHLO_V1_PREVIEW_TRINO_URL:-https://trino-preview:8443}"
    )
    # Compose cannot hold a "}" inside a default, so the value is written as is.
    assert environment["PHLO_V1_PREVIEW_CATALOGS"] == '{"dev":{"catalog":"preview_dev"}}'
    assert environment["WEB_CONCURRENCY"] == "${WEB_CONCURRENCY:-1}"
    assert environment["PHLO_V1_QUERY_SINGLE_REPLICA"] == "fixed"


def test_externally_issued_secrets_are_never_generated() -> None:
    """Verify `generate: false` secrets stay empty while local ones are generated."""
    service = _service("oauth2-proxy")
    service.env_vars = {
        "OAUTH2_PROXY_CLIENT_SECRET": {"secret": True, "generate": False},
        "OAUTH2_PROXY_COOKIE_SECRET": {"secret": True},
    }
    content = render_env(
        [service],
        env_overrides={},
        include_secrets=True,
        include_non_secrets=False,
        existing_values={},
        header_lines=[],
    )
    values = dict(line.split("=", 1) for line in content.splitlines() if "=" in line)
    assert values["OAUTH2_PROXY_CLIENT_SECRET"] == ""
    assert values["OAUTH2_PROXY_COOKIE_SECRET"]


def test_port_check_ignores_hosts_without_ipv6(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify a host that cannot create IPv6 sockets still reports a free port."""
    real_socket = socket.socket

    def fake_socket(family: int = socket.AF_INET, *args, **kwargs):
        if family == socket.AF_INET6:
            raise OSError(errno.EAFNOSUPPORT, "Address family not supported by protocol")
        return real_socket(family, *args, **kwargs)

    monkeypatch.setattr(socket, "socket", fake_socket)
    with real_socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    assert _is_host_port_available(port) is True


def test_init_sets_up_local_observatory_only_in_development(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify the local Observatory is automatic for development stacks with the UI."""
    monkeypatch.chdir(tmp_path)
    installed = {
        "phlo-api": API,
        "observatory": _service("observatory"),
        **{name: _service(name) for name in ("oauth2-proxy", "dex", "gateway")},
    }
    assert init_module._wants_local_observatory({}, installed, False, False) is True
    # The sign-in services are not needed: there is no sign-in unless asked.
    without_sign_in = {"phlo-api": API, "observatory": _service("observatory")}
    assert init_module._wants_local_observatory({}, without_sign_in, False, False) is True
    assert init_module._wants_local_observatory({}, installed, True, False) is False
    assert init_module._wants_local_observatory({}, installed, False, True) is False
    assert init_module._wants_local_observatory({}, {"phlo-api": API}, False, False) is False
    assert (
        init_module._wants_local_observatory(
            {"authentication": {"provider": "jwt"}}, installed, False, False
        )
        is False
    )
    disabled = {"services": {"observatory": {"enabled": False}}}
    assert init_module._wants_local_observatory(disabled, installed, False, False) is False
    # `phlo services remove observatory` records it in the list instead.
    removed = {"services": {"disabled": ["observatory"], "observatory": {"enabled": True}}}
    assert init_module._wants_local_observatory(removed, installed, False, False) is False
    assert prepare_observatory_start(
        project={**removed, "authentication": {"provider": "static", "static": {"dev_mode": True}}},
        opt_in=False,
        native=False,
        profile=(),
        service=(),
        detach=True,
        backend_name=None,
    ) == ((), None)


def test_automatic_sign_in_reports_instead_of_failing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify a refused automatic setup is reported and init carries on."""

    def refuse(*_args, **_kwargs):
        raise click.ClickException("Existing API authorization will not be overwritten.")

    monkeypatch.setattr(init_module, "_configure_observatory_dev", refuse)
    init_module._apply_observatory_dev(
        {}, "demo", tmp_path, tmp_path / "phlo.yaml", explicit=False, automatic=True
    )
    assert "Local Observatory not configured" in capsys.readouterr().err
    with pytest.raises(click.ClickException):
        init_module._apply_observatory_dev(
            {}, "demo", tmp_path, tmp_path / "phlo.yaml", explicit=True, automatic=False
        )


@pytest.mark.parametrize("backend", ["default", "opa"])
def test_local_access_that_is_gone_is_written_again(tmp_path: Path, backend: str) -> None:
    """Verify a copy that has only phlo.yaml does not refuse everybody."""
    config = {
        "authentication": init_module.NO_AUTH_AUTHENTICATION,
        "api": {"authorization": {"backend": backend, "mode": "required"}},
        "environments": {"sandbox": {}},
    }

    def apply() -> None:
        init_module._apply_observatory_dev(
            config,
            "demo",
            tmp_path / ".phlo",
            tmp_path / "phlo.yaml",
            explicit=False,
            automatic=False,
        )

    apply()
    policies = tmp_path / "access" / "policies.yaml"
    if backend != "default":  # Rules somebody else keeps are theirs to bring.
        assert not policies.exists()
        return
    ids = {item["policy_id"] for item in yaml.safe_load(policies.read_text())["policies"]}
    assert {"observatory-dev-discovery", "observatory-dev-read-sandbox-0"} <= ids
    roles = yaml.safe_load((tmp_path / "access" / "roles.yaml").read_text())
    assert roles["subjects"]["users"] == {init_module.NO_AUTH_USER: ["admin"]}

    policies.write_text("policies: []\n")
    apply()
    assert policies.read_text() == "policies: []\n"


def test_sign_in_setup_keeps_phlo_yaml_comments(tmp_path: Path) -> None:
    """Verify new sections are appended and the operator's comments survive."""
    (tmp_path / "phlo.yaml").write_text("# my notes\nname: demo\n", encoding="utf-8")
    original = {"name": "demo"}
    config = {"name": "demo", "environments": {"sandbox": {"nessie_ref": "main"}}}
    text = init_module._render_project_config(tmp_path, original, config)["phlo.yaml"]
    assert text.startswith("# my notes\nname: demo\n")
    assert yaml.safe_load(text) == config


@pytest.mark.parametrize(
    ("flag", "provider"),
    [([], "static"), (["--auth"], "jwt"), (["--no-observatory-dev"], None)],
)
def test_init_sign_in_is_off_by_default_and_on_with_auth(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, flag: list[str], provider: str | None
) -> None:
    """Verify a development API stack has no sign-in unless --auth asks for it."""
    from click.testing import CliRunner

    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(init_module.init_cmd, ["--no-dev", "--profile", "api", *flag])
    assert result.exit_code == 0, result.output
    config = yaml.safe_load((tmp_path / "phlo.yaml").read_text(encoding="utf-8")) or {}
    assert (config.get("authentication") or {}).get("provider") == provider
    compose = yaml.safe_load((tmp_path / ".phlo/docker-compose.yml").read_text())
    assert ("gateway" in compose["services"]) is (provider == "jwt")


def test_openmetadata_password_meets_the_server_policy() -> None:
    """The generated admin password passes OpenMetadata's password rules."""
    password = generate_local_secret("OPENMETADATA_PASSWORD")
    assert 8 <= len(password) <= 56
    assert any(c.isupper() for c in password)
    assert any(c.islower() for c in password)
    assert any(c.isdigit() for c in password)
    assert any(not c.isalnum() for c in password)
    assert password != generate_local_secret("OPENMETADATA_PASSWORD")


@pytest.mark.parametrize("orchestrator", ["dagster", "dbos", "airflow"])
def test_pii_hash_key_is_generated_with_every_orchestrator(orchestrator: str) -> None:
    """The opt-in PII hashing key is a 256-bit generated secret, never a default."""
    key = generate_local_secret("PHLO_PII_HASH_KEY")
    assert len(key) == 64 and int(key, 16) >= 0
    assert key != generate_local_secret("PHLO_PII_HASH_KEY")
    package = Path(__file__).parents[2] / f"packages/phlo-{orchestrator}/src/phlo_{orchestrator}"
    manifest = yaml.safe_load((package / "service.yaml").read_text())
    declared = manifest["env_vars"]["PHLO_PII_HASH_KEY"]
    assert declared["secret"] is True
    assert "default" not in declared
    service = _service(orchestrator)
    service.env_vars = {"PHLO_PII_HASH_KEY": declared}
    assert "PHLO_PII_HASH_KEY" in missing_generated_secrets([service], {})


def test_start_generates_only_credentials_the_project_lacks() -> None:
    """A credential a newer release added is generated; set or external ones are not."""
    service = _service("openmetadata")
    service.env_vars = {
        "OPENMETADATA_PASSWORD": {"secret": True},
        "OPENMETADATA_DB_PASSWORD": {"secret": True},
        "OPENMETADATA_PORT": {"default": 8585},
        "OPENMETADATA_SSO_SECRET": {"secret": True, "generate": False},
        "PHLO_NOTEBOOK_GATEWAY_TOKEN": {"secret": True},
    }
    generated = missing_generated_secrets(
        [service],
        {"OPENMETADATA_DB_PASSWORD": "kept", "PHLO_NOTEBOOK_GATEWAY_TOKEN": "from-env"},
    )
    assert list(generated) == ["OPENMETADATA_PASSWORD"]
    assert generated["OPENMETADATA_PASSWORD"].startswith("Phlo1!")


def test_start_writes_new_credentials_into_the_secrets_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Upgraded projects get new credentials without touching values they already have."""
    phlo_dir = tmp_path / ".phlo"
    (phlo_dir / "secrets").mkdir(parents=True)
    (phlo_dir / ".gitignore").write_text("secrets/\n")
    secrets_file = phlo_dir / "secrets" / ".env"
    secrets_file.write_text("POSTGRES_PASSWORD=kept\nOPENMETADATA_PASSWORD=\n")
    (phlo_dir / ".env.local").write_text("PHLO_NOTEBOOK_GATEWAY_TOKEN=chosen\n")
    # An earlier release wrote OpenMetadata's built-in password as a default.
    (phlo_dir / "overrides").mkdir()
    (phlo_dir / "overrides" / ".env").write_text("OPENMETADATA_PASSWORD=admin\n")
    compose_file = phlo_dir / "docker-compose.yml"
    compose_file.write_text(
        yaml.safe_dump({"services": {"openmetadata": {}, "phlo-notebook-kernels": {}}})
    )
    openmetadata = _service("openmetadata")
    openmetadata.env_vars = {"OPENMETADATA_PASSWORD": {"secret": True}}
    kernels = _service("phlo-notebook-kernels")
    kernels.env_vars = {
        "PHLO_NOTEBOOK_GATEWAY_TOKEN": {"secret": True},
        "PHLO_NOTEBOOK_SIGNING_KEY": {"secret": True},
    }
    for name in ("OPENMETADATA_PASSWORD", "PHLO_NOTEBOOK_GATEWAY_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("PHLO_NOTEBOOK_SIGNING_KEY", raising=False)

    start_module._generate_missing_secrets(
        phlo_dir,
        compose_file,
        FakeDiscovery({"openmetadata": openmetadata, "phlo-notebook-kernels": kernels}),
    )

    values = dict(
        line.split("=", 1) for line in secrets_file.read_text().splitlines() if "=" in line
    )
    assert values["POSTGRES_PASSWORD"] == "kept"
    assert values["OPENMETADATA_PASSWORD"].startswith("Phlo1!")
    assert values["PHLO_NOTEBOOK_SIGNING_KEY"]
    assert "PHLO_NOTEBOOK_GATEWAY_TOKEN" not in values
    assert secrets_file.read_text().count("OPENMETADATA_PASSWORD=") == 1
    assert secrets_file.stat().st_mode & 0o777 == 0o600

    before = secrets_file.read_text()
    start_module._generate_missing_secrets(
        phlo_dir,
        compose_file,
        FakeDiscovery({"openmetadata": openmetadata, "phlo-notebook-kernels": kernels}),
    )
    assert secrets_file.read_text() == before


def _init(*options: str) -> dict:
    from click.testing import CliRunner

    result = CliRunner().invoke(init_module.init_cmd, ["--no-dev", "--profile", "api", *options])
    assert result.exit_code == 0, result.output
    return yaml.safe_load(Path("phlo.yaml").read_text(encoding="utf-8"))


def test_web_sign_in_brings_sign_in_for_queries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Otherwise what is hidden in Observatory is open to whoever connects to the engine."""
    monkeypatch.chdir(tmp_path)
    config = _init("--auth")
    assert config["query_auth"] == {"enabled": True}
    assert config["tls"] == {"enabled": True}
    assert _init("--auth", "--force") == config


def test_sign_in_for_queries_can_stay_off(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    config = _init("--auth", "--no-query-auth")
    assert "query_auth" not in config
    assert config["authentication"] == {"provider": "jwt"}


def test_sign_in_for_queries_can_be_turned_off_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    _init("--auth")
    assert _init("--no-query-auth", "--force")["query_auth"] == {"enabled": False}


def test_sign_in_replaces_no_authorization_that_someone_wrote(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from click.testing import CliRunner

    monkeypatch.chdir(tmp_path)
    config = _init()
    config["api"]["authorization"]["backend"] = "opa"
    (tmp_path / "phlo.yaml").write_text(yaml.safe_dump(config))
    result = CliRunner().invoke(init_module.init_cmd, ["--no-dev", "--auth", "--force"])
    assert result.exit_code == 1
    assert "Existing API authorization will not be overwritten" in result.output
    after = yaml.safe_load((tmp_path / "phlo.yaml").read_text())
    assert (after["api"], after["authentication"]) == (config["api"], config["authentication"])


def test_sign_in_can_come_later_and_keeps_the_roles_of_others(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    assert _init()["authentication"]["provider"] == "static"
    roles = tmp_path / "access/roles.yaml"
    before = yaml.safe_load(roles.read_text())
    before["roles"]["finance"] = {}
    before["subjects"]["users"]["ana@example.com"] = ["finance"]
    roles.write_text(yaml.safe_dump(before))

    config = _init("--auth", "--force")

    assert config["authentication"] == {"provider": "jwt"}
    assert config["query_auth"] == {"enabled": True}
    users = yaml.safe_load(roles.read_text())["subjects"]["users"]
    assert users["ana@example.com"] == ["finance"]
    # Everyone was one administrator; now only whoever signs in with the local account is.
    assert "dev_user" not in users
    assert [name for name, held in users.items() if "admin" in held] == [local_subject()]


def test_sign_in_waits_for_roles_that_an_older_release_kept_elsewhere(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from click.testing import CliRunner

    monkeypatch.chdir(tmp_path)
    _init()
    (tmp_path / ".phlo/authorization").mkdir()
    (tmp_path / "access/roles.yaml").rename(tmp_path / ".phlo/authorization/roles.yaml")
    result = CliRunner().invoke(init_module.init_cmd, ["--no-dev", "--auth", "--force"])
    assert result.exit_code == 1
    assert "phlo services upgrade" in result.output
