"""`phlo init --stack` picks the providers a new project installs and selects."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

from phlo import wap_offer
from phlo.application.discovery import discover_capabilities
from phlo.capabilities.resolver import resolve_capability
from phlo.capabilities.support import CapabilitySupport
from phlo.cli import main as cli_main
from phlo.cli.commands.services.utils import (
    api_provider_extras,
    installed_query_engines,
)
from phlo.cli.main import cli
from phlo.cli.templates.stacks import (
    STACKS,
    ProjectStack,
    apply_stack,
    current_stack,
    switch_config,
    switch_extras,
)
from phlo.config.yaml_blocks import render_changes
from phlo.config_schema import ProjectConfig

pytestmark = pytest.mark.usefixtures("installed_once")

REPO_ROOT = Path(__file__).resolve().parents[2]
DUCKLAKE = {"table_store": "ducklake", "catalog": "ducklake", "query_engine": "duckdb"}


def _init(project: Path, *options: str) -> tuple[list[str], dict, str]:
    """Create a project and return its dependencies, phlo.yaml and the command's output."""
    result = CliRunner().invoke(cli, ["init", str(project), *options])
    assert result.exit_code == 0, result.output
    pyproject = tomllib.loads((project / "pyproject.toml").read_text(encoding="utf-8"))
    config = yaml.safe_load((project / "phlo.yaml").read_text(encoding="utf-8"))
    return pyproject["project"]["dependencies"], config, result.output


@pytest.mark.parametrize("template", ["minimal", "csv-batch"])
def test_puddle_runs_on_this_machine_without_services(tmp_path: Path, template: str) -> None:
    project = tmp_path / "proj"
    dependencies, config, output = _init(project, "--template", template, "--stack", "puddle")
    assert "phlo[puddle,dbos,transform]" in dependencies
    assert config["capabilities"]["defaults"] == DUCKLAKE
    assert api_provider_extras(config) == "ducklake,duckdb"
    assert config["env"] == {
        "PHLO_ORCHESTRATOR": "dbos",
        "PHLO_TRANSFORMATION_PROVIDER": "phlo-transform",
    }
    assert "services" not in config
    assert "phlo services" not in output
    readme = (project / "README.md").read_text(encoding="utf-8")
    assert "phlo services" not in readme and "Dagster" not in readme
    assert "phlo worker" in readme


@pytest.mark.parametrize("template", ["minimal", "csv-batch"])
def test_pond_keeps_the_lake_in_services(tmp_path: Path, template: str) -> None:
    project = tmp_path / "proj"
    dependencies, config, output = _init(project, "--template", template, "--stack", "pond")
    assert "phlo[pond,dbos,transform]" in dependencies
    assert config["capabilities"]["defaults"] == DUCKLAKE
    assert config["env"] == {
        "PHLO_ORCHESTRATOR": "dbos",
        "PHLO_TRANSFORMATION_PROVIDER": "phlo-transform",
        "DUCKLAKE_CATALOG": "postgres",
    }
    assert config["services"] == {
        "dbos-worker": {"enabled": True},
        "seaweedfs": {"enabled": True},
    }
    assert "phlo services start" in output
    readme = (project / "README.md").read_text(encoding="utf-8")
    assert "dbos-worker" in readme and "Dagster" not in readme


@pytest.mark.parametrize("stack", ["puddle", "pond"])
def test_orchestrator_and_transform_can_be_swapped_on_any_stack(tmp_path: Path, stack: str) -> None:
    options = ("--stack", stack, "--orchestrator", "dagster", "--transform", "dbt")
    dependencies, config, output = _init(tmp_path / "proj", *options)
    assert f"phlo[{stack},dagster,dbt]" in dependencies
    assert config.get("env", {}) == STACKS[stack].env
    assert "dbos-worker" not in config.get("services", {})
    assert "phlo services start" in output


def test_init_describes_every_stack(tmp_path: Path) -> None:
    listed = " ".join(CliRunner().invoke(cli, ["init", "--help"]).output.split())
    for stack in STACKS.values():
        assert f"{stack.name}: {stack.description}" in listed
    _, _, output = _init(tmp_path / "proj", "--stack", "pond")
    assert f"Stack: pond. {STACKS['pond'].description}" in output


def test_each_stack_has_an_extra_and_defaults_is_a_lake_on_dagster() -> None:
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    extras = pyproject["project"]["optional-dependencies"]
    for stack in STACKS.values():
        assert stack.orchestrator in extras
        # An orchestrator joins a stack by its own extra.
        assert not {name for name in extras[stack.name] if name.startswith("phlo-dagster")}
    assert set(extras["defaults"]) == {*extras["lake"], *extras["dagster"]}


def test_only_a_stack_that_builds_with_dbt_installs_it() -> None:
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    extras = pyproject["project"]["optional-dependencies"]
    for stack in STACKS.values():
        has_dbt = any("dbt" in requirement for requirement in extras[stack.name])
        assert has_dbt == (stack.transform == "dbt"), stack.name


def test_puddle_is_the_default(tmp_path: Path) -> None:
    plain, chosen = tmp_path / "a" / "proj", tmp_path / "b" / "proj"
    _init(plain, "--template", "csv-batch")
    _init(chosen, "--template", "csv-batch", "--stack", "puddle")
    written = {
        path.relative_to(plain): path.read_bytes() for path in plain.rglob("*") if path.is_file()
    }
    assert Path("phlo.yaml") in written
    for path, content in written.items():
        assert (chosen / path).read_bytes() == content, path


def test_lake_keeps_iceberg_and_dagster(tmp_path: Path) -> None:
    dependencies, config, output = _init(tmp_path / "proj", "--stack", "lake")
    assert "phlo[lake,dagster]" in dependencies
    assert config["capabilities"]["defaults"] == {"table_store": "iceberg", "query_engine": "trino"}
    assert "phlo services start" in output


def test_a_dbt_template_keeps_dbt_on_the_default_stack(tmp_path: Path) -> None:
    """Its models are dbt models, which phlo-transform would not run."""
    for template in ("basic", "dbt-medallion"):
        dependencies, config, _ = _init(tmp_path / template, "--template", template)
        assert "phlo[puddle,dbos,dbt]" in dependencies
        assert config["env"] == {"PHLO_ORCHESTRATOR": "dbos"}


def test_a_template_that_needs_services_makes_a_lake_unless_told_otherwise(tmp_path: Path) -> None:
    dependencies, _, _ = _init(tmp_path / "own", "--template", "sling-replication")
    assert "phlo[lake,dagster]" in dependencies
    options = ("--template", "sling-replication", "--stack", "pond")
    dependencies, _, _ = _init(tmp_path / "told", *options)
    assert "phlo[pond,dbos,transform]" in dependencies


def test_write_audit_publish_is_off_unless_chosen(tmp_path: Path) -> None:
    _, config, output = _init(tmp_path / "plain", "--stack", "lake")
    assert "wap" not in config
    # Without a terminal nobody is asked, so the output says how to turn it on.
    assert "phlo settings set wap.enabled=true" in output
    _, config, output = _init(tmp_path / "declined", "--stack", "lake", "--no-wap")
    assert "wap" not in config and "wap.enabled" not in output


@pytest.mark.parametrize("orchestrator", ["dagster", "airflow", "dbos"])
def test_write_audit_publish_can_be_chosen(tmp_path: Path, orchestrator: str) -> None:
    options = ("--wap", "--orchestrator", orchestrator, "--template", "csv-batch")
    _, config, output = _init(tmp_path / "proj", "--stack", "lake", *options)
    assert ProjectConfig.model_validate(config).wap.enabled
    assert "Write-audit-publish is on" in output


@pytest.mark.parametrize(("answer", "chosen"), [("y\n", True), ("n\n", False), ("\n", False)])
def test_a_terminal_is_asked_on_a_stack_with_branches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, answer: str, chosen: bool
) -> None:
    monkeypatch.setattr(cli_main, "is_interactive", lambda: True)
    project = tmp_path / "proj"
    result = CliRunner().invoke(cli, ["init", str(project), "--stack", "lake"], input=answer)
    assert result.exit_code == 0, result.output
    assert "Turn it on? [y/N]" in result.output
    config = yaml.safe_load((project / "phlo.yaml").read_text(encoding="utf-8"))
    assert config.get("wap", {}).get("enabled", False) is chosen


@pytest.mark.parametrize("options", [(), ("--stack", "pond"), ("--stack", "lake", "--wap")])
def test_nobody_is_asked_what_is_settled_already(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, options: tuple[str, ...]
) -> None:
    monkeypatch.setattr(cli_main, "is_interactive", lambda: True)
    _, _, output = _init(tmp_path / "proj", *options)
    assert "Turn it on?" not in output and "wap.enabled" not in output


@pytest.mark.parametrize("stack", ["puddle", "pond"])
def test_write_audit_publish_is_refused_without_branches(tmp_path: Path, stack: str) -> None:
    project = tmp_path / "proj"
    result = CliRunner().invoke(cli, ["init", str(project), "--stack", stack, "--wap"])
    assert result.exit_code == 2
    assert "needs a catalogue with branches" in result.output
    assert not project.exists()


@pytest.mark.parametrize(
    ("stack", "declared", "offered"),
    [
        ("pond", True, True),  # What the catalogue's package declares decides, on any stack.
        ("lake", False, False),
        ("lake", None, True),  # Not installed yet: the project installs the stack's own.
        ("puddle", None, False),
    ],
)
def test_the_installed_catalogue_decides_whether_it_is_offered(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    stack: str,
    declared: bool | None,
    offered: bool,
) -> None:
    monkeypatch.setattr(wap_offer, "catalog_branches", lambda _name: declared)
    _, _, output = _init(tmp_path / "proj", "--stack", stack)
    assert ("wap.enabled=true" in output) is offered


@pytest.mark.parametrize("stack", STACKS.values(), ids=lambda stack: stack.name)
def test_a_stack_has_branches_when_its_catalogue_does(stack: ProjectStack) -> None:
    """`phlo init` runs before the project's packages are there to ask."""
    discover_capabilities()
    catalog = resolve_capability("catalog", stack.capabilities["catalog"])
    support = catalog.support if catalog else CapabilitySupport()
    assert stack.branches is (support.supports_refs and support.supports_promote)


def test_unknown_stack_is_refused(tmp_path: Path) -> None:
    result = CliRunner().invoke(cli, ["init", str(tmp_path / "p"), "--stack", "ocean"])
    assert result.exit_code != 0
    assert "ocean" in result.output


@pytest.mark.parametrize(
    ("config", "expected"),
    [
        # Nothing selected: each data capability's family default.
        (None, "iceberg,nessie,trino"),
        ({}, "iceberg,nessie,trino"),
        # Unselected families keep their defaults; the chosen engine replaces Trino.
        (
            {"capabilities": {"defaults": {"query_engine": "clickhouse"}}},
            "iceberg,nessie,clickhouse",
        ),
        # An object store outside the stack brings its provider.
        ({"object_store": {"provider": "s3"}}, "iceberg,nessie,trino,s3"),
        # A provider phlo-api publishes no extra for is left out.
        ({"capabilities": {"defaults": {"query_engine": "unknown"}}}, "iceberg,nessie"),
    ],
)
def test_api_provider_extras(config: dict | None, expected: str) -> None:
    assert api_provider_extras(config) == expected


def test_api_provider_extras_follow_phlo_api_metadata(monkeypatch: pytest.MonkeyPatch) -> None:
    """A new provider only needs a phlo-api extra of its name; none are listed in phlo."""
    from phlo.cli.commands.services import utils

    monkeypatch.setattr(utils, "published_api_extras", lambda: frozenset({"newstore"}))
    config = {"capabilities": {"defaults": {"table_store": "newstore"}}}
    assert api_provider_extras(config) == "newstore"


def test_api_provider_extras_add_installed_query_engines() -> None:
    config = {"capabilities": {"defaults": {"table_store": "iceberg", "query_engine": "trino"}}}
    extras = api_provider_extras(config, ("duckdb", "trino", "unknown")).split(",")
    assert extras[-1] == "duckdb"
    assert extras.count("trino") == 1
    assert "unknown" not in extras


def test_installed_query_engines_asks_each_plugin() -> None:
    # The development environment installs these engine plugins.
    assert {"duckdb", "trino"} <= set(installed_query_engines())


def test_airflow_readme_names_airflow(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    result = CliRunner().invoke(cli, ["init", str(project), "--orchestrator", "airflow"])
    assert result.exit_code == 0, result.output
    readme = (project / "README.md").read_text(encoding="utf-8")
    assert "Airflow is available at" in readme and "Dagster" not in readme


def test_dbos_runs_in_a_service_of_the_lake_stack(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    result = CliRunner().invoke(
        cli, ["init", str(project), "--orchestrator", "dbos", "--stack", "lake"]
    )
    assert result.exit_code == 0, result.output
    assert "phlo services start" in result.output
    dependencies = (project / "pyproject.toml").read_text(encoding="utf-8")
    assert '"phlo[lake,dbos' in dependencies
    config = yaml.safe_load((project / "phlo.yaml").read_text(encoding="utf-8"))
    assert config["env"]["PHLO_ORCHESTRATOR"] == "dbos"
    assert config["services"]["dbos-worker"] == {"enabled": True}
    readme = (project / "README.md").read_text(encoding="utf-8")
    assert "dbos-worker" in readme and "Dagster" not in readme


def _pyproject(extras: str) -> str:
    return f'[project]\nname = "x"\ndependencies = ["phlo[{extras}]>=0.20", "phlo-dlt"]\n'


@pytest.mark.parametrize(
    ("extras", "provider"),
    [("puddle,dbos,transform,files", "transform"), ("airflow,puddle,dbt", None)],
)
def test_switching_extras_there_and_back_leaves_the_text_as_it_was(
    extras: str, provider: str | None
) -> None:
    small, big = STACKS["puddle"], STACKS["lake"]
    text = _pyproject(extras)
    assert current_stack(text) is small
    moved = switch_extras(text, small, big, provider=provider)
    assert current_stack(moved) is big
    assert ">=0.20" in moved and "phlo-dlt" in moved
    assert switch_extras(moved, big, small, provider=provider) == text


@pytest.mark.parametrize(
    ("extras", "provider", "expected"),
    [
        ("lake,dagster,transform", "dbt", "pond,dagster,transform,dbt"),
        ("lake,dagster,transform", "transform", "pond,dagster,transform"),
        ("lake,dagster", "transform", "pond,dagster"),
        ("lake,dagster,transform", None, "pond,dagster,transform,dbt"),
        ("lake,dagster", None, "pond,dagster,dbt"),
    ],
)
def test_a_move_off_the_lake_keeps_dbt_when_the_project_runs_on_it(
    extras: str, provider: str | None, expected: str
) -> None:
    moved = switch_extras(_pyproject(extras), STACKS["lake"], STACKS["pond"], provider=provider)
    assert moved == _pyproject(expected)


def test_defaults_is_the_lake_stack_on_dagster() -> None:
    small, big = STACKS["puddle"], STACKS["lake"]
    text = _pyproject("defaults,files")
    assert current_stack(text) is big
    moved = switch_extras(text, big, small)
    assert "phlo[puddle,dagster,files,dbt]" in moved
    assert switch_extras(moved, small, big) == _pyproject("lake,dagster,files")


def test_switching_providers_keeps_comments_and_other_choices() -> None:
    small, big = STACKS["puddle"], STACKS["lake"]
    text = (
        "name: shop  # ours\n"
        "capabilities:\n"
        "  defaults:\n"
        "    table_store: ducklake\n"
        "    catalog: ducklake\n"
        "    query_engine: duckdb\n"
        "    orchestrator: airflow\n"
        "# keep me\n"
        "schedules: {}\n"
    )
    config = yaml.safe_load(text)
    moved = switch_config(config, small, big, "airflow")
    written = render_changes(text, moved)
    assert "# ours" in written and "# keep me" in written
    assert moved["capabilities"]["defaults"] == {
        **big.capabilities,
        "orchestrator": "airflow",
    }
    assert switch_config(moved, big, small, "airflow") == config


def test_switching_a_project_that_chose_no_providers_selects_the_new_ones() -> None:
    small, big = STACKS["puddle"], STACKS["lake"]
    moved = switch_config({"name": "shop"}, big, small, "dagster")
    assert moved["capabilities"]["defaults"] == small.capabilities


def test_switching_refuses_a_provider_of_another_stack() -> None:
    config = {"capabilities": {"defaults": {"table_store": "delta"}}}
    with pytest.raises(ValueError, match="table_store: delta"):
        switch_config(config, STACKS["lake"], STACKS["puddle"], "dagster")


def _config(root: Path, stack: str) -> tuple[str, dict[str, object]]:
    result = CliRunner().invoke(cli, ["init", str(root / stack), "--stack", stack])
    assert result.exit_code == 0, result.output
    text = (root / stack / "phlo.yaml").read_text()
    config = yaml.safe_load(text)
    return text, {
        key: config.get(key) for key in ("capabilities", "env", "infrastructure", "services")
    }


def test_only_a_stack_that_runs_here_has_services_without_containers(tmp_path: Path) -> None:
    _text, puddle = _config(tmp_path, "puddle")
    _text, pond = _config(tmp_path, "pond")
    assert puddle["infrastructure"] == {"container_backend": "none"}
    assert not pond["infrastructure"]


def test_a_puddle_whose_orchestrator_needs_containers_uses_them(tmp_path: Path) -> None:
    options = ["init", str(tmp_path / "big"), "--stack", "puddle", "--orchestrator", "dagster"]
    assert CliRunner().invoke(cli, options).exit_code == 0
    assert "container_backend: none" not in (tmp_path / "big" / "phlo.yaml").read_text()


@pytest.mark.parametrize(("source", "target"), [("puddle", "pond"), ("pond", "puddle")])
def test_a_moved_project_is_set_up_like_a_new_one(tmp_path: Path, source: str, target: str) -> None:
    text, _before = _config(tmp_path, source)
    _text, wanted = _config(tmp_path, target)
    moved = switch_config(yaml.safe_load(text), STACKS[source], STACKS[target], "dbos")
    assert {key: moved.get(key) for key in wanted} == wanted
    assert "# Secrets belong in the project's secrets" in render_changes(text, moved)


def test_switching_keeps_settings_and_services_the_stack_does_not_decide() -> None:
    config = yaml.safe_load(
        "env:\n  DUCKLAKE_CATALOG: postgres\n  PHLO_API_PORT: 4001\n"
        "services:\n  enabled: [seaweedfs, hasura]\n"
        "  dbos-worker:\n    enabled: true\n    environment: {A: b}\n"
    )
    pond, puddle, lake = STACKS["pond"], STACKS["puddle"], STACKS["lake"]
    moved = switch_config(config, pond, puddle, "dbos")
    assert moved["env"] == {"PHLO_API_PORT": 4001}
    assert moved["services"] == {
        "enabled": ["hasura"],
        "dbos-worker": {"environment": {"A": "b"}},
    }
    moved = switch_config(config, pond, lake, "dbos")
    assert moved["services"]["dbos-worker"] == {"enabled": True, "environment": {"A": "b"}}


def test_switching_refuses_a_catalogue_of_the_projects_own() -> None:
    config = {"env": {"DUCKLAKE_CATALOG": "postgresql://elsewhere/lake"}}
    with pytest.raises(ValueError, match="DUCKLAKE_CATALOG"):
        switch_config(config, STACKS["puddle"], STACKS["pond"], "dbos")


def test_a_lake_keeps_the_release_that_its_template_pins(tmp_path: Path) -> None:
    pinned = '[project]\ndependencies = ["phlo[defaults]==0.20.0"]\n'
    (tmp_path / "pyproject.toml").write_text(pinned, encoding="utf-8")

    apply_stack(tmp_path, STACKS["lake"])

    assert (tmp_path / "pyproject.toml").read_text(encoding="utf-8") == pinned
