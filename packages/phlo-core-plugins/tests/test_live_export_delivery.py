"""Live test: an export delivers to a client's bucket, SFTP server and warehouses.

Creates a project with ``phlo init``, declares one ``@phlo.export`` with
``deliver_to`` and names four destinations in ``phlo.yaml`` with credentials
from project secrets: the stack's own object store as the client's bucket, an
SFTP server, the stack's Postgres as a client warehouse, and a ClickHouse
server. It then proves, by reading each destination, that:

- a materialisation delivers the complete set everywhere;
- ``phlo exports destinations`` and ``phlo exports test`` see every destination;
- ``phlo exports deliver`` sends the same run again without changing anything;
- a destination that refuses the delivery fails the run, while the others
  still get the set.
"""

from __future__ import annotations

import json
import subprocess
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
import yaml
from minio import Minio
from phlo_testing.live import LiveProject, live_project, wait_until

pytestmark = [pytest.mark.integration, pytest.mark.live]

# Container names of the destination servers this module starts.
SERVERS: dict[str, str] = {}

WORKFLOW = '''"""Monthly survey export delivered to the client."""

import csv
import json

import phlo
from phlo.exports import ExportContext


@phlo.export(
    name="monthly_sky_survey",
    destination=".phlo/exports",
    outputs={"catalog": "catalog.csv", "detail": "detail.parquet", "summary": "summary.json"},
    deliver_to=["acme_bucket", "acme_sftp", "acme_warehouse", "acme_clickhouse"],
)
def monthly_sky_survey(context: ExportContext) -> None:
    """The month's catalogue, its detail and a summary."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    stars = [("Sirius", 101.287, "bright"), ("Vega", 279.235, "")]
    with (context.staging_dir / "catalog.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["name", "ra", "note"])
        writer.writerows(stars)
    pq.write_table(
        pa.table({"id": [1, 2, None], "tags": [["a"], ["b", "c"], None]}),
        context.staging_dir / "detail.parquet",
    )
    (context.staging_dir / "summary.json").write_text(
        json.dumps({"count": len(stars)}), encoding="utf-8"
    )
'''


def _docker(*args: str) -> str:
    return subprocess.run(
        ["docker", *args], check=True, capture_output=True, text=True, timeout=300
    ).stdout.strip()


def _network(project: LiveProject) -> str:
    return _docker(
        "inspect",
        "-f",
        "{{range $name, $_ := .NetworkSettings.Networks}}{{$name}} {{end}}",
        f"{project.name}-postgres-1",
    ).split()[0]


def _destinations(
    project: LiveProject, sftp: str, host_key: str, clickhouse: str
) -> dict[str, Any]:
    user, database = project.setting("POSTGRES_USER"), project.setting("POSTGRES_DB")
    return {
        "acme_bucket": {
            "to": "s3://acme-drop/phlo",
            "endpoint": "http://minio:9000",
            "access_key": "${MINIO_ROOT_USER}",
            "secret_key": "${MINIO_ROOT_PASSWORD}",
        },
        "acme_sftp": {
            "to": f"sftp://acme@{sftp}/upload",
            "password": "${ACME_SFTP_PASSWORD}",
            "host_key": host_key,
            "layout": "latest",
        },
        "acme_warehouse": {
            "to": f"postgresql://{user}@postgres:5432/{database}",
            "password": "${POSTGRES_PASSWORD}",
            "schema": "acme",
            "tables": {"catalog": "sky_catalog"},
        },
        "acme_clickhouse": {
            "to": f"clickhouse://loader@{clickhouse}:8123/acme",
            "password": "${ACME_CLICKHOUSE_PASSWORD}",
        },
    }


@pytest.fixture(scope="module")
def project() -> Iterator[LiveProject]:
    suffix = uuid.uuid4().hex[:6]
    sftp, clickhouse = f"exports-sftp-{suffix}", f"exports-ch-{suffix}"
    with live_project("exports", dev=True, packages=["phlo-clickhouse"]) as project:
        project.write("workflows/exports/sky_survey.py", WORKFLOW)
        project.phlo("secrets", "set", "ACME_SFTP_PASSWORD", "--stdin", stdin="acme-pass\n")
        project.phlo("secrets", "set", "ACME_CLICKHOUSE_PASSWORD", "--stdin", stdin="ch-pass\n")
        project.start(ready_timeout=900)
        network = _network(project)
        try:
            _docker(
                "run",
                "-d",
                "--name",
                sftp,
                "--network",
                network,
                "atmoz/sftp:alpine",
                "acme:acme-pass:::upload",
            )
            _docker(
                "run",
                "-d",
                "--name",
                clickhouse,
                "--network",
                network,
                "-e",
                "CLICKHOUSE_USER=loader",
                "-e",
                "CLICKHOUSE_PASSWORD=ch-pass",
                "-e",
                "CLICKHOUSE_DB=acme",
                "clickhouse/clickhouse-server:26.5.6.64-alpine",
            )
            host_key = _wait_for_host_key(sftp)
            _wait_for_clickhouse(clickhouse)
            _bucket(project).make_bucket("acme-drop")
            config_path = project.directory / "phlo.yaml"
            config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
            config["exports"] = {"destinations": _destinations(project, sftp, host_key, clickhouse)}
            config_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
            SERVERS.update(sftp=sftp, clickhouse=clickhouse)
            yield project
        finally:
            subprocess.run(
                ["docker", "rm", "-f", sftp, clickhouse], check=False, capture_output=True
            )


def _wait_for_host_key(sftp: str) -> str:
    key: list[str] = []

    def ready() -> bool:
        result = subprocess.run(
            ["docker", "exec", sftp, "cat", "/etc/ssh/ssh_host_ed25519_key.pub"],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode == 0 and result.stdout.startswith("ssh-ed25519"):
            key[:] = [" ".join(result.stdout.split()[:2])]
            return True
        return False

    wait_until(ready, timeout=120, interval=2, describe="the SFTP server's host key")
    return key[0]


def _wait_for_clickhouse(clickhouse: str) -> None:
    def ready() -> bool:
        return (
            subprocess.run(
                [
                    "docker",
                    "exec",
                    clickhouse,
                    "clickhouse-client",
                    "--user",
                    "loader",
                    "--password",
                    "ch-pass",
                    "-q",
                    "SELECT 1",
                ],
                capture_output=True,
                check=False,
            ).returncode
            == 0
        )

    wait_until(ready, timeout=180, interval=3, describe="ClickHouse")


def _bucket(project: LiveProject) -> Minio:
    endpoint = project.url("minio", container_port=9000).split("://", 1)[1].rstrip("/")
    return Minio(
        endpoint,
        access_key=project.exec("minio", "printenv", "MINIO_ROOT_USER").stdout.strip(),
        secret_key=project.secret("MINIO_ROOT_PASSWORD"),
        secure=False,
    )


def _object(project: LiveProject, key: str) -> bytes:
    response = _bucket(project).get_object("acme-drop", key)
    try:
        return response.read()
    finally:
        response.close()
        response.release_conn()


def _clickhouse(project: LiveProject, sql: str) -> str:
    return _docker(
        "exec",
        SERVERS["clickhouse"],
        "clickhouse-client",
        "--user",
        "loader",
        "--password",
        "ch-pass",
        "-q",
        sql,
    )


@pytest.fixture(scope="module")
def delivered(project: LiveProject) -> LiveProject:
    project.phlo("materialize", "--select", "monthly_sky_survey", timeout=900)
    return project


def test_destinations_and_test_see_every_destination(project: LiveProject) -> None:
    listing = project.phlo_json("exports", "destinations", "--json")
    kinds = {row["name"]: row["kind"] for row in listing["data"]["destinations"]}
    assert kinds == {
        "acme_bucket": "bucket",
        "acme_sftp": "sftp",
        "acme_warehouse": "postgres_table",
        "acme_clickhouse": "clickhouse_table",
    }
    for name in kinds:
        assert "reachable" in project.phlo("exports", "test", name).stdout


def test_bucket_has_the_complete_run(delivered: LiveProject) -> None:
    pointer = json.loads(_object(delivered, "phlo/monthly_sky_survey/current.json"))
    manifest = json.loads(_object(delivered, f"phlo/monthly_sky_survey/{pointer['manifest']}"))
    run = pointer["manifest"].rsplit("/", 1)[0]
    names = {artifact["metadata"]["name"]: artifact["uri"] for artifact in manifest["artifacts"]}
    assert names == {
        "catalog": "catalog.csv",
        "detail": "detail.parquet",
        "summary": "summary.json",
    }
    catalog = _object(delivered, f"phlo/monthly_sky_survey/{run}/catalog.csv")
    assert catalog.decode().splitlines()[1] == "Sirius,101.287,bright"


def test_sftp_has_the_latest_files(delivered: LiveProject) -> None:
    listing = _docker(
        "exec", SERVERS["sftp"], "ls", "-a", "/home/acme/upload/monthly_sky_survey"
    ).split()
    assert {"catalog.csv", "detail.parquet", "summary.json", "manifest.json"} <= set(listing)
    assert not [name for name in listing if name.endswith(".part")]


def test_postgres_tables_hold_the_rows(delivered: LiveProject) -> None:
    assert delivered.psql("select name, note from acme.sky_catalog order by name").split() == [
        "Sirius|bright",
        "Vega|",
    ]
    assert delivered.psql("select count(*) from acme.monthly_sky_survey_detail").strip() == "3"
    assert delivered.psql("select count(*) from acme.phlo_export_deliveries").strip() == "1"


def test_clickhouse_tables_hold_the_rows(delivered: LiveProject) -> None:
    assert _clickhouse(delivered, "select count() from acme.monthly_sky_survey_catalog") == "2"
    assert _clickhouse(
        delivered, "select tags from acme.monthly_sky_survey_detail where id = 2"
    ) == ('["b", "c"]')


def test_deliver_again_sends_the_same_run(delivered: LiveProject) -> None:
    result = delivered.phlo_json("exports", "deliver", "monthly_sky_survey", "--json")
    by_name = {row["destination"]: row for row in result["data"]["deliveries"]}
    assert by_name["acme_bucket"]["already_delivered"] is True
    assert by_name["acme_warehouse"]["already_delivered"] is True
    assert by_name["acme_clickhouse"]["already_delivered"] is True
    assert delivered.psql("select count(*) from acme.sky_catalog").strip() == "2"


def test_a_refusing_destination_fails_the_run_but_not_the_others(delivered: LiveProject) -> None:
    before = delivered.psql("select count(*) from acme.phlo_export_deliveries").strip()
    _docker("stop", SERVERS["sftp"])
    try:
        result = delivered.phlo(
            "materialize", "--select", "monthly_sky_survey", timeout=900, check=False
        )
    finally:
        _docker("start", SERVERS["sftp"])
    assert result.returncode != 0
    after = delivered.psql("select count(*) from acme.phlo_export_deliveries").strip()
    assert int(after) == int(before) + 1
