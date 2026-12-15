"""Adding notebooks or the preview Trino turns them on without hand-set settings."""

from __future__ import annotations

import json
from pathlib import Path

import click
import pytest
import yaml
from pydantic import ValidationError

from phlo.cli.commands.services.utils import (
    apply_notebook_defaults,
    apply_preview_defaults,
    grant_dev_access,
)
from phlo.config_schema import ProjectConfig
from phlo.plugins.discovery import ServiceDefinition
from phlo.plugins.discovery.service_manifest import ServiceManifestResolver
from tests.support import _service

KERNELS = _service("phlo-notebook-kernels")
API = _service("phlo-api")
TRINO = _service("trino")
PREVIEW = _service("trino-preview", depends_on=["trino"])
PREVIEW.companion_of = ["trino", "phlo-api"]
ENVS = {"sandbox": {"nessie_ref": "main"}, "pre-prod": {"nessie_ref": "release_1"}}


def test_kernel_host_turns_notebooks_on_and_adds_the_api_extra() -> None:
    """Verify the switches start on and the extra joins any existing extras."""
    result = apply_notebook_defaults([API, KERNELS], {"PHLO_API_EXTRAS": "trino, iceberg"})
    assert result["PHLO_NOTEBOOK_KERNELS"] == "1"
    assert result["PHLO_NOTEBOOK_PACKAGES"] == "1"
    assert result["PHLO_NOTEBOOK_SCHEDULES"] == "1"
    assert result["PHLO_V1_QUERY_SINGLE_PROCESS"] == "1"
    assert result["PHLO_API_EXTRAS"] == "trino,iceberg,notebooks"


def test_project_settings_win_over_notebook_defaults() -> None:
    """Verify a value set in phlo.yaml env is kept, and the extra is not repeated."""
    result = apply_notebook_defaults(
        [KERNELS], {"PHLO_NOTEBOOK_PACKAGES": "0", "PHLO_API_EXTRAS": "notebooks"}
    )
    assert result["PHLO_NOTEBOOK_PACKAGES"] == "0"
    assert result["PHLO_API_EXTRAS"] == "notebooks"


def test_without_the_kernel_host_nothing_changes() -> None:
    """Verify notebooks stay off when the kernel host is not installed."""
    overrides = {"PHLO_API_EXTRAS": "trino"}
    result = apply_notebook_defaults([API], overrides)
    result.pop("PHLO_NOTEBOOK_MODELS_DIR", None)
    assert result == overrides


def test_the_api_mounts_the_active_providers_notebook_models(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The folder notebook models are promoted into comes from the transformation provider."""
    from phlo.cli.commands.services import utils

    class Promotion:
        directory = "transforms/notebooks"

    monkeypatch.setattr(utils, "active_model_promotion", lambda root: Promotion())
    result = apply_notebook_defaults([API], {"PHLO_API_EXTRAS": "trino"})
    assert result["PHLO_NOTEBOOK_MODELS_DIR"] == "transforms/notebooks"

    monkeypatch.setattr(utils, "active_model_promotion", lambda root: None)
    assert "PHLO_NOTEBOOK_MODELS_DIR" not in apply_notebook_defaults(
        [API], {"PHLO_API_EXTRAS": "trino"}
    )


def _write_policies(phlo_dir: Path, policy_ids: list[str]) -> Path:
    path = phlo_dir / "authorization" / "policies.yaml"
    path.parent.mkdir(parents=True)
    policies = [{"policy_id": policy_id, "action": "*.read"} for policy_id in policy_ids]
    path.write_text(yaml.safe_dump({"policies": policies}), encoding="utf-8")
    return path


def test_dev_identity_gets_notebook_rights_once(tmp_path: Path) -> None:
    """Verify the generated dev identity gains notebook actions per environment, once."""
    path = _write_policies(tmp_path, ["observatory-dev-discovery"])
    assert grant_dev_access(tmp_path, [KERNELS], ["sandbox"]) is True
    policies = yaml.safe_load(path.read_text(encoding="utf-8"))["policies"]
    granted = {(p["action"], p["resource"]["id_pattern"]) for p in policies[1:]}
    assert ("run.execute", "env=sandbox") in granted
    assert ("object.write", "env=sandbox|*") in granted
    assert len(granted) == 10
    assert grant_dev_access(tmp_path, [KERNELS], ["sandbox"]) is False


def test_granting_keeps_the_users_edits_to_the_policy_file(tmp_path: Path) -> None:
    """The policy file is the user's: new grants are appended, comments and layout kept."""
    path = _write_policies(tmp_path, ["observatory-dev-discovery"])
    edited = "# Our team's notes on who may do what\n" + path.read_text(encoding="utf-8").replace(
        "policies:\n", "policies:\n# read access for local development\n"
    )
    path.write_text(edited, encoding="utf-8")

    assert grant_dev_access(tmp_path, [KERNELS], ["sandbox"]) is True

    text = path.read_text(encoding="utf-8")
    assert text.startswith(edited.rstrip())
    policies = yaml.safe_load(text)["policies"]
    assert policies[0]["policy_id"] == "observatory-dev-discovery"
    assert len(policies) == 11


def test_granting_indents_like_the_policy_file(tmp_path: Path) -> None:
    """A list indented under `policies:` stays one list after grants are appended."""
    path = _write_policies(tmp_path, ["observatory-dev-discovery"])
    path.write_text(
        "policies:\n  - policy_id: observatory-dev-discovery\n    action: '*.read'\n",
        encoding="utf-8",
    )

    assert grant_dev_access(tmp_path, [KERNELS], ["sandbox"]) is True

    text = path.read_text(encoding="utf-8")
    assert text.startswith("policies:\n  - policy_id: observatory-dev-discovery\n")
    assert len(yaml.safe_load(text)["policies"]) == 11


def test_granting_rewrites_a_file_where_the_list_is_not_last(tmp_path: Path) -> None:
    """When appending text would land in another block, the file is written out whole."""
    path = _write_policies(tmp_path, ["observatory-dev-discovery"])
    path.write_text(
        "policies:\n- policy_id: observatory-dev-discovery\n  action: '*.read'\nversion: 1\n",
        encoding="utf-8",
    )

    assert grant_dev_access(tmp_path, [KERNELS], ["sandbox"]) is True

    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert data["version"] == 1
    assert len(data["policies"]) == 11


def test_other_authorization_is_never_widened(tmp_path: Path) -> None:
    """Verify a policy file not written by --observatory-dev is left alone."""
    path = _write_policies(tmp_path, ["team-readers"])
    before = path.read_text(encoding="utf-8")
    assert grant_dev_access(tmp_path, [KERNELS], ["sandbox"]) is False
    assert path.read_text(encoding="utf-8") == before


def test_no_grant_without_the_kernel_host(tmp_path: Path) -> None:
    """Verify the dev identity gains no notebook rights when notebooks are not added."""
    path = _write_policies(tmp_path, ["observatory-dev-discovery"])
    assert grant_dev_access(tmp_path, [TRINO], ["sandbox"]) is False
    grant_dev_access(tmp_path, [API], ["sandbox"])
    policy_ids = [p["policy_id"] for p in yaml.safe_load(path.read_text())["policies"]]
    assert not any("notebooks" in policy_id for policy_id in policy_ids)


def test_regenerating_keeps_the_dev_source_mount(tmp_path: Path) -> None:
    """Verify `services add` in a dev-mode stack finds the mounted phlo source again."""
    from phlo.cli.commands.services.utils import _existing_dev_source

    host = tmp_path / "overrides" / "compose.host.yaml"
    host.parent.mkdir()
    assert _existing_dev_source(tmp_path) is None
    services = {"phlo-api": {"volumes": ["../../phlo/src/phlo/../..:/opt/phlo-dev:rw"]}}
    host.write_text(yaml.safe_dump({"services": services}), encoding="utf-8")
    assert _existing_dev_source(tmp_path) == "../../phlo/src/phlo"


def test_preview_trino_is_added_with_the_api_and_trino() -> None:
    """Verify the preview server joins a stack that has both, and only then."""
    available = [TRINO, API, PREVIEW]
    names = {
        s.name
        for s in ServiceManifestResolver.expand_dependencies(
            [TRINO, API], available_services=available
        )
    }
    assert "trino-preview" in names
    names = {
        s.name
        for s in ServiceManifestResolver.expand_dependencies([TRINO], available_services=available)
    }
    assert names == {"trino"}


def test_preview_defaults_point_the_api_at_the_generated_server() -> None:
    """Verify each environment gets its own catalog and password file, with no hand-set env."""
    result = apply_preview_defaults([API, TRINO, PREVIEW], {}, ENVS)
    assert result["PHLO_V1_PREVIEW_TRINO_URL"] == "https://trino-preview:8443"
    assert json.loads(result["PHLO_V1_PREVIEW_CATALOGS"]) == {
        "sandbox": {"catalog": "preview_sandbox", "nessie_ref": "main"},
        "pre-prod": {"catalog": "preview_pre_prod", "nessie_ref": "release_1"},
    }
    files = json.loads(result["PHLO_V1_PREVIEW_TRINO_PASSWORD_FILES"])
    assert files["pre-prod"] == "/var/lib/phlo-preview/api/password-pre-prod"
    assert result["PHLO_V1_PREVIEW_STATE_DIR"] == "/var/lib/phlo-preview"
    assert result["PHLO_V1_PREVIEW_TARGETS"] == "preview_sandbox main,preview_pre_prod release_1"
    for name in (
        "PHLO_V1_PREVIEW_SERVER_LIMITS_CONFIGURED",
        "PHLO_V1_QUERY_SINGLE_REPLICA",
        "PHLO_V1_QUERY_SINGLE_PROCESS",
    ):
        assert result[name] == "1"


def test_operator_preview_settings_are_left_alone() -> None:
    """Verify a project that configures its own preview keeps it."""
    own = {"PHLO_V1_PREVIEW_TRINO_URL": "https://preview.example:8443"}
    assert apply_preview_defaults([API, TRINO, PREVIEW], own, ENVS) == own
    stanza = {"sandbox": {"nessie_ref": "main", "preview": {"catalog": "mine"}}}
    assert apply_preview_defaults([API, TRINO, PREVIEW], {}, stanza) == {}


def test_no_preview_defaults_without_server_or_environments() -> None:
    """Verify nothing is pointed at a server that is not there or has nothing to serve."""
    assert apply_preview_defaults([API, TRINO], {}, ENVS) == {}
    assert apply_preview_defaults([API, TRINO, PREVIEW], {}, {}) == {}
    clash = {"a-b": {"nessie_ref": "main"}, "a_b": {"nessie_ref": "dev"}}
    assert apply_preview_defaults([API, TRINO, PREVIEW], {}, clash) == {}


def test_dev_identity_may_query_with_the_api_on_any_engine(tmp_path: Path) -> None:
    """Verify dev_user can run and save queries without notebooks or a preview Trino."""
    path = _write_policies(tmp_path, ["observatory-dev-discovery"])
    assert grant_dev_access(tmp_path, [PREVIEW], ["sandbox"]) is False
    assert grant_dev_access(tmp_path, [API], ["sandbox"]) is True
    policies = yaml.safe_load(path.read_text(encoding="utf-8"))["policies"][1:]
    query = [p for p in policies if p["policy_id"].startswith("observatory-dev-query-")]
    assert {p["action"] for p in query} == {"dataset.query", "object.write"}
    assert {p["resource"]["id_pattern"] for p in query} == {"env=sandbox", "env=sandbox|*"}


def test_a_disabled_companion_stays_out() -> None:
    """Verify `services remove trino-preview` is not undone by the companion rule."""
    available = [TRINO, API, PREVIEW]
    names = {
        s.name
        for s in ServiceManifestResolver.expand_dependencies(
            [TRINO, API], available_services=available, excluded={"trino-preview"}
        )
    }
    assert names == {"trino", "phlo-api"}
    assert apply_preview_defaults([API, TRINO], {}, ENVS) == {}


def test_the_preview_credentials_folder_belongs_to_the_project_user(tmp_path: Path) -> None:
    """Verify the API's preview folder is made before Docker could make it as root."""
    from phlo.cli.commands.services.utils import prepare_api_runtime_directories

    phlo_dir = tmp_path / ".phlo"
    prepare_api_runtime_directories(phlo_dir, ["phlo-api"])
    folder = phlo_dir / "query-preview"
    assert folder.is_dir()
    assert folder.stat().st_mode & 0o777 == 0o700


def test_kernel_network_is_sealed_by_default() -> None:
    """Verify a plain install keeps the sealed policy and says so explicitly."""
    result = apply_notebook_defaults([API, KERNELS], {})
    assert result["PHLO_NOTEBOOK_KERNEL_NETWORK"] == "sealed"


@pytest.mark.parametrize("mode", ["sealed", "lakehouse", "open"])
def test_kernel_network_comes_from_phlo_yaml(mode: str) -> None:
    """Verify notebooks.kernel_network reaches the kernel host's environment."""
    config = {"notebooks": {"kernel_network": mode}}
    result = apply_notebook_defaults([API, KERNELS], {}, config)
    assert result["PHLO_NOTEBOOK_KERNEL_NETWORK"] == mode


def test_kernel_network_env_override_wins_over_the_section() -> None:
    """Verify an explicit env value is kept, like the other notebook settings."""
    result = apply_notebook_defaults(
        [KERNELS],
        {"PHLO_NOTEBOOK_KERNEL_NETWORK": "lakehouse"},
        {"notebooks": {"kernel_network": "sealed"}},
    )
    assert result["PHLO_NOTEBOOK_KERNEL_NETWORK"] == "lakehouse"


def test_open_kernel_network_warns(capsys: pytest.CaptureFixture[str]) -> None:
    """Verify the open mode prints a clear warning and the others stay quiet."""
    apply_notebook_defaults([KERNELS], {}, {"notebooks": {"kernel_network": "lakehouse"}})
    assert capsys.readouterr().err == ""
    apply_notebook_defaults([KERNELS], {}, {"notebooks": {"kernel_network": "open"}})
    assert "notebooks.kernel_network is 'open'" in capsys.readouterr().err


@pytest.mark.parametrize("value", ["wide", "", None, True, ["open"]])
def test_unknown_kernel_network_is_a_clear_error(value: object) -> None:
    """Verify an unknown value stops with the allowed values, installed or not."""
    for services in ([API, KERNELS], [API]):
        with pytest.raises(click.ClickException) as error:
            apply_notebook_defaults(services, {}, {"notebooks": {"kernel_network": value}})
        assert "sealed, lakehouse, open" in str(error.value.format_message()) or "Allowed" in str(
            error.value
        )


def test_notebooks_section_must_be_a_mapping() -> None:
    """Verify a scalar notebooks section is reported, not ignored."""
    with pytest.raises(click.ClickException, match="must be a mapping"):
        apply_notebook_defaults([KERNELS], {}, {"notebooks": "open"})


def test_project_schema_accepts_and_rejects_modes() -> None:
    """Verify phlo.yaml validation defaults to sealed and rejects unknown values."""
    assert ProjectConfig().notebooks.kernel_network == "sealed"
    assert (
        ProjectConfig.model_validate(
            {"notebooks": {"kernel_network": "open"}}
        ).notebooks.kernel_network
        == "open"
    )
    with pytest.raises(ValidationError, match="sealed"):
        ProjectConfig.model_validate({"notebooks": {"kernel_network": "wide"}})
    with pytest.raises(ValidationError):
        ProjectConfig.model_validate({"notebooks": {"kernel_net": "open"}})


def test_companion_gated_by_a_config_key_joins_only_when_the_key_is_set() -> None:
    audit = _service("sink")
    audit.companion_of = ["trino"]
    audit.enabled_by = "trino.audit_log"
    services = [TRINO, audit]

    def names(config: dict | None) -> list[str]:
        expanded = ServiceManifestResolver.expand_dependencies(
            [TRINO], available_services=services, project_config=config
        )
        return [service.name for service in expanded]

    assert names({}) == ["trino"]
    assert names({"trino": {"audit_log": False}}) == ["trino"]
    assert names({"trino": {"audit_log": None}}) == ["trino"]
    assert names({"trino": {"audit_log": True}}) == ["trino", "sink"]
    assert names({"trino": {"audit_log": {}}}) == ["trino", "sink"]
    # No project config (an already generated stack) applies no gate.
    assert names(None) == ["trino", "sink"]


def test_enabled_by_must_be_a_dotted_key() -> None:
    with pytest.raises(ValueError, match="enabled_by"):
        ServiceDefinition(name="x", description="x", enabled_by="Not A Key")


def test_opted_in_notebook_commits_mount_the_projects_git_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only PHLO_NOTEBOOK_GIT_COMMIT=1 in a git checkout makes .git writable in the API."""
    from phlo.cli.commands.services import utils

    monkeypatch.setattr(utils, "resolve_project_root", lambda _: tmp_path)
    overrides = {"PHLO_API_EXTRAS": "trino"}
    assert "PHLO_NOTEBOOK_GIT_DIR" not in apply_notebook_defaults([API], overrides)
    opted_in = {**overrides, "PHLO_NOTEBOOK_GIT_COMMIT": "1"}
    assert "PHLO_NOTEBOOK_GIT_DIR" not in apply_notebook_defaults([API], opted_in)
    (tmp_path / ".git").mkdir()
    assert apply_notebook_defaults([API], opted_in)["PHLO_NOTEBOOK_GIT_DIR"] == ".git"
    assert "PHLO_NOTEBOOK_GIT_DIR" not in apply_notebook_defaults([API], overrides)
