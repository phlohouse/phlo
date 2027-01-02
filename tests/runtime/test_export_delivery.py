"""Export delivery: named destinations in phlo.yaml, chosen by URL, delivered in commit order."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import phlo
from phlo.capabilities import ExportDestinationSpec
from phlo.capabilities.export_destinations import (
    DeliveryFile,
    DeliveryReceipt,
    ExportDelivery,
    ExportDeliveryError,
    ExportTarget,
    check_table_options,
    deliver_file_set,
    delivery_paths,
    json_nested_columns,
    read_arrow,
    split_table,
    table_loads,
)
from phlo.capabilities.registry import clear_capabilities, get_capability_registry
from phlo.capabilities.runtime import RuntimeRouting
from phlo.config_schema import ProjectConfig
from phlo.export_delivery import (
    ExportDeliveryFailed,
    ExportsConfigError,
    build_delivery,
    deliver,
    resolve_targets,
)
from phlo.exports import ExportContext, resolve_current_export


class RecordingDestination:
    """Accepts URLs with its scheme and keeps every delivery it was given."""

    def __init__(self, scheme: str, score: int = 10, fail: bool = False) -> None:
        self.scheme = scheme
        self.score = score
        self.fail = fail
        self.deliveries: list[tuple[ExportTarget, ExportDelivery]] = []

    def match(self, url: str) -> int:
        return self.score if url.startswith(f"{self.scheme}://") else 0

    def check(self, target: ExportTarget) -> None:
        if target.options.get("bad"):
            raise ValueError("bad is not allowed")

    def probe(self, target: ExportTarget) -> str:
        return "ok"

    def deliver(self, target: ExportTarget, delivery: ExportDelivery) -> DeliveryReceipt:
        if self.fail:
            raise ExportDeliveryError("refused")
        self.deliveries.append((target, delivery))
        return DeliveryReceipt(location=f"{self.scheme}://somewhere", items=("a",))


@pytest.fixture(autouse=True)
def isolated_registry():
    families = ("asset", "export_destination")
    previous = {family: get_capability_registry().list(family) for family in families}
    for family in families:
        clear_capabilities(family)
    yield
    for family in families:
        clear_capabilities(family)
        for spec in previous[family]:
            get_capability_registry().register(family, spec)


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    return tmp_path


def configure(project: Path, destinations: dict) -> None:
    import yaml

    (project / "phlo.yaml").write_text(
        yaml.safe_dump({"name": "t", "exports": {"destinations": destinations}}), encoding="utf-8"
    )


def install(*destinations: tuple[str, RecordingDestination]) -> None:
    for name, provider in destinations:
        get_capability_registry().register(
            "export_destination", ExportDestinationSpec(name=name, provider=provider)
        )


def test_config_accepts_a_bare_url_and_passes_other_keys_to_the_destination() -> None:
    config = ProjectConfig.model_validate(
        {
            "exports": {
                "destinations": {
                    "acme": "s3://acme/drop",
                    "globex": {"to": "sftp://h/x", "layout": "latest", "password": "${P}"},
                }
            }
        }
    )
    assert config.exports is not None
    acme, globex = config.exports.destinations["acme"], config.exports.destinations["globex"]
    assert (acme.to, acme.layout, acme.options()) == ("s3://acme/drop", "runs", {})
    assert (globex.layout, globex.options()) == ("latest", {"password": "${P}"})


@pytest.mark.parametrize(
    "destinations",
    [
        {"Bad Name": "s3://x/y"},
        {"acme": {"layout": "runs"}},
        {"acme": {"to": "s3://x", "layout": "x"}},
    ],
)
def test_config_rejects_bad_destinations(destinations: dict) -> None:
    with pytest.raises(ValueError):
        ProjectConfig.model_validate({"exports": {"destinations": destinations}})


def test_resolve_expands_secrets_and_picks_the_most_specific_destination(project, monkeypatch):
    monkeypatch.setenv("ACME_KEY", "s3cr3t")
    configure(project, {"acme": {"to": "mem://bucket", "key": "${ACME_KEY}"}})
    generic, specific = RecordingDestination("mem", 1), RecordingDestination("mem", 5)
    install(("generic", generic), ("specific", specific))
    (resolved,) = resolve_targets(["acme"])
    assert resolved.destination is specific
    assert resolved.target.options == {"key": "s3cr3t"}
    assert resolved.label == "mem://bucket"


def test_resolve_fails_closed(project, monkeypatch):
    monkeypatch.delenv("MISSING_SECRET", raising=False)
    configure(
        project,
        {
            "nobody": "zip://x",
            "secretless": {"to": "mem://x", "key": "${MISSING_SECRET}"},
            "tied": "tie://x",
            "rejected": {"to": "mem://x", "bad": True},
        },
    )
    install(
        ("mem", RecordingDestination("mem")),
        ("tie_a", RecordingDestination("tie")),
        ("tie_b", RecordingDestination("tie")),
    )
    with pytest.raises(ExportsConfigError, match="has no 'unknown'"):
        resolve_targets(["unknown"])
    with pytest.raises(ExportsConfigError, match="no installed export destination recognises"):
        resolve_targets(["nobody"])
    with pytest.raises(ExportsConfigError, match="MISSING_SECRET is not set.*phlo secrets set"):
        resolve_targets(["secretless"])
    with pytest.raises(ExportsConfigError, match="both claim"):
        resolve_targets(["tied"])
    with pytest.raises(ExportsConfigError, match="bad is not allowed"):
        resolve_targets(["rejected"])


def test_errors_never_show_a_credential_in_the_url(project, monkeypatch):
    monkeypatch.setenv("PW", "hunter2")
    configure(project, {"acme": "zip://user:${PW}@host/path"})
    install(("mem", RecordingDestination("mem")))
    with pytest.raises(ExportsConfigError) as raised:
        resolve_targets(["acme"])
    assert "hunter2" not in str(raised.value)
    assert "zip://host" in str(raised.value)


@pytest.mark.parametrize(
    ("deliver_to", "message"),
    [("acme", "list of destination names"), (["a", "a"], "distinct"), ([""], "non-empty")],
)
def test_deliver_to_is_validated_at_declaration(tmp_path, deliver_to, message):
    with pytest.raises(ValueError, match=message):
        phlo.export(name="x", destination=tmp_path, outputs={"a": "a.csv"}, deliver_to=deliver_to)


def execute(run_id: str = "run-1"):
    spec = get_capability_registry().list("asset")[0]
    runtime = SimpleNamespace(
        routing=RuntimeRouting(run_id=run_id),
        run_id=run_id,
        resources={},
        tags={},
        partition_key=None,
    )
    return next(iter(spec.run.fn(runtime)))


def declare(tmp_path: Path, calls: list[str], deliver_to: list[str]) -> None:
    @phlo.export(
        name="survey",
        destination=tmp_path / "exports",
        outputs={"catalog": "catalog.csv", "notes": "docs/notes.txt"},
        deliver_to=deliver_to,
    )
    def write(context: ExportContext) -> None:
        calls.append(context.run_id)
        (context.staging_dir / "catalog.csv").write_text("star,ra\nVega,279.2\n")
        (context.staging_dir / "docs").mkdir()
        (context.staging_dir / "docs/notes.txt").write_text("hello")


def test_export_delivers_the_published_set_to_every_destination(project):
    configure(project, {"acme": "mem://acme", "globex": {"to": "mem://globex", "layout": "latest"}})
    destination = RecordingDestination("mem")
    install(("mem", destination))
    calls: list[str] = []
    declare(project, calls, ["acme", "globex"])

    result = execute()

    assert calls == ["run-1"]
    deliveries = result.metadata["phlo/export_deliveries"]
    assert [(row["destination"], row["status"], row["layout"]) for row in deliveries] == [
        ("acme", "delivered", "runs"),
        ("globex", "delivered", "latest"),
    ]
    _, delivery = destination.deliveries[0]
    assert delivery.export == "survey"
    assert delivery.run_id == "run-1"
    assert [(item.name, item.path) for item in delivery.files] == [
        ("catalog", "catalog.csv"),
        ("notes", "docs/notes.txt"),
    ]
    assert [artifact["uri"] for artifact in delivery.manifest["artifacts"]] == [
        "catalog.csv",
        "docs/notes.txt",
    ]
    assert get_capability_registry().list("asset")[0].metadata["phlo/export_deliver_to"] == [
        "acme",
        "globex",
    ]


def test_missing_destination_fails_before_the_writer_runs(project):
    configure(project, {"acme": "mem://acme"})
    install(("mem", RecordingDestination("mem")))
    calls: list[str] = []
    declare(project, calls, ["acme", "globex"])
    with pytest.raises(ExportsConfigError, match="globex"):
        execute()
    assert calls == []
    assert not (project / "exports").exists()


def test_a_refused_delivery_fails_the_run_after_trying_the_others(project):
    configure(project, {"broken": "bad://x", "acme": "mem://acme"})
    good = RecordingDestination("mem")
    install(("mem", good), ("bad", RecordingDestination("bad", fail=True)))
    declare(project, [], ["broken", "acme"])
    with pytest.raises(ExportDeliveryFailed, match="broken: refused") as raised:
        execute()
    assert [row["status"] for row in raised.value.results] == ["failed", "delivered"]
    assert len(good.deliveries) == 1
    # The local set is published, so a retry or `phlo exports deliver` can send it.
    manifest, _ = resolve_current_export(project / "exports" / "survey")
    assert manifest.metadata["run_id"] == "run-1"


def test_a_crashing_destination_is_reported_without_its_message(project):
    class Crashing(RecordingDestination):
        def deliver(self, target, delivery):
            raise RuntimeError("password=hunter2")

    configure(project, {"acme": "mem://acme"})
    install(("mem", Crashing("mem")))
    declare(project, [], ["acme"])
    with pytest.raises(ExportDeliveryFailed) as raised:
        execute()
    assert "hunter2" not in str(raised.value)
    assert raised.value.results[0]["error"] == "RuntimeError"


class MemoryWriter:
    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.order: list[str] = []

    def put_file(self, path: str, source: Path) -> None:
        self.put_bytes(path, source.read_bytes())

    def put_bytes(self, path: str, data: bytes) -> None:
        self.files[path] = data
        self.order.append(path)

    def get_bytes(self, path: str) -> bytes | None:
        return self.files.get(path)


def sample_delivery(tmp_path: Path) -> ExportDelivery:
    run_dir = tmp_path / "runs" / "abc"
    run_dir.mkdir(parents=True)
    (run_dir / "a.csv").write_text("x\n1\n")
    (run_dir / "b.json").write_text("{}")
    files = (
        DeliveryFile("a", "a.csv", run_dir / "a.csv", 4, "h1"),
        DeliveryFile("b", "b.json", run_dir / "b.json", 2, "h2"),
    )
    return ExportDelivery("survey", "run-1", "abc", files, {"name": "survey", "artifacts": []})


def test_file_sets_are_written_files_first_then_manifest_then_pointer(tmp_path):
    writer = MemoryWriter()
    delivery = sample_delivery(tmp_path)
    written, already = deliver_file_set(writer, delivery, "runs")
    assert not already
    assert writer.order == [
        "survey/runs/abc/a.csv",
        "survey/runs/abc/b.json",
        "survey/runs/abc/manifest.json",
        "survey/current.json",
    ]
    assert json.loads(writer.files["survey/current.json"]) == {"manifest": "runs/abc/manifest.json"}
    assert written == tuple(writer.order)

    writer.order.clear()
    _, already = deliver_file_set(writer, delivery, "runs")
    assert already
    assert writer.order == ["survey/current.json"]


def test_latest_layout_replaces_one_folder(tmp_path):
    delivery = sample_delivery(tmp_path)
    assert delivery_paths(delivery, "latest") == {
        "file:a": "survey/a.csv",
        "file:b": "survey/b.json",
        "manifest": "survey/manifest.json",
    }
    writer = MemoryWriter()
    deliver_file_set(writer, delivery, "latest")
    deliver_file_set(writer, delivery, "latest")
    assert writer.order[-1] == "survey/manifest.json"
    assert len(writer.order) == 6


def test_table_loads_default_names_renames_and_skips(tmp_path):
    delivery = sample_delivery(tmp_path)
    target = ExportTarget("w", "pg://x")
    assert [(item.name, table) for item, table in table_loads(target, delivery)[0]] == [
        ("a", "survey_a")
    ]
    assert table_loads(target, delivery)[1] == ["b"]
    renamed = ExportTarget("w", "pg://x", options={"tables": {"survey.a": "client.stars"}})
    assert table_loads(renamed, delivery)[0][0][1] == "client.stars"
    assert split_table("client.stars", "public") == ("client", "stars")
    assert split_table("stars", "public") == ("public", "stars")
    with pytest.raises(ValueError, match="not a CSV or Parquet"):
        table_loads(ExportTarget("w", "pg://x", options={"tables": {"b": "t"}}), delivery)
    with pytest.raises(ValueError, match="has no output 'zzz'"):
        table_loads(ExportTarget("w", "pg://x", options={"tables": {"survey.zzz": "t"}}), delivery)
    with pytest.raises(ValueError, match="has no output 'catlog'"):
        table_loads(ExportTarget("w", "pg://x", options={"tables": {"catlog": "t"}}), delivery)
    # A bare key also covered by a qualified one is fine.
    both = {"survey.a": "client.stars", "a": "other_stars"}
    assert table_loads(ExportTarget("w", "pg://x", options={"tables": both}), delivery)[0][0][
        1
    ] == ("client.stars")
    # Keys for another export are left to that export.
    table_loads(ExportTarget("w", "pg://x", options={"tables": {"other.zzz": "t"}}), delivery)


def test_table_options_are_checked():
    assert check_table_options(ExportTarget("w", "pg://x"), ()) == "replace"
    assert (
        check_table_options(ExportTarget("w", "pg://x", options={"mode": "append"}), ()) == "append"
    )
    for options, message in [
        ({"mode": "merge"}, "mode must be"),
        ({"tables": ["a"]}, "tables must map"),
        ({"surprise": 1}, "unknown setting"),
    ]:
        with pytest.raises(ValueError, match=message):
            check_table_options(ExportTarget("w", "pg://x", options=options), ())
    with pytest.raises(ValueError, match="layout applies to file destinations"):
        check_table_options(ExportTarget("w", "pg://x", layout="latest"), ())


def test_read_arrow_and_nested_columns(tmp_path):
    import pyarrow as pa
    import pyarrow.parquet as pq

    (tmp_path / "a.csv").write_text("x,y\n1,a\n")
    assert read_arrow(tmp_path / "a.csv").num_rows == 1
    pq.write_table(pa.table({"tags": [["a", "b"], None]}), tmp_path / "b.parquet")
    table = json_nested_columns(read_arrow(tmp_path / "b.parquet"))
    assert table.column("tags").to_pylist() == ['["a", "b"]', None]


def test_build_delivery_uses_paths_inside_the_run(project):
    configure(project, {})
    declare(project, [], [])
    execute()
    manifest, manifest_path = resolve_current_export(project / "exports" / "survey")
    delivery = build_delivery(manifest, manifest_path)
    assert delivery.run_key == manifest_path.parent.name
    assert delivery.files[1].source == manifest_path.parent / "docs/notes.txt"
    assert json.loads(delivery.manifest_bytes())["artifacts"][1]["uri"] == "docs/notes.txt"


def test_deliver_returns_results_in_order(tmp_path):
    first, second = RecordingDestination("a"), RecordingDestination("b")
    from phlo.export_delivery import ResolvedTarget

    targets = [
        ResolvedTarget(ExportTarget("one", "a://x"), "a", first),
        ResolvedTarget(ExportTarget("two", "b://y"), "b", second),
    ]
    results = deliver(sample_delivery(tmp_path), targets)
    assert [row["destination"] for row in results] == ["one", "two"]
    assert results[0]["location"] == "a://somewhere"


def test_references_resolve_from_the_projects_settings_and_secrets(project, monkeypatch):
    monkeypatch.delenv("BUCKET_USER", raising=False)
    monkeypatch.delenv("BUCKET_KEY", raising=False)
    (project / ".phlo" / "overrides").mkdir(parents=True)
    (project / ".phlo" / "secrets").mkdir()
    (project / ".phlo" / "overrides" / ".env").write_text("BUCKET_USER=lake\n")
    (project / ".phlo" / "secrets" / ".env").write_text("BUCKET_KEY=s3cr3t\n")
    configure(
        project, {"acme": {"to": "mem://x", "user": "${BUCKET_USER}", "key": "${BUCKET_KEY}"}}
    )
    install(("mem", RecordingDestination("mem")))
    (resolved,) = resolve_targets(["acme"])
    assert resolved.target.options == {"user": "lake", "key": "s3cr3t"}


def test_a_relative_destination_is_relative_to_the_project(tmp_path, monkeypatch):
    project_root, elsewhere = tmp_path / "project", tmp_path / "elsewhere"
    project_root.mkdir()
    elsewhere.mkdir()
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(project_root))
    monkeypatch.chdir(elsewhere)

    @phlo.export(name="survey", destination=".phlo/exports", outputs={"a": "a.csv"})
    def write(context: ExportContext) -> None:
        (context.staging_dir / "a.csv").write_text("x\n")

    spec = get_capability_registry().list("asset")[0]
    assert spec.metadata["phlo/export_destination"] == str(
        (project_root / ".phlo/exports/survey").resolve()
    )


def execute_in_wap_run(logical_run_id: str = "cron-abc"):
    spec = get_capability_registry().list("asset")[0]
    runtime = SimpleNamespace(
        routing=RuntimeRouting(run_id=logical_run_id, ref=f"pipeline-run-{logical_run_id}"),
        run_id="dagster-run",
        resources={},
        tags={"phlo/wap_binding": "binding"},
        partition_key=None,
    )
    return next(iter(spec.run.fn(runtime)))


def test_an_export_in_a_wap_run_is_held_until_the_run_is_published(project):
    from phlo.exports import release_wap_exports

    configure(project, {"acme": "mem://acme"})
    destination = RecordingDestination("mem")
    install(("mem", destination))
    declare(project, [], ["acme"])

    result = execute_in_wap_run()

    # Unaudited data neither becomes current nor leaves the stack.
    assert not (project / "exports" / "survey" / "current.json").exists()
    assert destination.deliveries == []
    assert "phlo/export_deliveries" not in result.metadata
    assert Path(result.metadata["phlo/export_held_until_published"]).is_file()
    assert release_wap_exports("another-run", project) == {}

    assert release_wap_exports("cron-abc", project) == {"survey": "released"}
    _, manifest_path = resolve_current_export(project / "exports" / "survey")
    assert manifest_path.is_file()
    assert len(destination.deliveries) == 1

    # Promotion may run more than once: a released set is never delivered twice.
    assert release_wap_exports("cron-abc", project) == {"survey": "released"}
    assert len(destination.deliveries) == 1


def test_a_held_export_counts_as_a_copy_once_it_is_published(project):
    from phlo.exports import release_wap_exports
    from phlo.security.copies import Copied, copies

    @phlo.export(name="survey", destination=project / "exports", outputs={"a": "a.csv"})
    def write(context: ExportContext) -> None:
        (context.staging_dir / "a.csv").write_text(context.select("gold.orders", ["id"]))

    execute_in_wap_run()
    assert copies(project) == []

    release_wap_exports("cron-abc", project)
    (copy,) = copies(project)
    assert (copy.name, copy.asset) == ("The export survey", "survey")
    assert list(copy.holds) == [Copied("gold.orders", {"id": None})]


def test_a_held_export_whose_destination_is_gone_says_so(project):
    from phlo.config.project import clear_config_cache
    from phlo.exports import held_export, release_wap_exports

    configure(project, {"acme": "mem://acme"})
    install(("mem", RecordingDestination("mem")))
    declare(project, [], ["acme"])
    record = execute_in_wap_run().metadata["phlo/export_held_until_published"]
    configure(project, {"other": "mem://other"})
    clear_config_cache()

    outcome = release_wap_exports("cron-abc", project)

    assert outcome["survey"].startswith("delivery failed")
    [result] = held_export(record, project)["deliveries"]
    assert (result["destination"], result["status"]) == ("acme", "failed")
    assert "acme" in result["error"]


def test_a_held_export_whose_delivery_fails_is_retried_on_the_next_release(project):
    from phlo.exports import release_wap_exports

    configure(project, {"acme": "mem://acme"})
    destination = RecordingDestination("mem", fail=True)
    install(("mem", destination))
    declare(project, [], ["acme"])
    execute_in_wap_run()

    outcome = release_wap_exports("cron-abc", project)

    assert outcome["survey"].startswith("delivery failed")
    # The data was published, so the set is current even though delivery failed.
    assert (project / "exports" / "survey" / "current.json").is_file()
    destination.fail = False
    assert release_wap_exports("cron-abc", project) == {"survey": "released"}
    assert len(destination.deliveries) == 1


def test_a_csv_keeps_digits_that_are_no_number(tmp_path):
    """A postcode or a long account number read as a number would lose digits."""
    path = tmp_path / "a.csv"
    path.write_text(
        "id,zip,account,price,ratio,note\n"
        '1,01069,12345678901234567890,0.50,-0.5,"two\nlines"\n'
        "2,,,,,\n"
        "0,99999,5,12,3,NA\n"
    )
    table = read_arrow(path)
    assert {field.name: str(field.type) for field in table.schema} == {
        "id": "int64",
        "zip": "string",
        "account": "string",
        "price": "double",
        "ratio": "double",
        "note": "string",
    }
    assert table.to_pylist()[0] == {
        "id": 1,
        "zip": "01069",
        "account": "12345678901234567890",
        "price": 0.5,
        "ratio": -0.5,
        "note": "two\nlines",
    }
    assert table.column("zip").to_pylist() == ["01069", None, "99999"]
    assert table.column("note").to_pylist()[2] == "NA"


@pytest.mark.parametrize(
    ("values", "kept"),
    [
        (["0.30000000000000004", "1.5"], "double"),
        (["12345678901234567.89", "1.5"], "string"),
        (["0.12345678901234567891", ""], "string"),
    ],
)
def test_a_csv_keeps_fractions_that_a_float_would_round(tmp_path, values, kept):
    path = tmp_path / "a.csv"
    path.write_text("\n".join(["n,x", *(f"{value},1" for value in values)]) + "\n")
    assert str(read_arrow(path).schema.field("n").type) == kept


def test_read_arrow_gives_uuids_as_text(tmp_path):
    import uuid

    import pyarrow as pa
    import pyarrow.parquet as pq

    value = uuid.UUID(int=7)
    column = pa.array([value.bytes, None], pa.uuid())
    pq.write_table(pa.table({"id": column}), tmp_path / "a.parquet")
    assert read_arrow(tmp_path / "a.parquet").to_pydict() == {"id": [str(value), None]}


def test_read_arrow_gives_intervals_as_text(tmp_path):
    duckdb = pytest.importorskip("duckdb")
    path = tmp_path / "a.parquet"
    duckdb.sql(
        "COPY (SELECT * FROM (VALUES (INTERVAL '1 month 2 days 3500 milliseconds'), (NULL), "
        f"(INTERVAL '26 hours')) t(took)) TO '{path}'"
    )
    assert read_arrow(path).to_pydict() == {"took": ["P1M2DT3.5S", None, "P0M0DT93600S"]}
