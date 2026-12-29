"""Where the project's object store is, for every component that reads table files."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
import yaml
from click.testing import CliRunner

from phlo.config.object_store import (
    BUNDLED_ROOT,
    ObjectStoreAddressing,
    configured_protocol,
    parse_location,
)
from phlo.config_schema import ProjectConfig
from phlo.plugins.object_store import object_store_addressing


def test_a_generated_container_reads_the_bound_role_from_its_environment() -> None:
    store = object_store_addressing(
        {
            "PHLO_OBJECT_STORE_ROOT": "s3://acme-lake/phlo/",
            "S3_ENDPOINT": "https://s3.eu-west-2.amazonaws.com",
            "AWS_REGION": "eu-west-2",
            "S3_PATH_STYLE_ACCESS": "false",
        },
        use_capability=False,
    )
    assert store == ObjectStoreAddressing(
        root="s3://acme-lake/phlo",
        endpoint="https://s3.eu-west-2.amazonaws.com",
        region="eu-west-2",
        path_style=False,
    )
    assert store.warehouse == "s3://acme-lake/phlo/warehouse"
    assert store.location("warehouse", "/delta/") == "s3://acme-lake/phlo/warehouse/delta"
    assert (store.bucket, store.prefix) == ("acme-lake", "phlo")


def test_without_a_role_or_provider_the_bundled_minio_layout_applies() -> None:
    store = object_store_addressing({}, use_capability=False)
    assert store.root == BUNDLED_ROOT == "s3://lake"
    assert store.path_style is True


def test_the_selected_provider_answers_outside_the_stack(monkeypatch) -> None:
    provider = SimpleNamespace(
        addressing=lambda: ObjectStoreAddressing("s3://b", "https://e", "r", False)
    )
    monkeypatch.setattr(
        "phlo.plugins.object_store.resolve_capability",
        lambda family, name=None: SimpleNamespace(provider=provider),
    )
    monkeypatch.setattr(
        "phlo.plugins.object_store.get_capability_registry",
        lambda: SimpleNamespace(list=lambda family: [object()]),
    )
    assert object_store_addressing({}).root == "s3://b"


def test_a_selected_provider_that_is_not_installed_fails_closed(monkeypatch) -> None:
    from phlo.exceptions import PhloConfigError

    monkeypatch.setattr(
        "phlo.plugins.object_store.resolve_capability", lambda family, name=None: None
    )
    monkeypatch.setattr("phlo.plugins.object_store.configured_capability_name", lambda family: "s3")
    monkeypatch.setattr(
        "phlo.plugins.object_store.get_capability_registry",
        lambda: SimpleNamespace(list=lambda family: [object()]),
    )
    with pytest.raises(PhloConfigError, match="selects the 's3' object store"):
        object_store_addressing({})


@pytest.mark.parametrize("location", ["lake", "ftp://lake", "s3://", "s3://k@lake", "s3://l?x=1"])
def test_only_bucket_urls_are_locations(location: str) -> None:
    with pytest.raises(ValueError):
        parse_location(location)


def test_phlo_yaml_object_store_needs_a_provider_and_location() -> None:
    with pytest.raises(ValueError):
        ProjectConfig.model_validate({"object_store": {"location": "s3://x"}})
    config = ProjectConfig.model_validate(
        {"object_store": {"provider": "s3", "location": "s3://x", "region": "eu-west-2"}}
    )
    assert config.object_store is not None and config.object_store.provider == "s3"


def test_phlo_yaml_cannot_pick_two_object_stores() -> None:
    with pytest.raises(ValueError, match="keep only object_store.provider"):
        ProjectConfig.model_validate(
            {
                "capabilities": {"defaults": {"object_store": "minio"}},
                "object_store": {"provider": "s3", "location": "s3://x"},
            }
        )


def test_init_object_store_writes_the_block_and_the_provider_extra(tmp_path) -> None:
    from phlo.cli.main import cli

    project = tmp_path / "shop"
    result = CliRunner().invoke(
        cli,
        ["init", str(project), "--stack", "lake"]
        + ["--object-store", "s3://acme-lake/phlo", "--region", "eu-west-2"],
    )
    assert result.exit_code == 0, result.output
    assert '"phlo[lake,dagster,s3]"' in (project / "pyproject.toml").read_text()
    config = yaml.safe_load((project / "phlo.yaml").read_text())
    assert config["object_store"] == {
        "provider": "s3",
        "location": "s3://acme-lake/phlo",
        "region": "eu-west-2",
    }
    assert "phlo secrets set S3_SECRET_ACCESS_KEY" in result.output


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["--stack", "lake", "--object-store", "s3://acme-lake"], "--region is required"),
        (["--stack", "lake", "--object-store", "az://acme-lake"], "s3://, gs://"),
        (
            ["--stack", "lake", "--object-store", "gs://acme-lake", "--region", "eu"],
            "--region does not apply",
        ),
        (["--region", "eu-west-2"], "--region needs --object-store"),
        (["--object-store", "s3://a", "--region", "r", "--stack", "puddle"], "--stack lake"),
        (["--object-store", "s3://a", "--region", "r"], "--stack lake"),
    ],
)
def test_init_object_store_refuses_incomplete_choices(tmp_path, args, message) -> None:
    from phlo.cli.main import cli

    project = tmp_path / "shop"
    result = CliRunner().invoke(cli, ["init", str(project), *args])
    assert result.exit_code != 0
    assert message in result.output
    assert not project.exists()


def test_init_object_store_on_google_cloud_storage(tmp_path) -> None:
    from phlo.cli.main import cli

    project = tmp_path / "shop"
    result = CliRunner().invoke(
        cli, ["init", str(project), "--stack", "lake", "--object-store", "gs://acme-lake/phlo"]
    )
    assert result.exit_code == 0, result.output
    assert '"phlo[lake,dagster,gcs]"' in (project / "pyproject.toml").read_text()
    config = yaml.safe_load((project / "phlo.yaml").read_text())
    assert config["object_store"] == {"provider": "gcs", "location": "gs://acme-lake/phlo"}
    # The key is a JSON file: it goes in on standard input, on one line.
    assert "jq -c . key.json | uv run phlo secrets set GCS_SERVICE_ACCOUNT_KEY --stdin" in (
        result.output
    )


def test_the_configured_protocol_comes_from_the_location() -> None:
    assert configured_protocol({}) == "s3"
    assert configured_protocol({"object_store": {"provider": "gcs"}}) == "s3"
    assert configured_protocol({"object_store": {"location": "gs://lake/p"}}) == "gs"
    with pytest.raises(ValueError):
        configured_protocol({"object_store": {"location": "ftp://lake"}})


def test_clients_configure_themselves_for_s3_and_refuse_another_protocol_without_a_provider(
    monkeypatch,
) -> None:
    from phlo.exceptions import PhloConfigError
    from phlo.plugins import object_store as module

    s3 = ObjectStoreAddressing(root="s3://lake", endpoint="", region="", path_style=True)
    assert module.object_store_clients(s3) is None
    gs = ObjectStoreAddressing(
        root="gs://lake", endpoint="", region="", path_style=False, protocol="gs"
    )
    monkeypatch.setattr(module, "selected_object_store", lambda: None)
    with pytest.raises(PhloConfigError, match="reached over gs://"):
        module.object_store_clients(gs)


@pytest.mark.parametrize(
    ("services", "expected"),
    [
        ({"enabled": ["store"], "disabled": ["minio"]}, "store"),
        ({"enabled": ["store", "trino"]}, "store"),
        ({"enabled": ["store", "minio"]}, None),
        # Disabling wins, for the stack as for phlo's own code.
        ({"enabled": ["store"], "disabled": ["store"]}, None),
        ({}, None),
    ],
)
def test_the_store_whose_service_phlo_yaml_enables_is_the_projects_store(
    tmp_path, monkeypatch, services, expected
) -> None:
    """Clients on this machine follow the in-stack store the project switched on."""
    from phlo.capabilities.registry import CapabilityRegistry
    from phlo.capabilities.resolver import resolve_capability
    from phlo.capabilities.specs import ObjectStoreSpec
    from phlo.config.env import use_project_root
    from phlo.plugins import object_store

    registry = CapabilityRegistry()
    for name in ("minio", "store"):
        registry.register(
            "object_store",
            ObjectStoreSpec(name=name, provider=SimpleNamespace(name=name), metadata={}),
        )
    monkeypatch.setattr(object_store, "get_capability_registry", lambda: registry)
    monkeypatch.setattr(object_store, "configured_capability_name", lambda family: None)
    monkeypatch.setattr(
        object_store,
        "resolve_capability",
        lambda family: resolve_capability(family, registry=registry),
    )
    (tmp_path / "phlo.yaml").write_text(yaml.safe_dump({"name": "p", "services": services}))
    with use_project_root(tmp_path):
        enabled = object_store.enabled_object_store()
        assert (enabled is None) == (expected is None)
        assert (object_store.selected_object_store() is None) == (expected is None)
    if expected:
        assert enabled.name == expected


def test_a_generated_container_reaches_the_chosen_store_without_its_package(monkeypatch) -> None:
    """The project's image holds only its own dependencies, so the stack's word is enough."""
    from phlo.plugins.object_store import enabled_object_store

    values = {
        "PHLO_OBJECT_STORE_ROOT": "s3://lake",
        "S3_ENDPOINT": "http://store:8333",
        "AWS_REGION": "us-east-1",
        "S3_PATH_STYLE_ACCESS": "true",
        "AWS_ACCESS_KEY_ID": "phloadmin",
        "AWS_SECRET_ACCESS_KEY": "generated",
    }
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(
        "phlo.plugins.object_store.resolve_capability",
        lambda *args: pytest.fail("no provider package is needed in the stack"),
    )
    # A store the stack merely includes is not one the project chose.
    monkeypatch.setenv("PHLO_OBJECT_STORE_SELECTED", "false")
    assert enabled_object_store() is None
    monkeypatch.setenv("PHLO_OBJECT_STORE_SELECTED", "true")
    store = enabled_object_store()
    assert store is not None
    assert store.addressing().root == "s3://lake"
    access = store.s3_access()
    assert (access.endpoint, access.access_key) == ("http://store:8333", "phloadmin")
    assert (access.secret_key, access.secret_name) == ("generated", "AWS_SECRET_ACCESS_KEY")
    assert "generated" not in repr(store)
