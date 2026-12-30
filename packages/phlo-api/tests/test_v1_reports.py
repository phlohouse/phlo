"""Reports over HTTP: who may open, change and share one, and what each of them sees."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING

import duckdb
import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from phlo.capabilities import (
    AuthorizationPolicyBackendSpec,
    AuthPrincipal,
    QueryEngineSpec,
    QueryRows,
    ReportRendererSpec,
)
from phlo.capabilities.registry import (
    clear_capabilities,
    get_capability_registry,
    register_capability,
)
from phlo.capabilities.report_renderers import RenderedReport, ReportInvalid, ReportOutline
from phlo.capabilities.runtime import RuntimeRouting
from phlo.reports import builds as built
from phlo.security.reader import Reader

from phlo_api.api import v1_reports
from phlo_api.errors import NotFoundError, PhloApiError, error_envelope

if TYPE_CHECKING:
    from pathlib import Path

SALES = "# Sales\n$ city=Leeds\n> rows: select city, email from marts.sales where city = $city"
NOBODY = {"users": [], "roles": [], "everyone": False}


class Engine:
    def __init__(self, connection) -> None:
        self.connection = connection

    def for_ref(self, ref: str):
        return self

    def is_nan(self, expression: str) -> str:
        return expression

    def query(self, sql: str) -> QueryRows:
        cursor = self.connection.cursor()
        cursor.execute(sql)
        names = [item[0] for item in cursor.description]
        return QueryRows(names, ["VARCHAR"] * len(names), cursor.fetchall())


class Renderer:
    """A title, ``$ name=value`` and ``> name: sql``, one on each line."""

    guide = "Start with a title."

    def outline(self, path: Path, text: str, *, root: Path) -> ReportOutline:
        first, *rest = text.splitlines() or [""]
        if not first.startswith("# "):
            raise ReportInvalid("Start with a title")
        return ReportOutline(
            first[2:],
            dict(line[2:].split(": ", 1) for line in rest if line.startswith("> ")),
            dict(line[2:].split("=", 1) for line in rest if line.startswith("$ ")),
        )

    def render(self, path, text, *, root, values, run, sources) -> RenderedReport:
        outline = self.outline(path, text, root=root)
        rows = [
            run(name, sql, {**outline.parameters, **values}).rows
            for name, sql in outline.queries.items()
        ]
        return RenderedReport(f"{outline.title} {rows}", ("look here",))

    def pdf(self, html: str) -> bytes:
        return b"%PDF " + html.encode()

    def starter(self, title: str, sql: str) -> str:
        return f"# {title}\n> rows: {sql}"


class Desk:
    """The API as one person after another uses it."""

    def __init__(self, client: TestClient, root: Path) -> None:
        self.client, self.root = client, root
        self.who = "ann"
        self.admins: set[str] = set()
        self.denied: set[str] = set()
        self.closed: dict[str, str] = {}
        self.reloads: list[str] = []

    def ask(self, method: str, path: str = "", who: str | None = None, **more):
        self.who = who or self.who
        params = {"env": "prod", **more.pop("params", {})}
        return self.client.request(method, f"/api/v1/reports{path}", params=params, **more)

    def save(self, text=SALES, who="ann", name="sales", digest=None, **settings):
        payload = {
            "text": text,
            "settings": {"readers": NOBODY, "editors": NOBODY, **settings},
            "expected_digest": digest,
        }
        return self.ask("PUT", f"/{name}", who, json=payload)

    def build(self, name="sales", run_id="run-1") -> None:
        clear_capabilities("asset")
        built.register_report_assets(self.root)
        (spec,) = [
            spec
            for spec in get_capability_registry().list("asset")
            if spec.key == built.asset_name(name)
        ]
        runtime = SimpleNamespace(
            routing=RuntimeRouting(run_id=run_id),
            resources={},
            tags={},
            partition_key=None,
            logger=SimpleNamespace(warning=print, info=print),
        )
        list(spec.run.fn(runtime))


@pytest.fixture
def desk(monkeypatch, tmp_path, data_access):
    registry = get_capability_registry()
    families = (
        "asset",
        "query_engine",
        "read_only_query",
        "report_renderer",
        "authorization_policy_backend",
    )
    previous = {family: registry.list(family) for family in families}
    for family in families:
        clear_capabilities(family)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    (tmp_path / "phlo.yaml").write_text(
        "name: shop\n"
        "environments: {prod: {dagster_location: prod, nessie_ref: main}}\n"
        "exports: {destinations: {client: {to: 's3://client/in'}}}\n"
        "access_policies:\n"
        "  - {table: marts.sales, except_users: [ann], column_masks: {email: \"'***'\"}}\n",
        encoding="utf-8",
    )
    connection = duckdb.connect()
    connection.execute("create schema marts")
    connection.execute(
        "create table marts.sales as select * from (values "
        "('Leeds', 'a@example.com'), ('Bath', 'b@example.com')) t(city, email)"
    )
    register_capability("query_engine", QueryEngineSpec(name="duckdb", provider=Engine(connection)))
    register_capability("report_renderer", ReportRendererSpec(name="lines", provider=Renderer()))
    everything = data_access().backend
    register_capability(
        "authorization_policy_backend",
        AuthorizationPolicyBackendSpec(name="default", provider=everything),
    )
    app = FastAPI()
    app.include_router(v1_reports.router, prefix="/api/v1")

    @app.exception_handler(PhloApiError)
    async def api_error(_request: Request, exc: PhloApiError):
        return JSONResponse(error_envelope(exc), status_code=exc.status_code)

    with TestClient(app) as client:
        desk = Desk(client, tmp_path)

        class Access:
            def may_give_access(self) -> bool:
                return desk.who in desk.admins

            def require_read(self, tables) -> None:
                refused = set(tables) & {t for w, t in desk.closed.items() if w == desk.who}
                if refused:
                    raise v1_reports.ForbiddenError(f"You may not query {refused.pop()}.")

        async def reload(location: str) -> bool:
            desk.reloads.append(location)
            return True

        monkeypatch.setattr(
            v1_reports, "get_request_principal", lambda _: AuthPrincipal(desk.who, "user")
        )
        monkeypatch.setattr(v1_reports, "access_of", lambda *_: Access())
        monkeypatch.setattr(
            v1_reports,
            "reader_of",
            lambda _: Reader(
                frozenset({desk.who}),
                *[frozenset({"sales"} if desk.who == "sam" else ())] * 2,
            ),
        )
        monkeypatch.setattr(
            v1_reports, "is_allowed", lambda _r, _e, action, _t: action not in desk.denied
        )
        monkeypatch.setattr(v1_reports, "reload_project", reload)
        yield desk
    connection.close()
    for family, specs in previous.items():
        clear_capabilities(family)
        for spec in specs:
            register_capability(family, spec)


def names(answer) -> list[str]:
    return [item["name"] for item in answer.json()["items"]]


def test_a_new_report_is_its_authors_alone(desk):
    saved = desk.save()

    assert saved.status_code == 200, saved.text
    view = saved.json()
    assert view["summary"]["author"] == "ann" and view["summary"]["can_manage"]
    assert view["waiting_for_build"] and view["builds"] == [] and not view["changed_elsewhere"]
    assert view["parameters"] == {"city": "Leeds"}
    assert desk.reloads == ["prod"]
    assert names(desk.ask("GET")) == ["sales"]
    # Not there, as far as anybody else can tell.
    assert names(desk.ask("GET", who="bo")) == []
    for path in ("/sales", "/sales/page", "/sales/pdf", "/other", "/Not-a-name"):
        assert desk.ask("GET", path, who="bo").status_code == 404
    assert desk.ask("DELETE", "/sales", params={"digest": view["digest"]}).status_code == 404
    assert desk.save(who="bo", digest=view["digest"]).status_code == 404


def test_readers_see_the_authors_page_and_cannot_change_it(desk):
    digest = desk.save(readers={**NOBODY, "users": ["bo"], "roles": ["sales"]}).json()["digest"]
    desk.build()

    for reader in ("bo", "sam"):
        page = desk.ask("GET", "/sales/page", who=reader)
        # bo could not query this address, and sees it because ann shared it.
        assert "a@example.com" in page.json()["html"]
    view = desk.ask("GET", "/sales", who="bo").json()
    assert (view["text"], view["settings"], view["digest"]) == (None, None, None)
    assert not view["summary"]["can_edit"] and view["summary"]["tables"] == []
    assert desk.save(who="bo", digest=digest).status_code == 403
    assert desk.ask("DELETE", "/sales", params={"digest": digest}).status_code == 403
    assert desk.ask("POST", "/sales/build").status_code == 403


def test_an_editor_changes_the_text_with_their_own_access(desk):
    editors = {"users": ["bo"], "roles": [], "everyone": False}
    first = desk.save(editors=editors).json()
    desk.build()

    shared = {**first["settings"], "readers": {**NOBODY, "everyone": True}}
    refused = desk.save(who="bo", digest=first["digest"], **shared)
    assert refused.status_code == 403 and "author" in refused.text
    changed = desk.save(SALES + "\n", who="bo", digest=first["digest"], editors=editors)
    assert changed.status_code == 200, changed.text
    desk.build(run_id="run-2")

    view = desk.ask("GET", "/sales", who="ann").json()
    assert (view["summary"]["author"], view["saved_by"]) == ("ann", "bo")
    assert [one["built_as"] for one in view["builds"]] == ["bo", "ann"]
    assert "***" in desk.ask("GET", "/sales/page").json()["html"]
    older = desk.ask("GET", "/sales/page", params={"build": view["builds"][1]["id"]})
    assert "a@example.com" in older.json()["html"]


def test_somebody_who_adds_themselves_to_the_file_gains_nothing(desk):
    first = desk.save().json()
    desk.build()
    (desk.root / "domains/shared/reports/sales.yml").write_text(
        "readers: {users: [bo]}\neditors: {users: [bo]}\n", encoding="utf-8"
    )

    view = desk.ask("GET", "/sales", who="bo").json()
    assert view["changed_elsewhere"] and view["builds"] == []
    assert desk.ask("GET", "/sales/page").status_code == 404
    taken = desk.save(who="bo", digest=view["digest"], **view["settings"])
    assert taken.status_code == 403 and "outside Observatory" in taken.text
    # Its author puts it right.
    now = desk.ask("GET", "/sales", who="ann").json()
    assert desk.save(who="ann", digest=now["digest"]).status_code == 200
    assert desk.ask("GET", "/sales", who="bo").status_code == 404
    assert first["digest"] != now["digest"]


def test_whoever_gives_access_looks_after_every_report(desk):
    desk.save()
    desk.admins.add("root")

    view = desk.ask("GET", "/sales", who="root").json()
    shared = desk.save(who="root", digest=view["digest"], readers={**NOBODY, "users": ["bo"]})

    assert shared.json()["summary"]["author"] == "ann" and shared.json()["saved_by"] == "root"


def test_a_file_that_nobody_saved_here_is_for_administrators(desk):
    (desk.root / "domains/shared/reports").mkdir(parents=True, exist_ok=True)
    (desk.root / "domains/shared/reports/sales.md").write_text(SALES, encoding="utf-8")

    assert names(desk.ask("GET", who="ann")) == []
    desk.admins.add("root")
    view = desk.ask("GET", "/sales", who="root").json()
    assert view["summary"]["author"] is None and view["changed_elsewhere"]
    assert desk.save(who="root", digest=view["digest"]).json()["summary"]["author"] == "root"


def test_a_report_is_saved_only_by_somebody_who_may_read_its_tables(desk):
    desk.closed["bo"] = "marts.sales"

    assert desk.save(who="bo").status_code == 403
    assert not (desk.root / "domains/shared/reports/sales.md").exists()


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("no title", "Start with a title"),
        ("# A\n> rows: select * frm (", "rows"),
        ("# A\n> rows: select * from read_csv('/etc/passwd')", "Table functions"),
        ("# A\n> rows: select $week", "$week"),
    ],
)
def test_a_mistake_is_told_before_anything_is_saved(desk, text, said):
    answer = desk.save(text)

    assert answer.status_code == 422 and said in answer.text
    assert not (desk.root / "domains/shared/reports/sales.md").exists()


def test_two_people_do_not_undo_each_others_changes(desk):
    first = desk.save().json()
    desk.save(SALES + "\n", digest=first["digest"])

    for digest in (first["digest"], None):
        answer = desk.save(SALES + "\n\n", digest=digest)
        assert answer.status_code == 409, answer.text
    stale = desk.ask("DELETE", "/sales", params={"digest": first["digest"]})
    assert stale.status_code == 409


def test_a_time_or_a_destination_takes_more_rights(desk):
    desk.denied.add("run.manage")
    assert desk.save(cron="0 7 * * *").status_code == 403
    assert desk.save(deliver_to=["client"]).status_code == 403

    desk.denied.clear()
    assert desk.save(deliver_to=["nowhere"]).status_code == 422
    assert desk.save(cron="soon").status_code == 400
    saved = desk.save(cron="0 7 * * *", deliver_to=["client"], pdf=True)
    assert saved.json()["settings"]["cron"] == "0 7 * * *"
    # What was allowed before can stay, for somebody who may not set it.
    desk.denied.add("run.manage")
    kept = saved.json()["settings"]
    assert desk.save(SALES + "\n", digest=saved.json()["digest"], **kept).status_code == 200


def test_a_preview_reads_as_whoever_looks_and_saves_nothing(desk):
    payload = {"text": SALES, "values": {"city": "Bath"}}

    mine = desk.ask("POST", "/preview", who="ann", json=payload)
    theirs = desk.ask("POST", "/preview", who="bo", json=payload)

    assert mine.json() == {
        "html": "Sales [[['Bath', 'b@example.com']]]",
        "words": None,
        "warnings": ["look here"],
        "parameters": {"city": "Leeds"},
    }
    assert "'Bath', '***'" in theirs.json()["html"]
    assert list((desk.root / "domains/shared/reports").iterdir()) == []
    desk.closed["bo"] = "marts.sales"
    assert desk.ask("POST", "/preview", who="bo", json=payload).status_code == 403


def test_broken_files_are_shown_to_those_who_can_repair_them(desk):
    first = desk.save(readers={**NOBODY, "users": ["bo"]}).json()
    (desk.root / "domains/shared/reports/sales.yml").write_text("readers: [bo]\n", encoding="utf-8")

    (item,) = desk.ask("GET", who="ann").json()["items"]
    assert "sales.yml" in item["problem"]
    assert names(desk.ask("GET", who="bo")) == []
    view = desk.ask("GET", "/sales", who="ann").json()
    assert view["text"] == SALES and view["settings"] is None
    assert desk.save(digest=view["digest"]).status_code == 200
    assert first["digest"] != view["digest"]


def test_a_deleted_report_takes_its_builds_with_it(desk):
    digest = desk.save().json()["digest"]
    desk.build()

    assert desk.ask("DELETE", "/sales", params={"digest": digest}).status_code == 204
    assert not list((desk.root / ".phlo").rglob("*sales*"))
    assert names(desk.ask("GET")) == []


def test_an_agent_gets_what_a_report_says_without_its_page(desk):
    page = "<head><style>p{}</style></head><body><p>Up <b>4%</b>.</p></body>"
    desk.save()
    desk.build()
    built.current_build(desk.root, "sales").page.write_text(page)

    said = desk.ask("GET", "/sales/words").json()
    assert (said["title"], said["words"], said["cut"]) == ("Sales", "Up 4%.", False)
    assert desk.ask("GET", "/sales/words", who="bo").status_code == 404

    drawn = desk.ask("POST", "/preview", who="ann", json={"text": SALES, "as_words": True}).json()
    assert drawn["html"] == "" and "a@example.com" in drawn["words"]


def test_a_pdf_is_the_kept_one_or_printed_now(desk):
    digest = desk.save().json()["digest"]
    desk.build()
    printed = desk.ask("GET", "/sales/pdf")
    assert printed.headers["content-type"] == "application/pdf"
    assert printed.content.startswith(b"%PDF Sales")

    desk.save(digest=digest, pdf=True)
    desk.build(run_id="run-2")
    page = built.current_build(desk.root, "sales").printed
    page.write_bytes(b"kept")
    assert desk.ask("GET", "/sales/pdf").content == b"kept"


def test_building_starts_the_reports_asset(desk, monkeypatch):
    desk.save()

    async def unknown(*_):
        raise NotFoundError("no asset")

    monkeypatch.setattr(v1_reports.v1_assets, "_action_context", unknown)
    assert desk.ask("POST", "/sales/build").json() == {"state": "getting_ready", "run_id": None}

    async def known(*_):
        return None, None, ["job"]

    async def start(_request, asset, action, _env):
        assert (asset, action.job_name) == ("report_sales", "job")
        return SimpleNamespace(result={"run_id": "r1"})

    monkeypatch.setattr(v1_reports.v1_assets, "_action_context", known)
    monkeypatch.setattr(v1_reports.v1_assets, "v1_asset_run", start)
    assert desk.ask("POST", "/sales/build").json() == {"state": "started", "run_id": "r1"}


def test_the_names_to_share_with_are_the_projects(desk):
    assert desk.ask("GET", "/people").json() == {
        "users": [],
        "roles": [],
        "destinations": ["client"],
    }
    (desk.root / "access").mkdir()
    (desk.root / "access/roles.yaml").write_text(
        "roles: {sales: {}}\nsubjects: {users: {bo: [sales]}}\n", encoding="utf-8"
    )
    (desk.root / "access/policies.yaml").write_text("policies: []\n", encoding="utf-8")
    listed = desk.ask("GET", "/people").json()
    assert (listed["users"], listed["roles"]) == (["bo"], ["sales"])


def test_a_query_becomes_a_new_report(desk):
    assert desk.ask("GET", "/format").json() == {"guide": "Start with a title."}
    answer = desk.ask("POST", "/starter", json={"title": " Cities ", "sql": "select 1"})

    assert answer.json() == {"text": "# Cities\n> rows: select 1"}


def test_without_a_renderer_the_page_says_what_to_add(desk):
    clear_capabilities("report_renderer")

    assert "Nothing that draws reports" in desk.ask("GET").json()["unavailable"]
    assert desk.ask("POST", "/preview", json={"text": SALES}).status_code == 503
