"""HTTP contracts for Observatory notebooks: files, kernels, runs, schedules and publishing."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import zipfile
from datetime import UTC, datetime, timedelta
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from phlo.capabilities import AuthPrincipal
from phlo.capabilities.sql_write import GivenRows

from phlo_api import (
    notebook_files,
    notebook_gateway,
    notebook_git,
    notebook_kernels,
    notebook_state,
)
from phlo_api.api import v1_notebooks
from phlo_api.errors import PhloApiError, UnprocessableInputError, error_envelope
from phlo_api.notebook_kernels import (
    _PREAMBLE,
    KernelRegistry,
    PackagesInvalid,
    normalize_packages,
)
from phlo_api.notebook_runner import NotebookScheduler
from phlo_api.trino_read_only import TrinoReadOnlyQuery

SCHEDULE_KEY = "schedule-key-" + "k" * 40

SAMPLE = {
    "cells": [
        {"cell_type": "markdown", "id": "intro", "metadata": {}, "source": ["# Trials\n"]},
        {
            "cell_type": "code",
            "id": "q1",
            "execution_count": 3,
            "metadata": {"phlo": {"kind": "sql", "engine": "trino", "name": "trials"}},
            "outputs": [{"output_type": "stream", "name": "stdout", "text": "old"}],
            "source": ["SELECT 1"],
        },
        {
            "cell_type": "code",
            "id": "py1",
            "execution_count": None,
            "metadata": {},
            "outputs": [],
            "source": "x = 1",
        },
    ],
    "metadata": {},
    "nbformat": 4,
    "nbformat_minor": 5,
}


@pytest.fixture
def actor() -> dict[str, str]:
    return {"subject": "analyst"}


@pytest.fixture
def denied() -> set[str]:
    return set()


@pytest.fixture
def notebook_api(monkeypatch: pytest.MonkeyPatch, tmp_path, actor, denied, data_access):
    monkeypatch.setenv(
        "PHLO_V1_ENVIRONMENTS",
        json.dumps({"prod": {"dagster_location": "prod", "nessie_ref": "main"}}),
    )
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.delenv("PHLO_NOTEBOOK_KERNELS", raising=False)
    monkeypatch.setenv("PHLO_NOTEBOOK_SCHEDULE_KEY", SCHEDULE_KEY)
    monkeypatch.setattr(
        v1_notebooks,
        "get_request_principal",
        lambda _request: AuthPrincipal(subject=actor["subject"], principal_type="user", groups=()),
    )
    monkeypatch.setattr(
        v1_notebooks, "is_allowed", lambda _request, _env, action, _type: action not in denied
    )
    monkeypatch.setattr(
        v1_notebooks,
        "access_of",
        lambda _request, env: data_access(
            ("nobody" if "dataset.query" in denied else "*", "*", "*"), env=env
        ),
    )
    (tmp_path / "notebooks" / "market").mkdir(parents=True)
    (tmp_path / "notebooks" / "market" / "trials.ipynb").write_text(json.dumps(SAMPLE))
    app = FastAPI()
    app.include_router(v1_notebooks.router, prefix="/api/v1")

    @app.exception_handler(PhloApiError)
    async def api_error(_request: Request, exc: PhloApiError):
        return JSONResponse(error_envelope(exc), status_code=exc.status_code)

    with TestClient(app) as client:
        yield client, tmp_path


def test_lists_and_reads_notebooks_as_phlo_cells(notebook_api):
    client, _ = notebook_api
    listing = client.get("/api/v1/notebooks?env=prod").json()
    assert [item["path"] for item in listing["items"]] == ["market/trials.ipynb"]
    document = client.get("/api/v1/notebooks/content?env=prod&path=market/trials.ipynb").json()
    assert document["nessie_ref"] == "main"
    assert [(c["kind"], c["engine"], c["name"]) for c in document["cells"]] == [
        ("markdown", None, None),
        ("sql", "trino", "trials"),
        ("python", None, None),
    ]


@pytest.mark.parametrize(
    "path",
    ["../secrets.ipynb", "/etc/passwd.ipynb", "market/trials.py", "a\\b.ipynb", ".x/a.ipynb"],
)
def test_rejects_paths_outside_the_notebooks_folder(notebook_api, path):
    client, _ = notebook_api
    response = client.get("/api/v1/notebooks/content", params={"env": "prod", "path": path})
    assert response.status_code == 400


def test_save_strips_outputs_and_refuses_stale_writes(notebook_api):
    client, root = notebook_api
    url = "/api/v1/notebooks/content?env=prod&path=market/trials.ipynb"
    document = client.get(url).json()
    cells = document["cells"]
    cells[2]["source"] = "x = 2"
    saved = client.put(url, json={"cells": cells, "expected_digest": document["digest"]})
    assert saved.status_code == 200
    on_disk = json.loads((root / "notebooks/market/trials.ipynb").read_text())
    assert all(cell.get("outputs", []) == [] for cell in on_disk["cells"])
    assert on_disk["cells"][1]["metadata"] == {
        "phlo": {"kind": "sql", "engine": "trino", "name": "trials"}
    }
    assert on_disk["cells"][2]["source"] == ["x = 2"]
    stale = client.put(url, json={"cells": cells, "expected_digest": document["digest"]})
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "notebook_changed"


def test_creating_a_notebook_requires_that_it_does_not_exist(notebook_api):
    client, root = notebook_api
    url = "/api/v1/notebooks/content?env=prod&path=new/scratch.ipynb"
    created = client.put(url, json={"cells": [{"id": "a", "kind": "python", "source": "1"}]})
    assert created.status_code == 200
    assert (root / "notebooks/new/scratch.ipynb").is_file()
    assert client.put(url, json={"cells": []}).status_code == 409


def test_kernels_are_off_unless_the_operator_turns_them_on(notebook_api):
    client, _ = notebook_api
    response = client.post(
        "/api/v1/notebooks/kernels?env=prod", json={"path": "market/trials.ipynb"}
    )
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "notebook_kernels_disabled"
    # The list says so too, for someone who may not ask about kernels at all.
    assert "phlo services add notebooks" in response.json()["error"]["message"]
    listed = client.get("/api/v1/notebooks?env=prod").json()
    assert listed["kernels_off"] == response.json()["error"]["message"]


def test_notebook_file_round_trip_keeps_jupyter_compatible_shape():
    cells = [
        notebook_files.NotebookCell(id="a", kind="markdown", source="# Hi\nthere"),
        notebook_files.NotebookCell(
            id="b", kind="sql", source="SELECT 1", engine="duckdb", name="t"
        ),
    ]
    rendered = json.loads(notebook_files.render_notebook(cells))
    assert rendered["nbformat"] == 4
    assert rendered["metadata"]["kernelspec"]["name"] == "python3"
    assert rendered["cells"][1]["metadata"]["phlo"] == {
        "kind": "sql",
        "engine": "duckdb",
        "name": "t",
    }
    with pytest.raises(notebook_files.NotebookInvalid):
        notebook_files.render_notebook(
            [notebook_files.NotebookCell(id="c", kind="python", source="", name="not valid")]
        )


# -- file management, settings and access ---------------------------------------


def _open(client, path="market/trials.ipynb") -> dict:
    return client.get("/api/v1/notebooks/content", params={"env": "prod", "path": path}).json()


def test_access_reports_what_the_caller_may_do(notebook_api, denied):
    client, _ = notebook_api
    assert _open(client)["access"] == {"edit": True, "run": True, "schedule": True, "publish": True}
    denied.update({"object.write", "run.manage"})
    assert _open(client)["access"] == {
        "edit": False,
        "run": True,
        "schedule": False,
        "publish": True,
    }


def test_packages_are_saved_normalised_and_bad_requirements_refused(notebook_api):
    client, root = notebook_api
    document = _open(client)
    url = "/api/v1/notebooks/content?env=prod&path=market/trials.ipynb"
    saved = client.put(
        url,
        json={
            "cells": document["cells"],
            "expected_digest": document["digest"],
            "packages": ["scikit-learn>=1.4", "Polars", "polars==1.0"],
        },
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["packages"] == ["polars==1.0", "scikit-learn>=1.4"]
    on_disk = json.loads((root / "notebooks/market/trials.ipynb").read_text())
    assert on_disk["metadata"]["phlo"]["packages"] == ["polars==1.0", "scikit-learn>=1.4"]
    for bad in ["git+https://x/y.git", "-e .", "pkg @ https://x/p.whl", "not a req!"]:
        refused = client.put(
            url,
            json={
                "cells": document["cells"],
                "expected_digest": saved.json()["digest"],
                "packages": [bad],
            },
        )
        assert refused.status_code == 422, bad


@pytest.mark.parametrize(
    "packages",
    [["pkg @ file:///etc"], ["--index-url=http://x"], ["x"] * 51],
)
def test_normalize_packages_refuses_anything_but_names_and_versions(packages):
    with pytest.raises(PackagesInvalid):
        normalize_packages(packages)


def test_schedule_has_its_own_permission_and_survives_saves(notebook_api, actor, denied):
    client, root = notebook_api
    document = _open(client)
    url = "/api/v1/notebooks/schedule?env=prod&path=market/trials.ipynb"
    bad = client.put(url, json={"cron": "every day", "expected_digest": document["digest"]})
    assert bad.status_code == 422
    scheduled = client.put(
        url, json={"cron": "30 6 * * 1-5", "expected_digest": document["digest"]}
    ).json()
    assert scheduled["schedule"] == {
        "cron": "30 6 * * 1-5",
        "env": "prod",
        "owner": "analyst",
        "role": None,
        "enabled": True,
        "approved": True,
    }
    actor["subject"] = "editor"
    resaved = client.put(
        "/api/v1/notebooks/content?env=prod&path=market/trials.ipynb",
        json={"cells": scheduled["cells"], "expected_digest": scheduled["digest"]},
    ).json()
    assert resaved["schedule"]["owner"] == "analyst"
    cleared = client.put(url, json={"cron": None, "expected_digest": resaved["digest"]}).json()
    assert cleared["schedule"] is None
    assert (
        "phlo" not in json.loads((root / "notebooks/market/trials.ipynb").read_text())["metadata"]
    )


def test_move_and_delete_need_the_current_version_and_carry_outputs(notebook_api):
    client, root = notebook_api
    document = _open(client)
    notebook_state.record_output(
        root,
        "market/trials.ipynb",
        "py1",
        source_sha256="abc",
        actor="analyst",
        run={
            "status": "ok",
            "execution_count": 1,
            "duration_ms": 3,
            "outputs": [],
            "truncated": False,
            "table": None,
        },
        retention_days=14,
    )
    move = "/api/v1/notebooks/move?env=prod&path=market/trials.ipynb"
    stale = client.post(move, json={"to": "x/y.ipynb", "expected_digest": "0" * 64})
    assert stale.status_code == 409
    outside = client.post(move, json={"to": "../y.ipynb", "expected_digest": document["digest"]})
    assert outside.status_code == 400
    moved = client.post(
        move, json={"to": "research/trials-2026.ipynb", "expected_digest": document["digest"]}
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["path"] == "research/trials-2026.ipynb"
    assert not (root / "notebooks/market").exists()  # empty folders are tidied away
    outputs = client.get(
        "/api/v1/notebooks/outputs?env=prod&path=research/trials-2026.ipynb"
    ).json()
    assert [item["cell_id"] for item in outputs["items"]] == ["py1"]

    client.put(
        "/api/v1/notebooks/content?env=prod&path=research/other.ipynb",
        json={"cells": []},
    )
    taken = client.post(
        "/api/v1/notebooks/move?env=prod&path=research/trials-2026.ipynb",
        json={"to": "research/other.ipynb", "expected_digest": moved.json()["digest"]},
    )
    assert taken.status_code == 409
    assert (root / "notebooks/research/other.ipynb").read_text().count('"cells": []') == 1

    delete = "/api/v1/notebooks/content"
    params = {"env": "prod", "path": "research/trials-2026.ipynb"}
    assert client.delete(delete, params={**params, "digest": "0" * 64}).status_code == 409
    gone = client.delete(delete, params={**params, "digest": moved.json()["digest"]})
    assert gone.status_code == 204
    assert not (root / "notebooks/research/trials-2026.ipynb").exists()
    assert client.get("/api/v1/notebooks/outputs", params=params).json()["items"] == []


def test_outputs_expire_and_stay_within_their_size_budget(tmp_path, monkeypatch):
    run = {"status": "ok", "outputs": [], "duration_ms": 1, "truncated": False}
    notebook_state.record_output(
        tmp_path, "a.ipynb", "old", source_sha256="s", actor="a", run=run, retention_days=1
    )
    later = time.time() + 2 * 86400
    monkeypatch.setattr(notebook_state, "_now", lambda: later)
    notebook_state.record_output(
        tmp_path, "a.ipynb", "new", source_sha256="s", actor="a", run=run, retention_days=1
    )
    assert list(notebook_state.read_outputs(tmp_path, "a.ipynb", 1)) == ["new"]
    monkeypatch.setattr(notebook_state, "MAX_OUTPUT_BYTES", 600)
    big = {**run, "outputs": [{"type": "stream", "text": "x" * 400}]}
    for cell in ("c1", "c2", "c3"):
        notebook_state.record_output(
            tmp_path, "a.ipynb", cell, source_sha256="s", actor="a", run=big, retention_days=1
        )
    assert list(notebook_state.read_outputs(tmp_path, "a.ipynb", 1)) == ["c3"]


# -- kernels and runs -----------------------------------------------------------

ROWS = {
    "columns": [{"name": "modality", "type": "varchar"}, {"name": "starts", "type": "bigint"}],
    "rows": [{"modality": "CAR-T", "starts": 96}, {"modality": "TIL", "starts": 27}],
    "has_more": False,
}


def test_bound_rows_get_real_dates_timestamps_and_numbers():
    pandas = pytest.importorskip("pandas")
    scope: dict = {}
    # The preamble only defines helpers, so it can run here as in a kernel.
    exec(_PREAMBLE, scope)
    payload = {
        "columns": [
            {"name": "day", "type": "date"},
            {"name": "seen", "type": "timestamp(3)"},
            {"name": "share", "type": "decimal(5,2)"},
            {"name": "site", "type": "varchar"},
        ],
        "rows": [
            {"day": "2025-01-02", "seen": "2025-01-02 03:04:05.000", "share": "0.25", "site": "a"}
        ],
    }
    frame = scope["__phlo_frame"](json.dumps(payload))
    if isinstance(frame, pandas.DataFrame):
        assert str(frame["day"].dtype).startswith("datetime64")
        assert str(frame["seen"].dtype).startswith("datetime64")
        assert frame["share"].iloc[0] == 0.25
        assert frame["site"].iloc[0] == "a"
        scope["day_only"] = frame
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            scope["__phlo_preview"]("day_only", 5)
        row = json.loads(printed.getvalue().split("__phlo_json__:", 1)[1])["table"]["rows"][0]
        assert row["day"] == "2025-01-02"
        assert row["seen"].startswith("2025-01-02 03:04:05")
    else:
        assert str(frame.schema["day"]) == "Date"
        assert str(frame.schema["share"]) == "Float64"


def test_preview_serializes_polars_duckdb_sum_decimals_as_numbers(capsys):
    from decimal import Decimal

    class _PolarsLikeFrame:
        def __init__(self, rows: list[dict[str, object]], dtypes: list[str]) -> None:
            self._rows = rows
            self.columns = list(rows[0].keys())
            self.dtypes = dtypes
            self.shape = (len(rows), len(self.columns))

        def head(self, limit: int) -> _PolarsLikeFrame:
            return _PolarsLikeFrame(self._rows[:limit], self.dtypes)

        def to_dicts(self) -> list[dict[str, object]]:
            return list(self._rows)

    scope: dict = {}
    exec(_PREAMBLE, scope)
    scope["totals"] = _PolarsLikeFrame(
        [
            {
                "total": Decimal("123"),
                "neg": Decimal("-42"),
                "amount": Decimal("12.50"),
                "tiny": Decimal("1e-400"),
                "missing": None,
                "not_a_number": Decimal("NaN"),
                "over_38": Decimal("1e40"),
            }
        ],
        [
            "Decimal(38, 0)",
            "Decimal(38, 0)",
            "Decimal(10, 2)",
            "Object",
            "Int64",
            "Decimal(10, 2)",
            "Object",
        ],
    )
    scope["__phlo_preview"]("totals", 10)
    said = json.loads(capsys.readouterr().out.removeprefix("__phlo_json__:"))
    row = said["table"]["rows"][0]
    assert row["total"] == 123 and type(row["total"]) is int
    assert row["neg"] == -42 and type(row["neg"]) is int
    assert row["amount"] == "12.50"
    assert row["tiny"] == "1E-400"
    assert row["missing"] is None
    assert row["not_a_number"] == "NaN"
    assert row["over_38"] == "1E+40"


def test_preview_decimal_property_roundtrip():
    from decimal import Decimal

    from hypothesis import given
    from hypothesis import strategies as st

    class _SingleCellPolarsFrame:
        def __init__(self, value: Decimal) -> None:
            self._value = value
            self.columns = ["v"]
            self.dtypes = ["Decimal(38, 0)"]
            self.shape = (1, 1)

        def head(self, _limit: int) -> _SingleCellPolarsFrame:
            return self

        def to_dicts(self) -> list[dict[str, object]]:
            return [{"v": self._value}]

    scope: dict = {}
    exec(_PREAMBLE, scope)

    @given(
        value=st.one_of(
            st.integers(min_value=-(10**37), max_value=10**37).map(Decimal),
            st.decimals(allow_nan=True, allow_infinity=True),
        )
    )
    def check(value: Decimal) -> None:
        scope["cell"] = _SingleCellPolarsFrame(value)
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            scope["__phlo_preview"]("cell", 5)
        parsed = json.loads(printed.getvalue().split("__phlo_json__:", 1)[1])
        got = parsed["table"]["rows"][0]["v"]
        if value.is_finite() and value.adjusted() < 38 and value == value.to_integral_value():
            assert type(got) is int and got == int(value)
        else:
            assert got == str(value)

    check()


@pytest.mark.parametrize("library", ["pandas", "polars"])
def test_a_data_frame_is_shared_as_text_with_a_type_for_each_column(library, capsys):
    import datetime as dt
    from decimal import Decimal

    frames = pytest.importorskip(library)
    scope: dict = {}
    exec(_PREAMBLE, scope)
    noon = dt.datetime(2026, 1, 2, 12, 0, 0, 500000)  # noqa: DTZ001 # reason: a column without a zone
    scope["tidy"] = frames.DataFrame(
        {
            "n": [1, None],
            "share": [0.5, float("inf")],
            "note": ["it's \\ \n é", None],
            "ok": [True, False],
            "day": [dt.date(2026, 1, 2), None],
            "at": [noon, noon],
            "zoned": [noon.replace(tzinfo=dt.UTC)] * 2,
            "cost": [Decimal("1.50"), -20],
            "tags": [["a"], ["b"]],
            "none": [None, None],
        }
    )
    scope["__phlo_share"]("tidy", 10_000)
    said = json.loads(capsys.readouterr().out.removeprefix("__phlo_json__:"))
    at = "2026-01-02 12:00:00.500000"
    assert said["columns"] == [
        ["n", "bigint"],
        ["share", "double"],
        ["note", "varchar"],
        ["ok", "boolean"],
        ["day", "date"],
        ["at", "timestamp"],
        ["zoned", "timestamp with time zone"],
        ["cost", "decimal(38,2)"],
        ["tags", "varchar"],
        ["none", "varchar"],
    ]
    first, second = said["rows"]
    assert first[:9] == [
        *("1", "0.5", "it's \\ \n é", "true", "2026-01-02", at, f"{at}+00:00", "1.50", '["a"]')
    ]
    assert second[:5] == [None, "Infinity", None, "false", None]
    assert second[7] == "-20"


def test_what_cannot_be_shared_says_why(capsys):
    import pandas

    scope: dict = {}
    exec(_PREAMBLE, scope)
    scope.update(
        number=5,
        twice=pandas.DataFrame([[1, 2]], columns=["a", "A"]),
        raw=pandas.DataFrame({"a": [b"x"]}),
        large=pandas.DataFrame({"a": ["x" * 90] * 200}),
        totals=pandas.DataFrame({"city": ["b", "a"], "n": [1, 2]}).groupby("city")["n"].sum(),
    )

    def share(name):
        scope["__phlo_share"](name, 10_000)
        return json.loads(capsys.readouterr().out.removeprefix("__phlo_json__:"))

    assert share("nothing") == share("number") == {"found": False}
    assert "a name of their own" in share("twice")["refused"]
    assert "holds bytes" in share("raw")["refused"]
    assert share("large") == {"found": True, "too_large": True}
    # What the rows are grouped by is a column too.
    assert share("totals")["columns"] == [["city", "varchar"], ["n", "bigint"]]


@pytest.fixture
def kernel_dir():
    # IPC socket paths must stay short, so not under pytest's long tmp_path.
    folder = Path(tempfile.mkdtemp(prefix="pk-"))
    folder.chmod(0o700)
    yield folder
    shutil.rmtree(folder, ignore_errors=True)


@pytest.fixture
def kernel_host(kernel_dir):
    """A real kernel host on a free port, with kernels as this test's own user.

    The tests cover the API's side of the conversation; the host's isolation
    (separate users, no network) is exercised in its container, not here.
    """
    pytest.importorskip("jupyter_client")
    pytest.importorskip("ipykernel")
    import asyncio
    from types import SimpleNamespace

    import tornado.httpserver
    import tornado.netutil

    from phlo_api import notebook_gateway

    launcher = notebook_gateway.SameUserLauncher(kernel_dir / "host")
    launcher.prepare()
    token = "test-token-" + "x" * 40
    loop = asyncio.new_event_loop()
    started = threading.Event()
    state = SimpleNamespace(loop=loop, token=token, url="", host=None)

    def serve() -> None:
        asyncio.set_event_loop(loop)
        state.host = notebook_gateway.KernelHost(launcher)
        sockets = tornado.netutil.bind_sockets(0, "127.0.0.1")
        server = tornado.httpserver.HTTPServer(notebook_gateway.make_app(state.host, token))
        server.add_sockets(sockets)
        state.url = f"http://127.0.0.1:{sockets[0].getsockname()[1]}"
        started.set()
        loop.run_forever()

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    assert started.wait(10)
    yield state
    asyncio.run_coroutine_threadsafe(state.host.stop_all(), loop).result(30)
    loop.call_soon_threadsafe(loop.stop)
    thread.join(10)


class _SlowStartLauncher(notebook_gateway.SameUserLauncher):
    """A kernel that takes longer than jupyter_client's one-second heartbeat window to start."""

    def spawn(self, kernel, python, connection):
        folder = self.kernel_folder(kernel)
        log = (folder / "kernel.log").open("ab")
        boot = (
            "import runpy, sys, time; time.sleep(1.5); "
            f"sys.argv = ['ipykernel_launcher', '-f', {str(connection)!r}]; "
            "runpy.run_module('ipykernel_launcher', run_name='__main__')"
        )
        try:
            return subprocess.Popen(
                [python, "-c", boot],
                env=notebook_gateway._kernel_environment(folder),
                cwd=folder / "work",
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                process_group=0,
            )
        finally:
            log.close()


@pytest.mark.timeout(120)
def test_a_kernel_slower_than_the_first_heartbeat_still_starts(kernel_dir):
    """A busy host can miss the first heartbeat; that is not a dead kernel."""
    pytest.importorskip("jupyter_client")
    pytest.importorskip("ipykernel")
    import asyncio

    launcher = _SlowStartLauncher(kernel_dir / "host")
    launcher.prepare()

    async def scenario() -> notebook_gateway.Kernel:
        host = notebook_gateway.KernelHost(launcher)
        kernel = await host.start("a" * 16, [])
        for _ in range(3000):
            if kernel.state in {"ready", "failed"}:
                break
            await asyncio.sleep(0.02)  # reason: polls a real kernel
        await host.stop_all()
        return kernel

    kernel = asyncio.run(scenario())
    assert kernel.state == "ready", kernel.message


class _FakeEngine(TrinoReadOnlyQuery):
    """The Trino read-only path with its scope fixed, so no preview coordinator is needed."""

    def scope(self, env, ref):
        return "lake"


class _FakeClickHouse:
    """A second installed engine, with no catalog browser."""

    sql_dialect = "clickhouse"
    display_name = "ClickHouse"

    def scope(self, env, ref):
        return "marts"

    def validate(self, sql, scope):
        return sql


def _fake_engine(name=None):
    """Trino is selected; ClickHouse is installed too; anything else is not."""
    from phlo.capabilities import ReadOnlyQueryUnavailable

    if name in (None, "trino"):
        return "trino", _FakeEngine()
    if name == "clickhouse":
        return "clickhouse", _FakeClickHouse()
    raise ReadOnlyQueryUnavailable(f"The query engine {name!r} has no read-only query path.")


class _Queries(list):
    """SQL each lakehouse cell ran, with the engine it asked for in ``engines``."""

    def __init__(self):
        super().__init__()
        self.engines: list[str | None] = []


@pytest.fixture
def kernel_api(notebook_api, monkeypatch, kernel_dir, kernel_host):
    monkeypatch.setenv("PHLO_NOTEBOOK_KERNELS", "1")
    monkeypatch.setenv("PHLO_V1_QUERY_SINGLE_PROCESS", "1")
    monkeypatch.setenv("PHLO_NOTEBOOK_KERNEL_DIR", str(kernel_dir))
    monkeypatch.setenv("PHLO_NOTEBOOK_GATEWAY_URL", kernel_host.url)
    monkeypatch.setenv("PHLO_NOTEBOOK_GATEWAY_TOKEN", kernel_host.token)
    monkeypatch.setenv("PHLO_NOTEBOOK_SCHEDULE_KEY", SCHEDULE_KEY)
    registry = KernelRegistry(
        kernel_dir, gateway_url=kernel_host.url, gateway_token=kernel_host.token
    )
    monkeypatch.setattr(v1_notebooks, "REGISTRY", registry)
    monkeypatch.setattr(v1_notebooks, "resolve_read_only_query", _fake_engine)
    queries = _Queries()

    def fake_rows(_deployment, _access, _request=None):
        async def run(env, sql, cancelled, engine=None, given=None, told=None):
            if sql.startswith("INSERT"):
                queries.append(await given("tidy"))
                return {"said": "Added 2 rows to gold.trials."}
            _fake_engine(engine)  # a named engine that is not installed fails, never falls back
            queries.append(sql)
            queries.engines.append(engine)
            return ROWS

        return run

    monkeypatch.setattr(v1_notebooks, "sql_rows", fake_rows)
    client, root = notebook_api
    yield client, root, registry, queries
    for record in registry.records():
        registry._remove(record)


def _start(client, path="market/trials.ipynb") -> dict:
    started = client.post("/api/v1/notebooks/kernels?env=prod", json={"path": path})
    assert started.status_code == 201, started.text
    kernel = started.json()
    deadline = time.monotonic() + 600
    while kernel["status"] in {"installing", "starting"} and time.monotonic() < deadline:
        time.sleep(0.05)  # reason: polls a real kernel process, which has no event to wait on
        kernel = next(
            k
            for k in client.get("/api/v1/notebooks/kernels?env=prod").json()
            if k["id"] == kernel["id"]
        )
    assert kernel["status"] == "idle", kernel
    return kernel


@pytest.mark.timeout(120)
def test_a_kernel_that_cannot_start_says_why(kernel_api, monkeypatch):
    client, *_ = kernel_api

    def broken(_host, _kernel):
        raise RuntimeError("There is no Python here.")

    with monkeypatch.context() as patched:
        patched.setattr(notebook_gateway.KernelHost, "_launch", broken)
        answer = client.post(
            "/api/v1/notebooks/kernels?env=prod", json={"path": "market/trials.ipynb"}
        )
    assert answer.status_code == 503, answer.text
    assert "The kernel did not start: There is no Python here." in answer.text
    # The next try is not held back by the kernel that failed.
    _start(client)


def _begin(client, kernel: str, body: dict) -> dict:
    started = client.post(f"/api/v1/notebooks/kernels/{kernel}/runs?env=prod", json=body)
    assert started.status_code == 202, started.text
    return started.json()


def _wait(client, kernel: str, run: dict, until=lambda run: run["status"] != "running") -> dict:
    """Read a run until ``until`` holds for it."""
    url = f"/api/v1/notebooks/kernels/{kernel}/runs/{run['id']}?env=prod"
    deadline = time.monotonic() + 120
    while not until(run):
        assert time.monotonic() < deadline, run
        time.sleep(0.02)  # reason: polls a real kernel process, which has no event to wait on
        run = client.get(url).json()
    return run


def _run(client, kernel: str, body: dict) -> dict:
    return _wait(client, kernel, _begin(client, kernel, body))


def test_sql_gets_the_data_frame_that_it_names(kernel_api, monkeypatch):
    async def fine(*_args):
        return True

    monkeypatch.setattr(v1_notebooks, "_check_cell", fine)
    client, _, _, queries = kernel_api
    kernel = _start(client)["id"]
    _run(
        client,
        kernel,
        {"kind": "python", "source": "import pandas\ntidy = pandas.DataFrame({'a': [1, 2]})"},
    )
    saved = _run(
        client, kernel, {"kind": "sql", "source": "INSERT INTO gold.trials SELECT * FROM tidy"}
    )
    assert saved["result"]["outputs"][0]["text"] == "Added 2 rows to gold.trials.\n"
    assert queries[-1] == GivenRows((("a", "bigint"),), '[["1"], ["2"]]')

    _run(client, kernel, {"kind": "python", "source": "tidy['a'] = 'x' * 1_500_000"})
    refused = _run(
        client, kernel, {"kind": "sql", "source": "INSERT INTO gold.trials SELECT * FROM tidy"}
    )
    assert refused["status"] == "error"
    assert "holds more than SQL can save at once" in refused["result"]["outputs"][0]["text"]

    # What a kernel says is notebook code's word, which must not get into the SQL.
    _run(
        client,
        kernel,
        {
            "kind": "python",
            "source": "def __phlo_share(name, limit):\n"
            '    print(\'__phlo_json__:{"found": true, "columns": [["a", "bigint) --"]], '
            '"rows": []}\')',
        },
    )
    fooled = _run(
        client, kernel, {"kind": "sql", "source": "INSERT INTO gold.trials SELECT * FROM tidy"}
    )
    assert "could not be read" in fooled["result"]["outputs"][0]["text"]


@pytest.mark.timeout(240)
def test_cells_run_in_the_background_and_keep_their_outputs(kernel_api, actor, denied):
    client, root, _, queries = kernel_api
    kernel = _start(client)["id"]
    base = f"/api/v1/notebooks/kernels/{kernel}"

    trials = _run(
        client,
        kernel,
        {
            "kind": "sql",
            "source": "SELECT modality, starts FROM lake.gold.trials",
            "name": "trials",
            "cell_id": "q1",
        },
    )
    assert trials["status"] == "ok", trials
    assert trials["result"]["table"]["row_count"] == 2
    assert queries == ["SELECT modality, starts FROM lake.gold.trials"]

    invalid = client.post(
        f"{base}/runs?env=prod",
        json={"kind": "sql", "source": "COPY lake.gold.trials TO 'x.csv'", "name": "x"},
    )
    assert invalid.status_code == 422

    # The cell ends only once its first output has been read, so it was read while running.
    gate = root / "progress-was-read"
    source = (
        "import os, time\n"
        "print('tick 0', flush=True)\n"
        "for i in range(1000):\n"
        f"    if os.path.exists({str(gate)!r}):\n"
        "        break\n"
        "    time.sleep(0.02)\n"
        # Works on the pandas and the polars frame a query may give.
        "rows = zip(trials['modality'], trials['starts'])\n"
        "growth = type(trials)([{'modality': m, 'starts': n} for m, n in rows if n > 50])\n"
        "del rows"
    )
    running = _begin(
        client,
        kernel,
        {"kind": "python", "source": source, "name": "growth", "cell_id": "py1"},
    )
    partial = _wait(
        client, kernel, running, lambda run: run["result"] or run["status"] != "running"
    )
    assert partial["status"] == "running", partial
    assert "tick 0" in "".join(o["text"] or "" for o in partial["result"]["outputs"])
    gate.touch()
    slow = _wait(client, kernel, partial)
    assert slow["status"] == "ok"
    assert slow["result"]["execution_count"] == 1
    assert slow["result"]["table"]["rows"] == [{"modality": "CAR-T", "starts": 96}]

    total = _run(
        client,
        kernel,
        {
            "kind": "duckdb",
            "source": "SELECT sum(starts)::INT AS starts FROM trials",
            "name": "total",
        },
    )
    assert total["result"]["table"]["rows"][0]["starts"] == 123

    failed = _run(client, kernel, {"kind": "python", "source": "1/0"})
    assert failed["status"] == "error"
    assert failed["result"]["outputs"][-1]["ename"] == "ZeroDivisionError"

    names = [v["name"] for v in client.get(f"{base}/variables?env=prod").json()["items"]]
    assert names == ["trials", "i", "growth", "total"]

    completions = client.post(
        f"{base}/complete?env=prod", json={"code": "growth.colu", "cursor": 11}
    ).json()
    assert "columns" in " ".join(completions["matches"])

    secret = _run(
        client,
        kernel,
        {"kind": "python", "source": "import os; print(os.environ.get('PHLO_PROJECT_PATH'))"},
    )
    assert secret["result"]["outputs"][0]["text"].strip() == "None"

    saved = client.get("/api/v1/notebooks/outputs?env=prod&path=market/trials.ipynb").json()
    by_cell = {item["cell_id"]: item for item in saved["items"]}
    assert set(by_cell) == {"q1", "py1"}
    assert by_cell["q1"]["run"]["table"]["row_count"] == 2
    assert by_cell["q1"]["actor"] == "analyst"

    denied.add("dataset.query")
    forbidden = client.post(
        f"{base}/runs?env=prod",
        json={"kind": "sql", "source": "SELECT 1", "name": "one"},
    )
    assert forbidden.status_code == 403
    denied.clear()

    actor["subject"] = "someone-else"
    assert client.get("/api/v1/notebooks/kernels?env=prod").json() == []
    for method, path, body in (
        ("GET", "variables", None),
        ("GET", "packages", None),
        ("GET", f"runs/{total['id']}", None),
        ("POST", "runs", {"kind": "python", "source": "total = None"}),
        ("POST", "complete", {"code": "growth.sort_v", "cursor": 13}),
        ("POST", "interrupt", None),
        ("POST", "restart", None),
        ("DELETE", "", None),
    ):
        url = f"{base}/{path}".rstrip("/")
        refused = client.request(method, f"{url}?env=prod", json=body)
        assert refused.status_code == 404, (method, path, refused.text)
    actor["subject"] = "analyst"
    # The kernel is still there, with what its owner left in it.
    kept = client.get(f"{base}/variables?env=prod").json()["items"]
    assert [v["name"] for v in kept] == ["trials", "i", "growth", "total"]
    assert next(v for v in kept if v["name"] == "total")["type"].endswith(".DataFrame")

    assert client.post(f"{base}/restart?env=prod").status_code == 200
    assert client.get(f"{base}/variables?env=prod").json()["items"] == []
    assert client.delete(f"{base}?env=prod").status_code == 204
    assert client.get(f"{base}/variables?env=prod").status_code == 404


@pytest.mark.timeout(240)
def test_interrupt_stops_a_long_cell_and_the_kernel_reports_busy(kernel_api, monkeypatch):
    client, _, _, _ = kernel_api
    kernel = _start(client)["id"]
    base = f"/api/v1/notebooks/kernels/{kernel}"
    source = "import time\nprint('going', flush=True)\ntime.sleep(60)"
    started = _begin(client, kernel, {"kind": "python", "source": source})
    # Interrupting a cell that has not begun would not stop it.
    _wait(client, kernel, started, lambda run: run["result"])
    # A cell may say nothing for longer than one poll of its output and still be running.
    time.sleep(1.2)  # reason: the silence under test outlasts the one-second poll
    assert client.get(f"{base}/runs/{started['id']}?env=prod").json()["status"] == "running"
    assert [k["status"] for k in client.get("/api/v1/notebooks/kernels?env=prod").json()] == [
        "busy"
    ]
    # The full wait for the busy lock is for short helper calls; a shorter one refuses the same.
    monkeypatch.setattr(notebook_kernels, "RUN_LOCK_WAIT_SECONDS", 0.1)
    second = client.post(f"{base}/runs?env=prod", json={"kind": "python", "source": "1"})
    assert second.status_code == 409
    assert client.post(f"{base}/interrupt?env=prod").status_code == 200
    assert _wait(client, kernel, started)["status"] == "cancelled"


def test_a_run_waits_out_a_helper_call_holding_the_kernel(kernel_api):
    # Run all asks for the next cell while the page still reads the variables.
    client, _, registry, _ = kernel_api
    kernel = _start(client)["id"]
    lock = notebook_kernels._try_lock(registry.root / kernel / "busy.lock")
    assert lock is not None
    threading.Timer(0.2, os.close, (lock,)).start()
    run = _run(client, kernel, {"kind": "python", "source": "answer = 42"})
    assert run["status"] == "ok", run


def _wheel(folder: Path) -> Path:
    """A tiny pure-Python wheel, so installing packages needs no network."""
    wheel = folder / "phlo_nb_demo-1.0-py3-none-any.whl"
    info = "phlo_nb_demo-1.0.dist-info"
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr("phlo_nb_demo.py", "VALUE = 42\n")
        archive.writestr(
            f"{info}/METADATA", "Metadata-Version: 2.1\nName: phlo-nb-demo\nVersion: 1.0\n"
        )
        archive.writestr(
            f"{info}/WHEEL",
            "Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        )
        archive.writestr(f"{info}/RECORD", "")
    return wheel


@pytest.fixture
def package_index(tmp_path):
    root = tmp_path / "index"
    project = root / "simple" / "phlo-nb-demo"
    project.mkdir(parents=True)
    wheel = _wheel(project)
    (project / "index.html").write_text(f'<a href="{wheel.name}">{wheel.name}</a>')
    (root / "simple" / "index.html").write_text('<a href="phlo-nb-demo/">phlo-nb-demo</a>')
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(root))
    )
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}/simple"
    server.shutdown()
    server.server_close()


@pytest.mark.timeout(600)
def test_notebook_packages_install_into_their_own_environment(
    kernel_api, kernel_host, monkeypatch, package_index
):
    client, _, registry, _ = kernel_api
    document = _open(client)
    url = "/api/v1/notebooks/content?env=prod&path=market/trials.ipynb"
    client.put(
        url,
        json={
            "cells": document["cells"],
            "expected_digest": document["digest"],
            "packages": ["phlo-nb-demo==1.0"],
        },
    )
    refused = client.post(
        "/api/v1/notebooks/kernels?env=prod", json={"path": "market/trials.ipynb"}
    )
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "notebook_packages_disabled"

    monkeypatch.setenv("PHLO_NOTEBOOK_PACKAGES", "1")
    kernel_host.host.package_index = package_index
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
    first = client.post("/api/v1/notebooks/kernels?env=prod", json={"path": "market/trials.ipynb"})
    assert first.json()["status"] == "installing"
    kernel = _start(client)["id"]
    run = _run(
        client,
        kernel,
        {"kind": "python", "source": "import phlo_nb_demo\nprint(phlo_nb_demo.VALUE)"},
    )
    assert run["result"]["outputs"][0]["text"].strip() == "42", run
    packages = client.get(f"/api/v1/notebooks/kernels/{kernel}/packages?env=prod").json()
    sources = {item["name"].lower(): item["source"] for item in packages["items"]}
    assert packages["requested"] == ["phlo-nb-demo==1.0"]
    assert sources["phlo-nb-demo"] == "notebook"
    assert sources["ipykernel"] == "base"


@pytest.mark.timeout(300)
def test_run_all_in_background_and_on_a_schedule(kernel_api, monkeypatch, kernel_dir):
    client, root, registry, queries = kernel_api
    started = client.post("/api/v1/notebooks/runs?env=prod&path=market/trials.ipynb")
    assert started.status_code == 202
    deadline = time.monotonic() + 120
    runs = {}
    while time.monotonic() < deadline:
        runs = client.get("/api/v1/notebooks/runs?env=prod&path=market/trials.ipynb").json()
        if runs["items"] and runs["items"][0]["status"] != "running":
            break
        time.sleep(0.05)  # reason: polls a real kernel process, which has no event to wait on
    latest = runs["items"][0]
    assert latest["status"] == "ok", latest
    assert latest["trigger"] == "manual"
    assert [c["cell_id"] for c in latest["cells"]] == ["q1", "py1"]
    assert registry.records() == []  # the run's own kernel is stopped afterwards
    outputs = client.get("/api/v1/notebooks/outputs?env=prod&path=market/trials.ipynb").json()
    assert {item["cell_id"] for item in outputs["items"]} == {"q1", "py1"}

    pytest.importorskip("croniter")
    document = _open(client)
    client.put(
        "/api/v1/notebooks/schedule?env=prod&path=market/trials.ipynb",
        json={"cron": "*/15 * * * *", "expected_digest": document["digest"]},
    )

    async def query(env, sql, cancelled, engine=None, given=None, told=None):
        return ROWS

    scheduler = NotebookScheduler(
        registry,
        project=lambda: root,
        query=lambda _document, _schedule: query,
        timeout=60,
        output_days=14,
        allow_packages=False,
        envs=lambda: {"prod"},
        schedule_key=lambda: SCHEDULE_KEY,
    )
    import asyncio

    # Count from when the schedule was set, not from now: the two can fall in
    # different 15-minute slots when the test runs across a boundary.
    notebook = json.loads((root / "notebooks" / "market" / "trials.ipynb").read_text())
    since = datetime.fromtimestamp(notebook["metadata"]["phlo"]["schedule"]["since"], UTC)
    since = since.replace(second=0, microsecond=0)
    slot = since - timedelta(minutes=since.minute % 15)
    # The slot the schedule was set in already passed: it does not run at once.
    assert asyncio.run(scheduler.tick(slot + timedelta(minutes=14, seconds=59))) == []
    now = slot + timedelta(minutes=17)
    assert asyncio.run(scheduler.tick(now)) == ["market/trials.ipynb"]
    assert asyncio.run(scheduler.tick(now)) == []  # once per due time
    scheduled = client.get("/api/v1/notebooks/runs?env=prod&path=market/trials.ipynb").json()
    assert scheduled["items"][0]["trigger"] == "schedule"
    assert scheduled["items"][0]["actor"] == "analyst"

    # The notebook file alone cannot name who a schedule runs as: a forged
    # owner breaks the signature, and the due run is refused and reported.
    path = root / "notebooks" / "market" / "trials.ipynb"
    raw = json.loads(path.read_text())
    raw["metadata"]["phlo"]["schedule"]["owner"] = "admin"
    path.write_text(json.dumps(raw))
    later = now + timedelta(minutes=15)
    assert asyncio.run(scheduler.tick(later)) == ["market/trials.ipynb"]
    refused = client.get("/api/v1/notebooks/runs?env=prod&path=market/trials.ipynb").json()
    assert refused["items"][0]["status"] == "failed"
    assert "paused" in refused["items"][0]["message"]
    assert len(registry.records()) == 0


def test_a_schedule_set_as_a_slot_begins_waits_for_the_next_one(kernel_api):
    pytest.importorskip("croniter")
    import asyncio

    client, root, registry, _ = kernel_api
    document = _open(client)
    client.put(
        "/api/v1/notebooks/schedule?env=prod&path=market/trials.ipynb",
        json={"cron": "*/15 * * * *", "expected_digest": document["digest"]},
    )
    slot = datetime(2026, 12, 22, 12, 45, tzinfo=UTC)
    path = root / "notebooks" / "market" / "trials.ipynb"
    raw = json.loads(path.read_text())
    raw["metadata"]["phlo"]["schedule"]["since"] = int(slot.timestamp())
    path.write_text(json.dumps(raw))
    # The changed file no longer matches its signature, so a due run is only
    # recorded as refused: nothing starts a kernel here.
    scheduler = NotebookScheduler(
        registry,
        project=lambda: root,
        query=lambda _document, _schedule: None,
        timeout=60,
        output_days=14,
        allow_packages=False,
        envs=lambda: {"prod"},
        schedule_key=lambda: SCHEDULE_KEY,
    )
    assert asyncio.run(scheduler.tick(slot + timedelta(minutes=2))) == []
    assert asyncio.run(scheduler.tick(slot + timedelta(minutes=17))) == ["market/trials.ipynb"]


def test_editing_a_scheduled_notebook_pauses_it_unless_its_owner_saves(
    kernel_api, actor, monkeypatch
):
    pytest.importorskip("croniter")
    client, root, _, _ = kernel_api
    from phlo_api import notebook_signing

    url = "/api/v1/notebooks/schedule?env=prod&path=market/trials.ipynb"
    document = _open(client)
    scheduled = client.put(url, json={"cron": "0 * * * *", "expected_digest": document["digest"]})
    assert scheduled.status_code == 200, scheduled.text

    def valid() -> bool:
        current = notebook_files.read_notebook(root, "market/trials.ipynb")
        return notebook_signing.verify(SCHEDULE_KEY, current)

    assert valid()
    content = "/api/v1/notebooks/content?env=prod&path=market/trials.ipynb"
    document = _open(client)
    cells = [*document["cells"], {"id": "py2", "kind": "python", "source": "print(1)"}]
    saved = client.put(content, json={"cells": cells, "expected_digest": document["digest"]})
    assert saved.status_code == 200, saved.text
    assert valid()  # its owner saved: still signed, for the new code

    actor["subject"] = "editor"
    document = _open(client)
    cells = [*document["cells"], {"id": "py3", "kind": "python", "source": "print(2)"}]
    saved = client.put(content, json={"cells": cells, "expected_digest": document["digest"]})
    assert saved.status_code == 200, saved.text
    assert not valid()  # someone else's edit pauses it


def test_schedules_need_a_signing_key(notebook_api, monkeypatch):
    client, _ = notebook_api
    monkeypatch.delenv("PHLO_NOTEBOOK_SCHEDULE_KEY", raising=False)
    document = _open(client)
    refused = client.put(
        "/api/v1/notebooks/schedule?env=prod&path=market/trials.ipynb",
        json={"cron": "0 * * * *", "expected_digest": document["digest"]},
    )
    assert refused.status_code == 503
    assert refused.json()["error"]["code"] == "notebook_schedules_unavailable"


# -- publishing -----------------------------------------------------------------


def _git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(root), *args], check=True, capture_output=True, text=True
    ).stdout


@pytest.fixture
def git_project(notebook_api, monkeypatch):
    if shutil.which("git") is None:
        # reason: the git commit routes shell out to git, which minimal images may lack.
        pytest.skip("git is not installed")
    client, root = notebook_api
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.name", "Phlo API")
    _git(root, "config", "user.email", "api@phlo.invalid")
    _git(root, "config", "commit.gpgsign", "false")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "init")
    monkeypatch.setenv("PHLO_NOTEBOOK_GIT_COMMIT", "1")
    return client, root


def test_git_commit_only_the_chosen_notebook_and_never_on_main(git_project):
    client, root = git_project
    document = _open(client)
    cells = document["cells"]
    cells[2]["source"] = "x = 3"
    client.put(
        "/api/v1/notebooks/content?env=prod&path=market/trials.ipynb",
        json={"cells": cells, "expected_digest": document["digest"]},
    )
    (root / "unrelated.txt").write_text("staged elsewhere")
    _git(root, "add", "unrelated.txt")

    state = client.get("/api/v1/notebooks/git?env=prod").json()
    assert state["branch"] == "main" and state["protected"] is True
    assert state["changed"] == ["notebooks/market/trials.ipynb"]
    body = {"paths": ["notebooks/market/trials.ipynb"], "message": "Tighten trial filter"}
    refused = client.post("/api/v1/notebooks/git/commit?env=prod", json=body)
    assert refused.status_code == 409

    _git(root, "checkout", "-q", "-b", "analysis")
    outside = client.post(
        "/api/v1/notebooks/git/commit?env=prod",
        json={"paths": ["unrelated.txt"], "message": "x"},
    )
    assert outside.status_code == 409
    committed = client.post("/api/v1/notebooks/git/commit?env=prod", json=body)
    assert committed.status_code == 200, committed.text
    assert committed.json()["branch"] == "analysis"
    files_in_commit = _git(root, "show", "--name-only", "--format=%an|%s", "HEAD").split()
    assert files_in_commit[0] == "analyst|Tighten"
    assert "notebooks/market/trials.ipynb" in files_in_commit
    assert "unrelated.txt" not in files_in_commit
    assert "unrelated.txt" in _git(root, "diff", "--cached", "--name-only")


def test_the_author_commits_when_git_names_no_committer(git_project, monkeypatch):
    """The API container has no git identity; the signed-in person then commits."""
    client, root = git_project
    _git(root, "config", "--unset", "user.name")
    _git(root, "config", "--unset", "user.email")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    _git(root, "checkout", "-q", "-b", "analysis")
    document = _open(client)
    cells = document["cells"]
    cells[2]["source"] = "x = 4"
    client.put(
        "/api/v1/notebooks/content?env=prod&path=market/trials.ipynb",
        json={"cells": cells, "expected_digest": document["digest"]},
    )
    body = {"paths": ["notebooks/market/trials.ipynb"], "message": "No committer"}
    committed = client.post("/api/v1/notebooks/git/commit?env=prod", json=body)
    assert committed.status_code == 200, committed.text
    assert _git(root, "show", "-s", "--format=%an|%cn", "HEAD").strip() == "analyst|analyst"


def test_git_commit_is_off_unless_the_operator_allows_it(notebook_api):
    client, _ = notebook_api
    state = client.get("/api/v1/notebooks/git?env=prod").json()
    assert state["enabled"] is False
    response = client.post(
        "/api/v1/notebooks/git/commit?env=prod",
        json={"paths": ["notebooks/market/trials.ipynb"], "message": "x"},
    )
    assert response.status_code == 503


def test_only_notebooks_can_be_committed() -> None:
    assert notebook_git.allowed_path("notebooks/a/m.ipynb") == "notebooks/a/m.ipynb"
    for path in ("notebooks/../x.ipynb", "workflows/other/m.sql"):
        with pytest.raises((notebook_git.GitRefused, notebook_files.NotebookPathError)):
            notebook_git.allowed_path(path)


class _Other:
    """Any engine that is not Trino: the catalog browser does not read it."""

    sql_dialect = "clickhouse"
    display_name = "ClickHouse"

    def scope(self, env, ref):
        return "db"


def test_the_list_names_the_selected_engine(notebook_api, monkeypatch):
    client, _ = notebook_api
    monkeypatch.setattr(v1_notebooks, "resolve_read_only_query", _fake_engine)
    engine = client.get("/api/v1/notebooks?env=prod").json()["query_engine"]
    assert engine == {
        "name": "trino",
        "label": "Trino",
        "dialect": "trino",
        "available": True,
        "reason": None,
        "catalog_browser": True,
    }

    monkeypatch.setattr(
        v1_notebooks, "resolve_read_only_query", lambda name=None: ("clickhouse", _Other())
    )
    engine = client.get("/api/v1/notebooks?env=prod").json()["query_engine"]
    assert (engine["name"], engine["label"], engine["dialect"]) == (
        "clickhouse",
        "ClickHouse",
        "clickhouse",
    )
    assert engine["available"] and not engine["catalog_browser"]


def test_an_engine_without_a_read_only_path_is_reported_not_replaced(notebook_api, monkeypatch):
    from phlo.capabilities import ReadOnlyQueryUnavailable

    client, _ = notebook_api

    def refuse(name=None):
        raise ReadOnlyQueryUnavailable("The query engine 'duckdb' has no read-only query path.")

    monkeypatch.setattr(v1_notebooks, "resolve_read_only_query", refuse)
    engine = client.get("/api/v1/notebooks?env=prod").json()["query_engine"]
    assert engine["available"] is False
    assert "'duckdb' has no read-only query path" in engine["reason"]


# -- choosing a query engine per cell -------------------------------------------


def _parse(root, raw, path="a.ipynb"):
    (root / "notebooks").mkdir(exist_ok=True)
    (root / "notebooks" / path).parent.mkdir(parents=True, exist_ok=True)
    (root / "notebooks" / path).write_text(raw)
    return notebook_files.read_notebook(root, path)


def test_a_cell_keeps_the_engine_it_picks_and_old_files_keep_the_selected_one(tmp_path):
    cells = [
        notebook_files.NotebookCell(
            id="a",
            kind="sql",
            source="SELECT 1",
            engine="lakehouse",
            name="t",
            query_engine="clickhouse",
        ),
        notebook_files.NotebookCell(
            id="b",
            kind="sql",
            source="SELECT 1",
            engine="duckdb",
            name="u",
            query_engine="clickhouse",
        ),
        notebook_files.NotebookCell(id="c", kind="sql", source="SELECT 1", name="v"),
    ]
    rendered = json.loads(notebook_files.render_notebook(cells))
    assert [cell["metadata"]["phlo"] for cell in rendered["cells"]] == [
        {"kind": "sql", "engine": "lakehouse", "query_engine": "clickhouse", "name": "t"},
        {"kind": "sql", "engine": "duckdb", "name": "u"},  # DuckDB runs in the kernel
        {"kind": "sql", "engine": "lakehouse", "name": "v"},
    ]
    read = _parse(tmp_path, json.dumps(rendered))
    assert [cell.query_engine for cell in read.cells] == ["clickhouse", None, None]

    rendered["cells"][0]["metadata"]["phlo"]["query_engine"] = "Not An Engine!"
    read = _parse(tmp_path, json.dumps(rendered))
    assert read.cells[0].query_engine is None
    with pytest.raises(notebook_files.NotebookInvalid):
        notebook_files.render_notebook([replace_cell(cells[0], query_engine="Bad Name")])


def replace_cell(cell, **changes):
    from dataclasses import replace

    return replace(cell, **changes)


def test_what_a_run_would_do_is_covered_by_the_signature(tmp_path):
    from dataclasses import replace

    from phlo_api import notebook_signing

    document = _parse(tmp_path, json.dumps(SAMPLE), "market/trials.ipynb")
    before = notebook_signing.code_digest(document)
    picked = replace(
        document,
        cells=[
            replace(c, query_engine="clickhouse") if c.kind == "sql" else c for c in document.cells
        ],
    )
    assert notebook_signing.code_digest(picked) != before
    in_role = replace(document, settings=replace(document.settings, role="admin"))
    assert notebook_signing.code_digest(in_role) != before


def test_the_list_offers_every_installed_engine(notebook_api, monkeypatch):
    client, _ = notebook_api
    monkeypatch.setattr(v1_notebooks, "resolve_read_only_query", _fake_engine)
    monkeypatch.setattr(
        v1_notebooks, "list_capabilities", lambda family: ["trino", "clickhouse", "gone"]
    )
    listing = client.get("/api/v1/notebooks?env=prod").json()
    assert listing["query_engine"]["name"] == "trino"
    engines = {item["name"]: item for item in listing["query_engines"]}
    assert [item["name"] for item in listing["query_engines"]] == ["clickhouse", "gone", "trino"]
    assert (engines["clickhouse"]["label"], engines["clickhouse"]["available"]) == (
        "ClickHouse",
        True,
    )
    assert engines["trino"]["catalog_browser"] and not engines["clickhouse"]["catalog_browser"]
    assert engines["gone"]["available"] is False
    assert "'gone'" in engines["gone"]["reason"]


def test_a_cell_runs_on_the_engine_it_picks_and_never_on_another(kernel_api):
    client, _, _, queries = kernel_api
    kernel = _start(client)["id"]
    picked = _run(
        client,
        kernel,
        {"kind": "sql", "source": "SELECT 1", "name": "marts", "query_engine": "clickhouse"},
    )
    assert picked["status"] == "ok", picked
    default = _run(client, kernel, {"kind": "sql", "source": "SELECT 1", "name": "lake"})
    assert default["status"] == "ok", default
    assert queries.engines == ["clickhouse", None]

    missing = client.post(
        f"/api/v1/notebooks/kernels/{kernel}/runs?env=prod",
        json={"kind": "sql", "source": "SELECT 1", "name": "x", "query_engine": "nope"},
    )
    assert missing.status_code == 503
    assert "'nope'" in missing.json()["error"]["message"]
    bad = client.post(
        f"/api/v1/notebooks/kernels/{kernel}/runs?env=prod",
        json={"kind": "sql", "source": "SELECT 1", "name": "x", "query_engine": "Bad!"},
    )
    assert bad.status_code == 422
    assert queries.engines == ["clickhouse", None]


def test_a_whole_notebook_run_uses_each_cells_engine(kernel_api):
    client, _, _, queries = kernel_api
    document = _open(client)
    cells = document["cells"]
    cells[1]["query_engine"] = "clickhouse"
    cells.append(
        {"id": "q2", "kind": "sql", "source": "SELECT 2", "name": "lake", "engine": "lakehouse"}
    )
    saved = client.put(
        "/api/v1/notebooks/content?env=prod&path=market/trials.ipynb",
        json={"cells": cells, "expected_digest": document["digest"]},
    )
    assert saved.status_code == 200, saved.text
    assert [c.get("query_engine") for c in saved.json()["cells"]] == [
        None,
        "clickhouse",
        None,
        None,
    ]
    client.post("/api/v1/notebooks/runs?env=prod&path=market/trials.ipynb")
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        runs = client.get("/api/v1/notebooks/runs?env=prod&path=market/trials.ipynb").json()
        if runs["items"] and runs["items"][0]["status"] != "running":
            break
        time.sleep(0.05)  # reason: polls a real kernel process, which has no event to wait on
    assert runs["items"][0]["status"] == "ok", runs["items"][0]
    assert queries.engines == ["clickhouse", None]


# -- roles ----------------------------------------------------------------------


@pytest.fixture
def ran(monkeypatch) -> list[str]:
    """The SQL that got as far as an engine."""
    sent: list[str] = []

    class Engine(_FakeEngine):
        async def run(self, sql, **_kwargs):
            sent.append(sql)
            return ROWS

    monkeypatch.setattr(v1_notebooks, "query_engine", lambda _env, _name=None: ("e", Engine(), "l"))
    return sent


def test_use_role_changes_what_the_cells_after_it_may_read(notebook_api, data_access, ran):
    import asyncio

    from phlo_api.settings import get_deployment_settings
    from phlo_api.sql_access import QueryDeniedError

    access = data_access(
        ("analyst", "dataset.query", "gold.*"),
        ("hr", "dataset.query", "hr.*"),
        roles=("analyst", "hr"),
    )
    query = v1_notebooks.sql_rows(get_deployment_settings(), access)

    def run(sql: str) -> dict:
        return asyncio.run(query("prod", sql, lambda: False))

    assert run("SELECT * FROM gold.a, hr.pay") == ROWS
    assert run("USE ROLE analyst") == {"use_role": {"role": "analyst", "roles": ["analyst"]}}
    assert run("SELECT * FROM gold.a") == ROWS
    with pytest.raises(QueryDeniedError, match="hr.pay as analyst"):
        run("SELECT * FROM hr.pay")
    assert run("USE ROLE ALL")["use_role"] == {"role": None, "roles": ["analyst", "hr"]}
    assert run("SELECT * FROM hr.pay") == ROWS
    assert len(ran) == 3


def test_only_a_cell_with_an_answer_needs_a_name():
    for sql in ("USE ROLE analyst", "DELETE FROM gold.a"):
        assert v1_notebooks._work(v1_notebooks.RunStart(kind="sql", source=sql)).name is None
    with pytest.raises(UnprocessableInputError, match="result name"):
        v1_notebooks._work(v1_notebooks.RunStart(kind="duckdb", source="SELECT 1"))


def test_a_notebook_keeps_the_role_it_was_saved_with(notebook_api):
    client, root = notebook_api
    document = _open(client)
    assert document["role"] is None
    saved = client.put(
        "/api/v1/notebooks/content?env=prod&path=market/trials.ipynb",
        json={
            "cells": document["cells"],
            "expected_digest": document["digest"],
            "role": "Sales Team",
        },
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["role"] == _open(client)["role"] == "Sales Team"
    raw = json.loads((root / "notebooks" / "market" / "trials.ipynb").read_text())
    assert raw["metadata"]["phlo"] == {"role": "Sales Team"}


def test_a_schedule_runs_with_the_roles_its_owner_has_then(notebook_api, monkeypatch, ran):
    import asyncio
    from dataclasses import replace

    from phlo.capabilities.authorization import DefaultAuthorizationPolicyBackend
    from phlo.rbac.models import CanonicalRBAC, PoliciesConfig, RolesConfig

    from phlo_api import sql_access
    from phlo_api.api import authorization
    from phlo_api.errors import ForbiddenError
    from phlo_api.settings import get_deployment_settings

    def rule(role: str, action: str, pattern: str) -> dict:
        return {
            "policy_id": f"{role}-{action}",
            "effect": "allow",
            "principal": {"roles": [role]},
            "action": action,
            "resource": {"id_pattern": pattern},
        }

    def roles_are(*names: str) -> None:
        rbac = CanonicalRBAC.from_configs(
            RolesConfig.from_dict(
                {
                    "roles": {"sales": {}, "hr": {}},
                    "subjects": {"users": {"lee": list(names)}},
                }
            ),
            PoliciesConfig.from_dict(
                {
                    "policies": [
                        rule("sales", "*", "*"),
                        rule("hr", "dataset.query", "hr.*"),
                    ]
                }
            ),
        )
        backend = DefaultAuthorizationPolicyBackend(rbac=rbac)
        for module in (sql_access, authorization):
            monkeypatch.setattr(module, "get_authorization_backend", lambda: backend)

    _, root = notebook_api
    document = notebook_files.read_notebook(root, "market/trials.ipynb")
    schedule = notebook_files.NotebookSchedule(cron="0 * * * *", env="prod", owner="lee")

    def start(schedule=schedule, document=document):
        query = v1_notebooks.scheduled_sql(get_deployment_settings(), document, schedule)
        return asyncio.run(query("prod", "SELECT * FROM hr.pay", lambda: False))

    roles_are("sales", "hr")
    assert start() == ROWS
    # In the role it was scheduled with, and never in one that was taken away since.
    in_hr = replace(schedule, role="hr")
    with pytest.raises(ForbiddenError, match="may no longer run notebooks"):
        start(in_hr)
    roles_are("sales")
    with pytest.raises(ValueError, match="do not have the role 'hr'"):
        start(in_hr)
    roles_are()
    with pytest.raises(ForbiddenError, match="lee may no longer run notebooks"):
        start()
    # roles.yaml can also name the owner by their email address.
    by_email = replace(schedule, owner="opaque-7", owner_email="lee")
    roles_are("sales")
    assert start(by_email) == ROWS
    with pytest.raises(ForbiddenError, match="opaque-7 may no longer run notebooks"):
        start(replace(by_email, owner_email=None))


def test_a_schedule_knows_its_owner_by_the_email_that_was_checked(notebook_api, monkeypatch):
    from phlo.capabilities import AuthPrincipal
    from phlo.identity.bridge import ROLE_IN_USE

    client, root = notebook_api
    path = "/api/v1/notebooks/schedule?env=prod&path=market/trials.ipynb"

    def schedule_as(role: str | None, verified: bool = True):
        opened = _open(client)
        saved = client.put(
            "/api/v1/notebooks/content?env=prod&path=market/trials.ipynb",
            json={"cells": opened["cells"], "expected_digest": opened["digest"], "role": role},
        )
        owner = AuthPrincipal(
            subject="opaque-7",
            principal_type="user",
            email="lee@example.com",
            claims={"email_verified": verified},
            attributes={ROLE_IN_USE: "viewer"},
        )
        monkeypatch.setattr(v1_notebooks, "get_request_principal", lambda _request: owner)
        answer = client.put(
            path, json={"cron": "0 * * * *", "expected_digest": saved.json()["digest"]}
        )
        assert answer.status_code == 200, answer.text
        assert answer.json()["schedule"]["approved"]
        return notebook_files.read_notebook(root, "market/trials.ipynb").settings.schedule

    kept = schedule_as(None)
    assert (kept.owner_email, kept.role) == ("lee@example.com", "viewer")
    # The page's role is nothing to a notebook that has its own.
    assert schedule_as("sales").role is None
    assert schedule_as(None, verified=False).owner_email is None


def test_somebody_elses_output_needs_the_right_to_read_every_table(
    notebook_api, monkeypatch, data_access, actor
):
    from phlo_api import notebook_state

    client, root = notebook_api
    run = {
        "status": "ok",
        "execution_count": 1,
        "duration_ms": 1,
        "outputs": [],
        "truncated": False,
    }
    notebook_state.record_output(
        root,
        "market/trials.ipynb",
        "q1",
        source_sha256="0" * 64,
        actor="analyst",
        run=run,
        retention_days=7,
    )

    def seen() -> int:
        url = "/api/v1/notebooks/outputs?env=prod&path=market/trials.ipynb"
        return len(client.get(url).json()["items"])

    some = data_access(("analyst", "dataset.query", "gold.*"))
    monkeypatch.setattr(v1_notebooks, "access_of", lambda _request, _env: some)
    assert seen() == 1
    actor["subject"] = "somebody-else"
    assert seen() == 0
    reader = data_access(("analyst", "*.read", "env=prod*"))
    monkeypatch.setattr(v1_notebooks, "access_of", lambda _request, _env: reader)
    assert seen() == 1
