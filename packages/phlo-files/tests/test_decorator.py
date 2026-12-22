"""``@phlo.ingest.files`` loads the catalogue and content tables through an engine."""

from __future__ import annotations

import json
from types import SimpleNamespace

import dlt
import phlo
import pytest
from phlo.capabilities.specs import MaterializeResult
from phlo.config.env import use_project_root
from phlo.exceptions import PhloConfigError
from phlo.logging import get_logger
from pyiceberg.catalog.sql import SqlCatalog

from phlo_files import decorator
from phlo_files.decorator import clear_file_assets, get_file_assets, row_engine

KEY = "k" * 64


@pytest.fixture
def lakehouse(project, monkeypatch):
    from phlo_iceberg.resource import IcebergResource

    warehouse = project / "warehouse"
    warehouse.mkdir()
    catalog = SqlCatalog(
        "files", uri=f"sqlite:///{project / 'catalog.db'}", warehouse=warehouse.as_uri()
    )
    for module in ("tables", "resource", "catalog"):
        monkeypatch.setattr(f"phlo_iceberg.{module}.get_catalog", lambda ref: catalog)
    monkeypatch.setattr(
        "phlo_dlt.decorator._resolve_table_store_capability",
        lambda runtime: (IcebergResource(), "iceberg"),
    )

    def setup_pipeline(pipeline_name, dataset_name):
        pipeline = dlt.pipeline(
            pipeline_name=pipeline_name,
            destination=dlt.destinations.filesystem(bucket_url=str(project / "bucket")),
            dataset_name=dataset_name,
            pipelines_dir=str(project / "pipelines"),
        )
        return pipeline, project / "pipelines" / pipeline_name

    monkeypatch.setattr("phlo_dlt.dlt_helpers.setup_dlt_pipeline", setup_pipeline)
    secrets = project / ".phlo" / "secrets"
    secrets.mkdir(parents=True)
    (secrets / ".env").write_text(f"PHLO_PII_HASH_KEY={KEY}\nINBOX=inbox\n")
    clear_file_assets()
    with use_project_root(project):
        yield catalog
    clear_file_assets()
    catalog.engine.dispose()


def run(key: str, tags: dict[str, str] | None = None) -> list:
    spec = next(spec for spec in get_file_assets() if spec.key == key)
    runtime = SimpleNamespace(
        run_id=f"run-{key}",
        partition_key=None,
        tags={"phlo/ref": "main", "phlo/project_id": "files-test", **(tags or {})},
        resources={},
        logger=get_logger("files-test"),
    )
    return list(spec.run.fn(runtime))


def rows(catalog: SqlCatalog, table: str) -> list[dict]:
    namespace = next(iter(catalog.list_namespaces()))[0]
    return catalog.load_table(f"{namespace}.{table}").scan().to_arrow().to_pylist()


def declare(**options):
    @phlo.ingest.files(name="docs", location="${INBOX}", **options)
    def docs(file, metadata):
        """Documents dropped into the inbox."""
        return {"folder": file.path.split("/")[0]} if file.name == "notes.txt" else None

    return docs


def test_phlo_ingest_files_resolves_from_the_installed_provider():
    assert "files" in phlo.ingest.providers()
    assert phlo.ingest.files is not None
    with pytest.raises(AttributeError, match="not installed"):
        phlo.ingest.nonexistent_engine  # noqa: B018  # reason: attribute access is the test


def test_two_assets_with_lineage_watch_and_full_refresh(lakehouse):
    declare(cron="0 * * * *")
    catalogue, content = get_file_assets()
    assert (catalogue.key, content.key) == ("files_docs", "files_docs_content")
    assert content.deps == ["files_docs"]
    assert catalogue.run.watch is not None and catalogue.run.watch.interval_seconds == 60
    assert catalogue.run.watch.with_assets == ("files_docs_content",)
    assert content.run.watch is None
    assert catalogue.run.cron == "0 * * * *" and content.run.cron is None
    assert catalogue.metadata["table_name"] == "docs_files"
    assert content.metadata["table_name"] == "docs_file_content"
    assert catalogue.metadata["files/location"] == "${INBOX}"
    assert catalogue.tags["phlo/full_refresh"] == "supported"
    assert catalogue.tags["asset_type"] == "ingestion"
    assert catalogue.description == "Documents dropped into the inbox."
    assert catalogue.partitions is None


def test_runs_load_both_tables_and_only_changes_afterwards(lakehouse, project):
    declare()
    [*_, result] = run("files_docs")
    assert isinstance(result, MaterializeResult) and result.status == "success"
    run("files_docs_content")
    files = {row["path"]: row for row in rows(lakehouse, "docs_files")}
    assert len(files) == 16
    assert json.loads(files["notes.txt"]["metadata"])["folder"] == "notes.txt"
    content = rows(lakehouse, "docs_file_content")
    pdf = next(row for row in content if row["path"] == "report.pdf")
    assert pdf["file_version"] == files["report.pdf"]["version"]
    assert pdf["text"] == "Hello PDF"
    assert "_phlo_row_id" in pdf

    source = get_file_assets()[0].run.watch
    assert source.fn() is None
    [result] = [r for r in run("files_docs") if isinstance(r, MaterializeResult)]
    assert result.status == "no_data"

    (project / "inbox" / "notes.txt").write_text("changed")
    assert source.fn() is not None
    run("files_docs")
    run("files_docs_content")
    assert source.fn() is None
    texts = [
        row["text"] for row in rows(lakehouse, "docs_file_content") if row["path"] == "notes.txt"
    ]
    assert sorted(texts) == ["changed", "line one\nline two"]


def test_failed_write_leaves_state_so_the_next_run_retries(lakehouse, monkeypatch):
    declare()
    monkeypatch.setattr(
        "phlo_dlt.executor.merge_to_table_store",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("store down")),
    )
    with pytest.raises(Exception, match="store down"):
        run("files_docs")
    assert get_file_assets()[0].run.watch.fn() is not None


def test_pii_and_retention_route_to_the_table_with_the_column(lakehouse):
    declare(
        pii={"text": "redact", "metadata": "redact"},
        retention={"column": "extracted_at", "keep": "30d"},
    )
    catalogue, content = get_file_assets()
    assert catalogue.metadata["pii"] == {"metadata": "redact"}
    assert content.metadata["pii"] == {"text": "redact"}
    run("files_docs")
    run("files_docs_content")
    assert {row["text"] for row in rows(lakehouse, "docs_file_content") if row["text"]} == {
        "[REDACTED]"
    }


def test_every_file_is_loaded_again_when_the_table_is_gone(lakehouse, monkeypatch):
    """The state must not keep a table empty after a drop or a move to another store."""
    from phlo_iceberg.resource import IcebergResource

    store = SimpleNamespace(provider=IcebergResource(), support=None)
    discovered: list[bool] = []
    monkeypatch.setattr(
        "phlo.application.discovery.discover_capabilities", lambda **_k: discovered.append(True)
    )
    monkeypatch.setattr(
        "phlo_files.decorator.resolve_capability", lambda *_a, **_k: store if discovered else None
    )
    declare()
    run("files_docs")
    before = len(rows(lakehouse, "docs_files"))
    namespace = next(iter(lakehouse.list_namespaces()))[0]
    lakehouse.drop_table(f"{namespace}.docs_files")

    discovered.clear()  # the next run is a new process, which has discovered nothing yet
    [*_, result] = run("files_docs")
    assert result.status == "success"
    assert len(rows(lakehouse, "docs_files")) == before


def test_full_refresh_tag_reads_every_file_again(lakehouse):
    declare()
    run("files_docs")
    [result] = [
        r
        for r in run("files_docs", {"phlo/full_refresh_asset": "files_docs"})
        if isinstance(r, MaterializeResult)
    ]
    assert result.status == "success"


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"name": "Bad Name"}, "lower case"),
        ({"location": "ftp://host/x"}, "unsupported location scheme"),
        ({"location": "sftp://me:secret@host/x"}, "not in the location URL"),
        ({"location": ""}, "must not be empty"),
        ({"watch": 5}, "at least 10 seconds"),
        ({"max_file_bytes": 0}, "must be positive"),
        ({"pii": {"nope": "drop"}}, "neither table"),
        ({"retention": {"column": "nope", "keep": "1d"}}, "neither table"),
        ({"parsers": {"*.x": "missing"}}, "No file parser named"),
        ({"engine": "sling"}, "cannot load rows"),
    ],
)
def test_declaration_errors(options, message):
    arguments = {"name": "docs", "location": "inbox", **options}
    with pytest.raises(PhloConfigError, match=message):
        decorator.files(**arguments)(lambda: None)


def test_engine_is_chosen_by_capability(monkeypatch):
    assert row_engine().metadata.name == "dlt"
    assert row_engine("dlt").metadata.name == "dlt"

    from phlo.plugins.discovery.registry import get_global_registry

    registry = get_global_registry()
    original = registry.list

    monkeypatch.setattr(
        registry,
        "list",
        lambda family: ["files"] if family == "ingestion_provider" else original(family),
    )
    with pytest.raises(PhloConfigError, match="no installed ingestion engine"):
        row_engine()
