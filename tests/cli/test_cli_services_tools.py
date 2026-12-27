"""The tools a lakehouse can have are listed in plain words, with how each one stands."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import jsonschema
import pytest
from click.testing import CliRunner

from phlo.cli.commands.services import tools as tools_module
from phlo.cli.commands.services.add import add_cmd
from phlo.cli.commands.services.tool_use import say_use, why_no_use, with_brought
from phlo.cli.templates.stacks import STACKS
from phlo.plugins.discovery.services import ServiceDiscovery
from phlo.plugins.discovery.tool_card import ToolCard
from phlo.plugins.registry_client import list_registry_plugins

pytestmark = pytest.mark.usefixtures("installed_once")


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / ".phlo").mkdir()
    (tmp_path / "phlo.yaml").write_text("name: shop\nservices:\n  enabled: [grafana, kafka]\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(tools_module, "running_services", lambda *_args: ["grafana", "loki"])
    monkeypatch.setattr(tools_module, "broken_among", lambda *_args: ["loki"])
    monkeypatch.setattr(tools_module, "stopped_among", lambda *_args: set())
    return tmp_path


def _listed() -> dict[str, dict]:
    result = CliRunner().invoke(tools_module.tools_cmd, ["--json"])
    assert result.exit_code == 0, result.output
    return {tool["name"]: tool for tool in json.loads(result.stdout)["data"]["tools"]}


def test_each_tool_says_how_it_stands(project: Path) -> None:
    tools = _listed()
    states = {
        name: tuple(tools[name][key] for key in ("added", "running", "failing"))
        for name in ("grafana", "kafka", "loki", "hasura")
    }
    assert states == {
        "grafana": (True, True, False),
        "kafka": (True, False, False),
        "loki": (True, True, True),
        "hasura": (False, False, False),
    }
    assert tools["grafana"]["port"] and tools["grafana"]["page"] is None
    # Named as people type it, not by its service.
    assert (tools["notebooks"]["service"], tools["notebooks"]["page"]) == (
        "phlo-notebook-kernels",
        "/notebooks",
    )
    assert not any(tool["in_container"] or tool["no_use"] for tool in tools.values())
    # What a lakehouse cannot do without is no tool.
    assert not {"postgres", "minio", "trino", "dagster"} & tools.keys()


def test_a_tool_that_someone_stopped_is_not_failing(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tools_module, "stopped_among", lambda _project, names: {"loki"} & names)
    assert not _listed()["loki"]["failing"]


def test_a_tool_whose_package_is_not_installed_is_listed_too(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    without = {
        name: service for name, service in ServiceDiscovery().discover().items() if name != "hasura"
    }
    monkeypatch.setattr(ServiceDiscovery, "discover", lambda _self: without)
    hasura = _listed()["hasura"]
    assert hasura["installed"] is False and hasura["title"] == "Hasura"


def test_a_tool_opens_at_the_port_the_project_gave_it(project: Path) -> None:
    (project / "phlo.yaml").write_text(
        "name: shop\nservices:\n  enabled: [grafana]\n  grafana:\n    ports: ['3999:3000']\n"
    )
    assert _listed()["grafana"]["port"] == 3999


def test_the_list_in_words(project: Path) -> None:
    said = CliRunner().invoke(tools_module.tools_cmd, []).output
    assert "Look at data" in said and "phlo services add <name> --check" in said
    assert any("loki" in line and "failing" in line for line in said.splitlines())


def test_a_lakehouse_without_containers_says_which_tools_do_not_work_there(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (project / "phlo.yaml").write_text(
        "infrastructure: {container_backend: none}\n" + STACKS["puddle"].capabilities_block()
    )
    tools = _listed()
    assert all(tool["in_container"] for tool in tools.values() if not tool["only_package"])
    works = {name for name, tool in tools.items() if tool["no_use"] is None}
    assert {"notebooks", "clickhouse", "clickstack", "kafka", "pgweb", "postgrest"} <= works
    assert not {"superset", "hasura", "catalog", "grafana", "openmetadata"} & works
    # It names the stacks that have what the tool asks for, and none for one that works.
    assert tools["superset"]["works_on"] == tools["openmetadata"]["works_on"] == ["lake"]
    assert tools["hasura"]["works_on"] == ["pond", "lake"]
    assert tools["pgweb"]["works_on"] == []
    assert tools["pgweb"]["web_page"] and not tools["kafka"]["web_page"]
    said = CliRunner().invoke(tools_module.tools_cmd, []).output
    assert f"Hasura does not work here. {tools['hasura']['no_use']}" in said
    assert "The other services run in a container here, which needs Docker or Podman." in said


def test_a_stack_in_containers_offers_only_the_tools_that_work_with_its_providers(
    project: Path,
) -> None:
    pond = "name: shop\n" + STACKS["pond"].capabilities_block()
    (project / "phlo.yaml").write_text(pond)
    tools = _listed()
    assert {name for name, tool in tools.items() if tool["no_use"]} == {"superset", "openmetadata"}
    assert "Trino" in tools["superset"]["no_use"]
    assert tools["superset"]["works_on"] == ["lake"]
    refused = CliRunner().invoke(add_cmd, ["superset", "--check"])
    assert refused.exit_code != 0
    assert f"Superset does not work in this lakehouse. {tools['superset']['no_use']}" in str(
        refused.output
    )
    assert "phlo services tools" in refused.output
    # Someone who chose the engine as a service of its own can use the tool.
    (project / "phlo.yaml").write_text(pond + "services:\n  enabled: [trino]\n")
    assert _listed()["superset"]["no_use"] is None


def test_a_tool_without_a_sentence_names_what_the_lakehouse_lacks() -> None:
    card = ToolCard(title="Charts", does="Draw.", group="look", needs={"query_engine": "fast"})
    said = why_no_use(card, {}, containers=True)
    assert said == "It needs fast, which this lakehouse does not have."
    picked = {"capabilities": {"defaults": {"query_engine": "fast"}}}
    assert why_no_use(card, picked, containers=True) is None


def test_the_registry_describes_tools_as_their_packages_do() -> None:
    """A tool that is not installed is described by the registry alone."""
    installed = {
        name: service.tool
        for name, service in ServiceDiscovery().discover().items()
        if service.tool is not None
    }
    published = {plugin.name: plugin.tool for plugin in list_registry_plugins()}
    assert not any(card.only_package for card in installed.values())
    # The notebooks come with the API, which every lakehouse with these pages has.
    assert installed.keys() - published.keys() == {"phlo-notebook-kernels"}
    assert {name: published[name] for name in installed.keys() & published.keys()} == {
        name: card for name, card in installed.items() if name in published
    }


def test_the_published_registry_follows_its_schema() -> None:
    registry = Path(__file__).parents[2] / "registry"
    schema = json.loads((registry / "schema" / "v1.json").read_text("utf-8"))
    jsonschema.validate(json.loads((registry / "plugins.json").read_text("utf-8")), schema)


def test_no_tool_runs_without_containers_yet() -> None:
    """The registry does not say which can, so the page takes it that each needs one."""
    assert [
        service.name
        for service in ServiceDiscovery().discover().values()
        if service.tool is not None and service.dev.get("command")
    ] == []


_GOOD = {"title": "Charts", "does": "Draw charts.", "group": "look"}


def test_a_tool_card_is_read_from_its_manifest() -> None:
    assert ToolCard.parse("charts", None) is None
    assert ToolCard.parse("charts", {**_GOOD, "opens": "8088"}) == ToolCard(
        title="Charts", does="Draw charts.", group="look", opens="8088"
    )


@pytest.mark.parametrize(
    "block",
    [
        "Charts",
        {**_GOOD, "name": "Charts"},
        {**_GOOD, "does": " "},
        {**_GOOD, "opens": 8088},
        {**_GOOD, "opens": "https://example.com"},
        {**_GOOD, "group": "other"},
        {**_GOOD, "only_package": "yes"},
        {**_GOOD, "guide": "http://example.com"},
        {"title": "Charts", "group": "look"},
    ],
)
def test_a_tool_card_with_a_mistake_names_its_service(block: object) -> None:
    with pytest.raises(ValueError, match="^charts: "):
        ToolCard.parse("charts", block)


def test_a_first_party_package_that_someone_adds_by_hand_is_on_the_list() -> None:
    """One that is missing here cannot be found by anyone who only sees Observatory."""
    listed = {plugin.package for plugin in list_registry_plugins() if plugin.tool}
    packages = {
        path.parent.name
        for path in (Path(__file__).parents[2] / "packages").glob("*/pyproject.toml")
    }
    # The parts of a stack, chosen with it or in its settings.
    stack = {
        *("phlo-airflow", "phlo-dagster", "phlo-dbos", "phlo-dbt", "phlo-transform"),
        *("phlo-nessie", "phlo-polaris", "phlo-iceberg", "phlo-delta", "phlo-ducklake"),
        *("phlo-minio", "phlo-rustfs", "phlo-seaweedfs", "phlo-s3", "phlo-gcs", "phlo-azure"),
        *("phlo-duckdb", "phlo-trino", "phlo-postgres"),
    }
    # These come with every stack.
    always = {
        *("phlo-api", "phlo-observatory", "phlo-monitor", "phlo-core-plugins", "phlo-dlt"),
        *("phlo-pandera", "phlo-alerting", "phlo-openbao", "phlo-oauth2-proxy"),
    }
    # Lineage is a part of the API. The others are for people who work on phlo.
    not_for_a_lakehouse = {"phlo-lineage", "phlo-testing", "phlo-observatory-example"}
    assert packages - listed == stack | always | not_for_a_lakehouse


def test_every_tool_says_what_someone_will_see_and_what_to_do(project: Path) -> None:
    tools = _listed()
    assert not [name for name, tool in tools.items() if not tool["shows"]]
    # A command stands below the sentence that says why to run it.
    assert not [name for name, tool in tools.items() if tool["first_command"] and not tool["first"]]


def test_a_service_starts_the_tools_that_it_brings() -> None:
    known = ServiceDiscovery().discover()
    brings = {name: set(service.tool.brings) for name, service in known.items() if service.tool}
    assert brings["grafana"] == {"prometheus", "loki", "alloy"}
    assert all(brought <= set(known[name].depends_on) for name, brought in brings.items())


def test_what_comes_with_a_tool_is_named_once() -> None:
    assert with_brought(["loki", "grafana"]) == ["loki", "grafana", "prometheus", "alloy"]
    assert with_brought(["snowflake"]) == ["snowflake", "sling"]


def test_adding_a_tool_says_what_to_do_first(capsys: pytest.CaptureFixture[str]) -> None:
    # The second by the name people type, which is not that of its service.
    say_use(["catalog", "notebooks"], added=True)
    said = capsys.readouterr().out
    assert "What you see: A new page in Observatory" in said
    assert "What to do first: " in said and "\n  phlo catalog sync\n" in said
    assert "How to use Notebooks: https://" in said


def test_a_tool_without_a_guide_links_to_its_homepage(capsys: pytest.CaptureFixture[str]) -> None:
    say_use(["mcp"], added=True)
    assert "How to use MCP server: https://github.com/phlohouse/phlo/" in capsys.readouterr().out


def test_the_registry_script_changes_nothing_that_is_up_to_date() -> None:
    root = Path(__file__).parents[2]
    done = subprocess.run(
        [sys.executable, "scripts/generate_plugin_registry_data.py", "--check"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr
