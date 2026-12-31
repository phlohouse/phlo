"""``phlo connect``: endpoints from capabilities, tool recipes, and the opt-in reader."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from click.testing import CliRunner

from phlo.cli.commands import connect as connect_cli
from phlo.connect import (
    ClientRecipe,
    ClientRoute,
    ConnectClient,
    ConnectContext,
    ConnectCredential,
    ConnectEndpoint,
    ConnectPlan,
    build_plan,
    fill_secrets,
    known_clients,
    load_context,
    secret_ref,
)
from phlo.connect.clients import BUILTIN_CLIENTS
from phlo.connect.context import expand
from phlo.connect.storage import object_store_endpoint

COMPOSE = {
    "services": {
        "trino": {"ports": ["127.0.0.1:${TRINO_PORT:-10005}:8080"]},
        "nessie": {"ports": [{"target": 19120, "published": "10003", "host_ip": "127.0.0.1"}]},
        "minio": {"ports": ["${MINIO_API_PORT:-10001}:9000/tcp", "10002:9001"]},
        "postgres": {},
    }
}


class Fixed:
    """An endpoint provider that always describes the same endpoint."""

    def __init__(self, endpoint: ConnectEndpoint | None) -> None:
        self.endpoint = endpoint

    def describe(self, context: ConnectContext) -> ConnectEndpoint | None:
        return self.endpoint


class Broken:
    def describe(self, context: ConnectContext) -> ConnectEndpoint | None:
        raise RuntimeError("catalogue settings unreadable")


def _trino(credential: ConnectCredential) -> ConnectEndpoint:
    return ConnectEndpoint(
        name="trino",
        protocol="trino",
        title="Trino SQL",
        url="https://localhost:10005",
        credential=credential,
        host="localhost",
        port=10005,
        tls=True,
        properties={"catalog": "iceberg"},
        ca_file="/p/.phlo/certs/ca.crt",
    )


def _iceberg() -> ConnectEndpoint:
    return ConnectEndpoint(
        name="nessie",
        protocol="iceberg_rest",
        title="Iceberg REST catalogue",
        url="http://localhost:10003/iceberg/",
        credential=ConnectCredential(sign_in="none", access="write"),
        properties={"warehouse": "warehouse", "location": "s3://lake/warehouse"},
    )


def _storage() -> ConnectEndpoint:
    context = ConnectContext(project_root=Path("/p"), services=COMPOSE["services"])
    endpoint = object_store_endpoint(
        context,
        service="minio",
        container_port=9000,
        access_key="minio",
        secret="MINIO_ROOT_PASSWORD",
        title="MinIO",
    )
    assert endpoint is not None
    return endpoint


def _project(tmp_path: Path, config: dict | None = None) -> Path:
    (tmp_path / "phlo.yaml").write_text(
        "# my project\nname: shop\n" + (yaml.safe_dump(config) if config else ""),
        encoding="utf-8",
    )
    (tmp_path / ".phlo").mkdir()
    (tmp_path / ".phlo" / "docker-compose.yml").write_text(yaml.safe_dump(COMPOSE))
    return tmp_path


def test_published_ports_are_read_from_the_generated_stack(tmp_path: Path) -> None:
    context = load_context(_project(tmp_path), env={"TRINO_PORT": "18080"})
    trino = context.published_port("trino", 8080)
    assert trino is not None and trino.port == 18080 and trino.loopback_only
    nessie = context.published_port("nessie", 19120)
    assert nessie is not None and nessie.port == 10003
    minio = context.published_port("minio", 9000)
    assert minio is not None and minio.port == 10001 and minio.bind == ""
    assert context.published_port("postgres", 5432) is None
    assert context.published_port("absent", 1) is None
    assert context.host == "localhost"


def test_compose_variables_expand_like_compose() -> None:
    env = {"SET": "1", "EMPTY": ""}
    assert expand("${SET:-2}", env) == "1"
    assert expand("${EMPTY:-2}", env) == "2"
    assert expand("${EMPTY-2}", env) == ""
    assert expand("${UNSET}", env) == ""


def test_connect_host_and_secrets_never_read(tmp_path: Path) -> None:
    root = _project(tmp_path, {"connect": {"host": "lake.example.com"}})
    secrets = root / ".phlo" / "secrets"
    secrets.mkdir()
    (secrets / ".env").write_text("TRINO_ADMIN_PASSWORD=do-not-read\n")
    context = load_context(root)
    assert context.host == "lake.example.com"
    assert "TRINO_ADMIN_PASSWORD" not in context.env


def test_paths_are_relative_when_the_reader_does_not_share_them(tmp_path: Path) -> None:
    root = _project(tmp_path, {"tls": {"enabled": True}})
    assert load_context(root).ca_file == str(root.resolve() / ".phlo/certs/ca.crt")
    assert load_context(root, show_paths_relative=True).ca_file == ".phlo/certs/ca.crt"


def test_every_tool_gets_the_first_endpoint_it_can_use() -> None:
    context = ConnectContext(project_root=Path("/p"))
    providers = {
        "trino": Fixed(
            _trino(
                ConnectCredential(
                    sign_in="password",
                    access="read",
                    user="phlo-reader",
                    secret="TRINO_READER_PASSWORD",
                )
            )
        ),
        "nessie": Fixed(_iceberg()),
        "minio": Fixed(_storage()),
    }
    plan = build_plan(context, providers, BUILTIN_CLIENTS)
    assert [endpoint.protocol for endpoint in plan.endpoints] == ["trino", "iceberg_rest", "s3"]
    for entry in plan.clients:
        assert entry.recipe is not None, entry.client.name
        expected = "trino" if "trino" in entry.client.protocols else "nessie"
        assert entry.recipe.endpoint == expected
    power_bi = plan.client("PowerBI")
    assert power_bi is not None and power_bi.recipe is not None
    assert power_bi.recipe.secrets() == ["TRINO_READER_PASSWORD"]
    duckdb = plan.client("duckdb")
    assert duckdb is not None and duckdb.recipe is not None
    assert duckdb.recipe.secrets() == ["MINIO_ROOT_PASSWORD"]


def test_engines_use_the_read_only_catalogue_and_need_a_reachable_storage_address() -> None:
    context = ConnectContext(project_root=Path("/p"))
    main = replace(_iceberg(), properties={**_iceberg().properties, "storage_address": "internal"})
    reader = replace(
        _iceberg(),
        name="nessie-reader",
        url="http://localhost:10013/iceberg/",
        credential=ConnectCredential(sign_in="none", access="read"),
        properties={**_iceberg().properties, "storage_address": "published"},
    )
    storage = Fixed(_storage())
    plan = build_plan(
        context,
        {"nessie": Fixed(main), "nessie-reader": Fixed(reader), "minio": storage},
        BUILTIN_CLIENTS,
    )
    assert [endpoint.name for endpoint in plan.endpoints][:2] == ["nessie-reader", "nessie"]
    for name in ("duckdb", "pyiceberg", "spark", "databricks", "snowflake"):
        entry = plan.client(name)
        assert entry is not None and entry.recipe is not None, name
        assert entry.recipe.endpoint == "nessie-reader"
    spark = plan.client("spark")
    assert spark is not None and spark.recipe is not None
    assert "spark.sql.iceberg.vectorization.enabled=false" in spark.recipe.snippet

    plan = build_plan(context, {"nessie": Fixed(main), "minio": storage}, BUILTIN_CLIENTS)
    for name in ("pyiceberg", "spark", "databricks"):
        entry = plan.client(name)
        assert entry is not None and entry.recipe is None, name
        assert "phlo connect --catalog on" in (entry.unavailable or "")
    for name in ("duckdb", "snowflake"):
        entry = plan.client(name)
        assert entry is not None and entry.recipe is not None, name


def test_engine_recipes_trust_the_stack_over_tls() -> None:
    context = ConnectContext(project_root=Path("/p"))
    catalogue = replace(_iceberg(), tls=True, ca_file="/p/.phlo/certs/ca.crt")
    storage = replace(_storage(), tls=True, ca_file="/p/.phlo/certs/ca.crt")
    plan = build_plan(
        context, {"nessie": Fixed(catalogue), "minio": Fixed(storage)}, BUILTIN_CLIENTS
    )
    duckdb = plan.client("duckdb")
    assert duckdb is not None and duckdb.recipe is not None
    assert "SET ca_cert_file = '/p/.phlo/certs/ca.crt';" in duckdb.recipe.snippet
    pyiceberg = plan.client("pyiceberg")
    assert pyiceberg is not None and pyiceberg.recipe is not None
    assert '"ssl": {"cabundle": "/p/.phlo/certs/ca.crt"}' in pyiceberg.recipe.snippet
    assert any("AWS_CA_BUNDLE=/p/.phlo/certs/ca.crt" in step for step in pyiceberg.recipe.steps)


def test_recipes_name_secrets_and_never_hold_them() -> None:
    context = ConnectContext(project_root=Path("/p"))
    providers = {
        "trino": Fixed(
            _trino(
                ConnectCredential(
                    sign_in="password", access="write", user="admin", secret="TRINO_ADMIN_PASSWORD"
                )
            )
        ),
        "nessie": Fixed(_iceberg()),
        "minio": Fixed(_storage()),
    }
    for entry in build_plan(context, providers, BUILTIN_CLIENTS).clients:
        recipe = entry.recipe
        assert recipe is not None
        text = "\n".join([*recipe.steps, recipe.snippet or "", *(f.value for f in recipe.fields)])
        shown = fill_secrets(text)
        assert "{{secret:" not in shown
        for name in recipe.secrets():
            assert f"<{name}>" in shown
            assert fill_secrets(text, {name: "s3cr3t"}).count("s3cr3t") >= 1


def test_a_tool_without_its_endpoint_says_why() -> None:
    context = ConnectContext(project_root=Path("/p"))
    plan = build_plan(context, {"nessie": Fixed(_iceberg())}, BUILTIN_CLIENTS)
    power_bi = plan.client("powerbi")
    assert power_bi is not None and power_bi.recipe is None
    assert power_bi.unavailable == "this stack has no Trino SQL endpoint or DuckLake catalogue"
    duckdb = plan.client("duckdb")
    assert duckdb is not None and duckdb.recipe is None
    assert "object store" in (duckdb.unavailable or "")


def test_a_broken_provider_is_reported_and_others_still_show() -> None:
    context = ConnectContext(project_root=Path("/p"))
    plan = build_plan(context, {"a": Broken(), "nessie": Fixed(_iceberg())}, BUILTIN_CLIENTS)
    assert plan.problems == ("a: catalogue settings unreadable",)
    assert [endpoint.name for endpoint in plan.endpoints] == ["nessie"]


def test_duckdb_prefers_a_ducklake_and_attaches_it_read_only() -> None:
    lake = ConnectEndpoint(
        name="ducklake",
        protocol="ducklake",
        title="DuckLake catalogue",
        url="ducklake:sqlite:/p/.phlo/ducklake/catalog.sqlite",
        credential=ConnectCredential(sign_in="file", access="read"),
        properties={"data_path": "/p/.phlo/ducklake/data/", "catalog_name": "lake"},
    )
    context = ConnectContext(project_root=Path("/p"))
    plan = build_plan(
        context, {"ducklake": Fixed(lake), "nessie": Fixed(_iceberg())}, BUILTIN_CLIENTS
    )
    duckdb = plan.client("duckdb")
    assert duckdb is not None and duckdb.recipe is not None
    assert duckdb.recipe.endpoint == "ducklake"
    assert "AS lake (DATA_PATH '/p/.phlo/ducklake/data/', OVERRIDE_DATA_PATH true, READ_ONLY)" in (
        duckdb.recipe.snippet or ""
    )


def _ducklake(**changes) -> ConnectEndpoint:
    """A lake on disk, or with ``changes`` one that several people share."""
    return replace(
        ConnectEndpoint(
            name="ducklake",
            protocol="ducklake",
            title="DuckLake catalogue",
            url="ducklake:sqlite:/p/catalog.sqlite",
            credential=ConnectCredential(sign_in="file", access="read"),
            properties={
                "data_path": "/p/data/",
                "connection_name": "phlo_shop",
                "duckdb_version": "2.0",
            },
        ),
        **changes,
    )


def _shared_ducklake() -> ConnectEndpoint:
    return _ducklake(
        url=f"ducklake:postgres:postgresql://me:{secret_ref('PG_PASSWORD')}@localhost/phlo",
        credential=ConnectCredential(
            sign_in="access_key", access="write", user="key", secret="STORE_KEY"
        ),
        properties={
            "data_path": "s3://lake/ducklake/",
            "metadata_schema": "ducklake",
            "connection_name": "phlo_shop",
            "storage_address": "stack",
        },
    )


def _plan(*endpoints: ConnectEndpoint) -> ConnectPlan:
    context = ConnectContext(project_root=Path("/p"))
    return build_plan(context, {item.name: Fixed(item) for item in endpoints}, BUILTIN_CLIENTS)


DUCKDB_TOOLS = ("powerbi", "tableau", "metabase", "dbeaver", "jdbc", "python", "duckdb")


def test_a_lake_on_disk_serves_every_tool_that_carries_duckdb() -> None:
    plan = _plan(_ducklake())
    for name in DUCKDB_TOOLS:
        entry = plan.client(name)
        assert entry is not None and entry.recipe is not None, name
        assert "trino" not in f"{entry.recipe} {entry.description} {entry.docs_url}".lower(), name
        assert any("2.0 or later" in step or ">=2.0" in step for step in entry.recipe.steps), name
    dbeaver = plan.client("dbeaver")
    assert dbeaver is not None and dbeaver.recipe is not None
    assert dbeaver.recipe.fields[0].value.startswith(
        "jdbc:duckdb:ducklake:sqlite:/p/catalog.sqlite;access_mode=READ_ONLY"
    )
    assert dbeaver.recipe.snippet is None


def test_a_shared_lake_is_saved_once_and_opened_by_name() -> None:
    plan = _plan(_shared_ducklake(), _storage())
    for name in ("powerbi", "metabase", "dbeaver", "jdbc"):
        entry = plan.client(name)
        assert entry is not None and entry.recipe is not None, name
        address = entry.recipe.fields[0].value
        assert "ducklake:phlo_shop" in address and "{{secret:" not in address
        snippet = entry.recipe.snippet or ""
        assert "CREATE OR REPLACE PERSISTENT SECRET phlo_shop (" in snippet
        assert "METADATA_SCHEMA 'ducklake'" in snippet
        assert "ENDPOINT 'localhost:10001'" in snippet
        assert entry.recipe.secrets() == ["MINIO_ROOT_PASSWORD", "PG_PASSWORD"]
        assert any("unencrypted" in note for note in entry.recipe.notes)
    # These run SQL as they connect, so nothing is saved on the computer.
    for name in ("tableau", "python", "duckdb"):
        entry = plan.client(name)
        assert entry is not None and entry.recipe is not None, name
        assert "PERSISTENT" not in (entry.recipe.snippet or "")


def test_a_bucket_with_the_stacks_certificate_is_trusted_or_refused() -> None:
    store = replace(_storage(), tls=True, ca_file="/p/ca.crt")
    plan = _plan(_shared_ducklake(), store)
    jdbc, duckdb, power_bi = (plan.client(name) for name in ("jdbc", "duckdb", "powerbi"))
    assert jdbc is not None and jdbc.recipe is not None
    assert jdbc.recipe.fields[0].value.endswith(";ca_cert_file=/p/ca.crt")
    assert duckdb is not None and duckdb.recipe is not None
    assert "SET ca_cert_file = '/p/ca.crt';" in (duckdb.recipe.snippet or "")
    assert power_bi is not None and power_bi.recipe is None
    assert "certificate" in (power_bi.unavailable or "")


def test_a_path_the_reader_cannot_use_as_it_is_says_so() -> None:
    relative = _ducklake(
        url="ducklake:sqlite:.phlo/catalog.sqlite",
        properties={"data_path": ".phlo/data/", "catalog_file": ".phlo/catalog.sqlite"},
    )
    for lake, expected in ((relative, True), (_ducklake(), False)):
        entry = _plan(lake).client("dbeaver")
        assert entry is not None and entry.recipe is not None
        assert any("full path" in note for note in entry.recipe.notes) is expected


def test_a_tool_that_cannot_read_a_ducklake_says_what_would_help() -> None:
    plan = _plan(_ducklake())
    for name in ("looker", "pyiceberg", "spark", "databricks", "snowflake"):
        entry = plan.client(name)
        assert entry is not None and entry.recipe is None, name
        assert entry.client.limits and entry.client.limits in (entry.unavailable or "")
        assert "phlo migrate stack lake" in (entry.advice or "")
    snowflake = plan.client("snowflake")
    assert snowflake is not None and "@phlo.export" in (snowflake.advice or "")


def test_a_server_comes_before_the_files() -> None:
    trino = _trino(ConnectCredential(sign_in="none", access="write"))
    entry = _plan(trino, _ducklake()).client("dbeaver")
    assert entry is not None and entry.recipe is not None
    assert entry.recipe.endpoint == "trino"


def test_a_package_teaches_a_known_tool_another_way_in(monkeypatch: pytest.MonkeyPatch) -> None:
    mine = ConnectClient(
        "dbeaver",
        "DBeaver",
        "sql",
        {"otherdb": ClientRoute(lambda endpoint, _: ClientRecipe(endpoint.name, ("Open it.",)))},
    )
    registry = SimpleNamespace(list=lambda family: [SimpleNamespace(provider=mine)])
    monkeypatch.setattr("phlo.application.discovery.discover_capabilities", lambda **_: None)
    monkeypatch.setattr("phlo.capabilities.registry.get_capability_registry", lambda: registry)
    before = next(client for client in BUILTIN_CLIENTS if client.name == "dbeaver")
    dbeaver = next(client for client in known_clients() if client.name == "dbeaver")
    assert (dbeaver.description, dbeaver.docs_url) == (before.description, before.docs_url)
    assert dbeaver.protocols == ("otherdb", "trino", "ducklake")


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    root = _project(tmp_path)
    providers = {
        "trino": Fixed(
            _trino(
                ConnectCredential(
                    sign_in="password",
                    access="read",
                    user="phlo-reader",
                    secret="TRINO_READER_PASSWORD",
                )
            )
        ),
    }
    monkeypatch.setattr("phlo.connect.plan.endpoint_providers", lambda: providers)
    monkeypatch.setattr("phlo.connect.plan.known_clients", lambda: list(BUILTIN_CLIENTS))
    return root


def _run(*args: str):
    return CliRunner().invoke(connect_cli.connect_cmd, list(args))


def test_a_secret_in_an_address_is_shown_by_name(capsys: pytest.CaptureFixture[str]) -> None:
    lake = ConnectEndpoint(
        name="ducklake",
        protocol="ducklake",
        title="DuckLake catalogue",
        url=f"ducklake:postgres:postgresql://me:{secret_ref('POSTGRES_PASSWORD')}@localhost/phlo",
        credential=ConnectCredential(sign_in="file", access="read"),
    )
    shown = "postgresql://me:<POSTGRES_PASSWORD>@localhost/phlo"
    connect_cli._print_plan(ConnectPlan(endpoints=(lake,), clients=()))
    assert shown in capsys.readouterr().out
    assert connect_cli.endpoint_dict(lake)["url"].endswith(shown)


def test_cli_lists_endpoints_and_tools(project: Path) -> None:
    result = _run()
    assert result.exit_code == 0, result.output
    assert "Trino SQL\n  Address   https://localhost:10005" in result.output
    assert "user and password as phlo-reader, read access" in result.output
    assert "powerbi" in result.output
    assert "not available: this stack has no" in result.output


def test_cli_prints_a_recipe_without_secrets_unless_asked(project: Path) -> None:
    secrets = project / ".phlo" / "secrets"
    secrets.mkdir()
    (secrets / ".env").write_text("TRINO_READER_PASSWORD=reader-pw\n")
    result = _run("python")
    assert result.exit_code == 0, result.output
    assert "<TRINO_READER_PASSWORD>" in result.output
    assert "reader-pw" not in result.output
    shown = _run("python", "--show-secrets", "--json")
    assert shown.exit_code == 0, shown.output
    data = json.loads(shown.output)["data"]
    assert 'BasicAuthentication("phlo-reader", "reader-pw")' in data["client"]["recipe"]["snippet"]


def test_cli_refuses_an_unknown_tool(project: Path) -> None:
    result = _run("excel")
    assert result.exit_code == 1
    assert "Unknown tool 'excel'" in result.output


def test_reader_needs_query_sign_in(project: Path) -> None:
    result = _run("--reader", "on")
    assert result.exit_code == 1
    assert "needs query sign-in" in result.output
    assert "connect" not in yaml.safe_load((project / "phlo.yaml").read_text())


def test_reader_on_and_off_edit_only_the_connect_block(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (project / "phlo.yaml").write_text(
        "# my project\nname: shop\nquery_auth:\n  enabled: true\n", encoding="utf-8"
    )
    applied: list[bool] = []
    monkeypatch.setattr(
        connect_cli, "_apply_reader", lambda config, **_: applied.append(config.get("connect", {}))
    )
    assert _run("--reader", "on").exit_code == 0
    text = (project / "phlo.yaml").read_text()
    assert text.startswith("# my project\n")
    assert yaml.safe_load(text)["connect"] == {"reader": True}
    assert "connect.reader is on already" in _run("--reader", "on").output
    assert _run("--reader", "off").exit_code == 0
    assert "connect" not in yaml.safe_load((project / "phlo.yaml").read_text())
    assert applied == [{"reader": True}, {}]


def test_catalog_needs_a_package_that_provides_one(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(connect_cli, "_catalog_services", list)
    result = _run("--catalog", "on")
    assert result.exit_code == 1
    assert "install phlo-nessie" in result.output
    assert "connect" not in yaml.safe_load((project / "phlo.yaml").read_text())


def test_catalog_on_and_off_record_the_setting_and_apply_it(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(connect_cli, "_catalog_services", lambda: ["nessie-reader"])
    applied: list[tuple[dict, bool]] = []
    monkeypatch.setattr(
        connect_cli,
        "_apply_catalog",
        lambda config, *, enable, **_: applied.append((config.get("connect", {}), enable)),
    )
    result = _run("--catalog", "on")
    assert result.exit_code == 0, result.output
    assert "read-only catalogue" in result.output
    assert yaml.safe_load((project / "phlo.yaml").read_text())["connect"] == {"catalog": True}
    # Already on: phlo.yaml stays, but a stack that lacks the catalogue gets it.
    assert "connect.catalog is on already" in _run("--catalog", "on").output
    assert _run("--catalog", "off").exit_code == 0
    assert "connect" not in yaml.safe_load((project / "phlo.yaml").read_text())
    assert applied == [({"catalog": True}, True), ({"catalog": True}, True), ({}, False)]


def test_reader_and_catalog_are_set_one_at_a_time(project: Path) -> None:
    result = _run("--reader", "on", "--catalog", "on")
    assert result.exit_code == 1
    assert "on its own" in result.output


@pytest.mark.parametrize("setup_ran", [True, False])
def test_reader_on_brings_a_reconfigured_stack_up_to_date_first(
    project: Path, monkeypatch: pytest.MonkeyPatch, setup_ran: bool
) -> None:
    """An engine recreated alone, before the certificates it needs exist, never starts."""
    from phlo.plugins.compose.query_auth import IDENTITIES_CONFIG

    services = {
        "trino": {
            "configs": [{"source": IDENTITIES_CONFIG}],
            "depends_on": {"nessie": {}},
        },
        "nessie": {"depends_on": {"phlo-tls-setup": {}}},
        "phlo-tls-setup": {},
    }
    created = ("nessie", "trino", *(("phlo-tls-setup",) if setup_ran else ()))
    stack = SimpleNamespace(
        running_services=lambda: ("nessie", "trino"), created_services=lambda: created
    )
    calls: list[tuple[list[str], bool]] = []
    monkeypatch.setattr(connect_cli, "regenerate", lambda config: True)
    monkeypatch.setattr(connect_cli, "stack", lambda: stack)
    monkeypatch.setattr(
        "phlo.connect.context.load_context", lambda root: SimpleNamespace(services=services)
    )
    monkeypatch.setattr(
        connect_cli,
        "bring_up",
        lambda names, *, output_json, new=False: calls.append((names, new)),
    )

    connect_cli._apply_reader({}, restart=True, output_json=True)

    recreated = (["trino"], False)
    assert calls == ([recreated] if setup_ran else [(["nessie", "trino"], True), recreated])
