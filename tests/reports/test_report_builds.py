"""Builds of a report: whose access they use, when they happen, and who sees them."""

from __future__ import annotations

import json
from datetime import timedelta
from types import SimpleNamespace

import pytest

from phlo.application.discovery import _discovery_inputs
from phlo.capabilities import AuthorizationPolicyBackendSpec
from phlo.capabilities.interfaces import AuthorizationDecision, AuthPrincipal
from phlo.capabilities.registry import clear_capabilities, register_capability
from phlo.exceptions import PhloConfigError
from phlo.exports import release_wap_exports
from phlo.reports import builds as built
from phlo.reports.access import (
    Person,
    access_to,
    builds_as,
    forget_save,
    person_now,
    read_save,
    record_save,
)
from phlo.reports.files import ReportSettings, read_report, write_report
from phlo.security.reader import Reader
from tests.reports.conftest import TODAY

SALES = "# Sales\n> rows: select city, email from marts.sales order by city\n"
MASKED = (
    "access_policies:\n"
    "  - {table: marts.sales, except_roles: [owner], column_masks: {email: \"'***'\"}}\n"
)
ROLES = "roles: {owner: {}, seller: {}}\nsubjects: {users: {bo: [owner], ana: [seller]}}\n"
OWNER, SELLER = Person("bo"), Person("ana")


class Rules:
    """Allows everybody everything but the tables in ``closed``."""

    def __init__(self) -> None:
        self.closed: set[tuple[str, str]] = set()

    def explain_decision(self, principal, action, resource, context=None):
        table = resource.resource_id.rpartition("=")[2]
        refused = (principal.subject, table) in self.closed
        return AuthorizationDecision(not refused, "explicit_deny" if refused else "role_allow")


@pytest.fixture
def rules(project):
    project.settings(MASKED + "api: {authorization: {backend: test}}\n")
    (project.root / "access").mkdir()
    (project.root / "access/roles.yaml").write_text(ROLES, encoding="utf-8")
    (project.root / "access/policies.yaml").write_text("policies: []\n", encoding="utf-8")
    rules = Rules()
    register_capability(
        "authorization_policy_backend", AuthorizationPolicyBackendSpec(name="test", provider=rules)
    )
    return rules


def save(project, name, text, by, author=None, **settings):
    current = read_save(project.root, name)
    expected = read_report(project.root, name).digest if current else None
    file = write_report(project.root, name, text, ReportSettings(**settings), expected=expected)
    outline = built.outline_of(project.root, file)
    record_save(project.root, file, outline, author=author or by, saved_by=by)


def test_a_report_is_a_page_of_its_tables(project):
    project.report("sales", SALES)

    assert project.build("sales") == (
        "Sales\nrows=[('Bath', 'bob@example.com'), ('Leeds', 'ann@example.com')]\n"
        "from ['marts.sales']"
    )
    build = built.current_build(project.root, "sales")
    assert (build.title, build.tables, build.current) == ("Sales", ("marts.sales",), True)
    assert build.printed is None and build.built_as is None


def test_its_asset_runs_after_what_loads_its_tables(project):
    project.report("sales", SALES)
    project.table("marts.sales")

    spec = project.asset("sales")
    assert spec.deps == ["sales"] and spec.group == "reports"
    assert spec.run.cron is None and spec.run.watch is not None


def test_settings_give_it_a_time_a_print_and_places_to_go(project):
    project.report("sales", SALES, "cron: 0 7 * * *\npdf: true\n")

    spec = project.asset("sales")
    project.build("sales")

    assert spec.run.cron == "0 7 * * *" and spec.run.watch is None
    printed = built.current_build(project.root, "sales").printed
    assert printed.read_bytes().startswith(b"%PDF Sales")


def test_looking_for_what_the_project_has_sees_a_new_report(project):
    before = _discovery_inputs(authentication=False)
    project.report("sales", SALES)

    assert _discovery_inputs(authentication=False) != before


def test_a_broken_report_fails_its_own_run_and_nothing_else(project):
    project.report("broken", "no title")
    project.report("sales", SALES)

    assert "Leeds" in project.build("sales")
    with pytest.raises(ValueError, match="Start with a title"):
        project.build("broken")
    assert built.current_build(project.root, "broken") is None


def test_without_a_renderer_reports_are_only_files(project):
    project.report("sales", SALES)
    clear_capabilities("report_renderer")

    with pytest.raises(KeyError):
        project.asset("sales")
    with pytest.raises(PhloConfigError, match="phlo services add reports"):
        built.renderer()


def test_it_shows_what_whoever_saved_it_may_see(project, rules):
    save(project, "sales", SALES, OWNER)
    assert "ann@example.com" in project.build("sales", "run-1")
    assert built.current_build(project.root, "sales").built_as == "bo"

    save(project, "sales", SALES, SELLER, author=OWNER)
    page = project.build("sales", "run-2")

    assert "***" in page and "@" not in page


@pytest.mark.parametrize("changed", ["text", "readers", "included", "record"])
def test_a_file_changed_elsewhere_uses_nobodys_access(project, rules, changed):
    save(project, "sales", SALES, OWNER)
    if changed == "text":
        project.report("sales", SALES + "\n> more: select email from marts.sales\n")
    elif changed == "readers":
        project.report("sales", SALES, "readers: {everyone: true}\n")
    elif changed == "record":
        record = project.root / ".phlo/report-saves/sales.json"
        record.write_text("{", encoding="utf-8")
    else:
        # The same file, whose query now comes out as another one.
        file = read_report(project.root, "sales")
        outline = built.outline_of(project.root, file)
        other = type(outline)(outline.title, {"rows": "select 1"}, {})
        assert builds_as(read_save(project.root, "sales"), file, other) is None
        return

    assert "@" not in project.build("sales")
    assert built.current_build(project.root, "sales").built_as is None


def test_a_role_that_was_taken_away_no_longer_counts(project, rules):
    save(project, "sales", SALES, Person("bo", role="owner"))
    (project.root / "access/roles.yaml").write_text(
        ROLES.replace("bo: [owner]", "bo: [seller]"), encoding="utf-8"
    )

    with pytest.raises(ValueError, match="owner"):
        project.build("sales")


def test_a_table_closed_to_its_author_since_stops_the_build(project, rules):
    save(project, "sales", SALES, OWNER)
    project.build("sales", "run-1")
    rules.closed.add(("bo", "marts.sales"))

    with pytest.raises(ValueError, match="bo, who saved this report last, may not query"):
        project.build("sales", "run-2")
    # What was built before stays.
    assert built.current_build(project.root, "sales").run_id == "run-1"


def test_it_is_built_again_after_a_load_or_a_change_and_only_then(project):
    project.table("marts.sales")
    project.loads["sales"] = TODAY
    project.report("sales", SALES)

    def waiting() -> str | None:
        return built.pending(project.root, "sales")

    first = waiting()
    assert first is not None and waiting() == first
    project.build("sales", "run-1")
    assert waiting() is None

    project.loads["sales"] = TODAY + timedelta(hours=1)
    loaded = waiting()
    assert loaded not in (None, first)
    project.build("sales", "run-2")
    assert waiting() is None

    project.report("sales", SALES.replace("Sales", "Our sales"))
    assert waiting() not in (None, loaded)


def test_a_load_still_going_on_is_waited_for(project, monkeypatch):
    project.table("marts.sales")
    project.report("sales", SALES)
    project.loads["sales"] = TODAY
    monkeypatch.setattr(built, "time", SimpleNamespace(time=lambda: TODAY.timestamp() + 5))
    assert built.pending(project.root, "sales") is None

    monkeypatch.setattr(built, "time", SimpleNamespace(time=lambda: TODAY.timestamp() + 25))
    assert built.pending(project.root, "sales") is not None


def test_a_build_of_a_checked_run_waits_until_it_is_published(project):
    project.report("sales", SALES)
    before = project.build("sales", "run-1")
    project.sql("delete from marts.sales")

    # The run is still being checked: people see what they saw, and nobody the new one.
    assert project.build("sales", "run-2", **{"phlo/wap_binding": "b"}) == before
    assert [one.run_id for one in built.builds(project.root, "sales")] == ["run-1"]

    release_wap_exports("run-2", project.root)
    assert [one.run_id for one in built.builds(project.root, "sales")] == ["run-2", "run-1"]
    assert built.current_build(project.root, "sales").run_id == "run-2"


def test_a_refused_run_stays_out_of_sight_after_later_builds(project):
    project.report("sales", SALES)
    project.build("sales", "run-1", **{"phlo/wap_binding": "b"})
    project.build("sales", "run-2")

    assert [one.run_id for one in built.builds(project.root, "sales")] == ["run-2"]


def test_old_builds_make_room(project, monkeypatch):
    monkeypatch.setattr(built, "KEPT", 3)
    project.report("sales", SALES)
    for number in range(5):
        project.build("sales", f"run-{number}")

    kept = built.builds(project.root, "sales")
    assert [one.run_id for one in kept] == ["run-4", "run-3", "run-2"]
    assert [one.current for one in kept] == [True, False, False]

    built.forget_builds(project.root, "sales")
    assert built.builds(project.root, "sales") == []


def test_an_asset_of_the_same_name_is_not_replaced(project):
    project.report("sales", SALES)
    project.table("marts.report_sales")

    with pytest.raises(PhloConfigError, match="already has an asset called report_sales"):
        project.asset("sales")


def test_what_each_person_may_do_with_a_report(project, rules):
    save(
        project,
        "sales",
        SALES,
        OWNER,
        readers={"users": ["ana"]},
        editors={"roles": ["editor"]},
    )
    file, saved = read_report(project.root, "sales"), read_save(project.root, "sales")

    def may(name, *roles, working_as=None, manages_all=False):
        held = frozenset(roles)
        reader = Reader(frozenset({name}), held, held if working_as is None else working_as)
        access = access_to(file, saved, reader, manages_all=manages_all)
        return access.open, access.edit, access.manage

    assert may("ana") == (True, False, False)
    assert may("cy", "editor") == (True, True, False)
    # Another role is in use now, so that one does not count.
    assert may("cy", "editor", working_as=frozenset({"seller"})) == (False, False, False)
    assert may("bo") == (True, True, True)
    assert may("dee") == (False, False, False)
    assert may("dee", manages_all=True) == (True, True, True)
    # Nobody saved it through phlo, so no name in the file makes an author.
    assert not access_to(
        file, None, Reader(frozenset({"bo"}), *[frozenset()] * 2), manages_all=False
    ).open


def test_people_who_added_themselves_do_not_see_the_authors_rows(project, rules):
    save(project, "sales", SALES, OWNER)
    project.build("sales")
    build = built.current_build(project.root, "sales")

    assert built.may_see_build(build, saved_as_it_is=True, manage=False)
    assert not built.may_see_build(build, saved_as_it_is=False, manage=False)
    assert built.may_see_build(build, saved_as_it_is=False, manage=True)


def test_only_a_checked_address_is_remembered(project):
    unchecked = AuthPrincipal(
        "ana", "user", email="bo@example.com", claims={"email_verified": False}
    )
    checked = AuthPrincipal("ana", "user", email="ana@example.com", claims={"email_verified": True})

    assert Person.of(unchecked).names == {"ana"}
    assert Person.of(checked).names == {"ana", "ana@example.com"}


def test_a_new_report_of_an_old_name_has_no_author(project, rules):
    save(project, "sales", SALES, OWNER)
    forget_save(project.root, "sales")

    assert read_save(project.root, "sales") is None
    reader, _ = person_now(project.root, OWNER)
    assert not access_to(read_report(project.root, "sales"), None, reader, manages_all=False).open


def test_the_record_of_a_build_names_no_rows(project):
    project.report("sales", SALES)
    project.build("sales")

    manifest = built.current_build(project.root, "sales").folder / "manifest.json"
    assert "ann@example.com" not in json.dumps(json.loads(manifest.read_text()))
