"""The settings page, programs' accounts and signatures: what is stored, refused and audited."""

from __future__ import annotations

import time
from types import SimpleNamespace
from typing import Any

import pytest
from phlo.capabilities import AuthPrincipal
from phlo.capabilities.interfaces import AuthResult
from phlo.compliance.signatures.types import SignatureMeaning
from phlo.identity.authority import IdentityAuthority
from phlo.plugins.observatory_settings import (
    InMemorySettingsService,
    SettingsScope,
    StorageUnavailableError,
)
from test_access_sql import client as access_client
from test_access_sql import lake as lake
from test_v1_admin_identity import _client

from phlo_api.api import v1_admin_identity as admin
from phlo_api.api.operation_controls import MutationRejected
from phlo_api.errors import BackendUnavailableError

access = access_client
PAGE = "/api/v1/admin/settings"


class Admin:
    """An administrator's API, the settings that it stores and the events that it audits."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.settings = InMemorySettingsService()
        self.authority = IdentityAuthority(InMemorySettingsService())
        self.client = _client(monkeypatch, self.authority)
        self.events: list[Any] = []
        monkeypatch.setattr(admin, "_audit", self.events.append)
        monkeypatch.setattr(admin, "get_settings_service", lambda: self.settings)

    def save(self, version: int, **values: Any) -> Any:
        return self.client.put(PAGE, json={"expected_version": version, "values": values})

    def outcomes(self) -> list[tuple[str, str]]:
        return [(event.reason_code, event.outcome) for event in self.events]


@pytest.fixture
def page(monkeypatch: pytest.MonkeyPatch) -> Admin:
    return Admin(monkeypatch)


# -- settings -------------------------------------------------------------------------------


def test_settings_are_saved_as_a_whole_with_a_version(page) -> None:
    assert page.client.get(PAGE).json() == {"version": 0, "values": {}}
    assert page.save(0, theme="dark", rows=10).json() == {
        "version": 1,
        "values": {"theme": "dark", "rows": 10},
    }
    second = page.save(1, theme="light")
    assert second.json() == {"version": 2, "values": {"theme": "light"}}
    assert page.client.get(PAGE).json() == second.json()


def test_a_save_from_an_old_page_changes_nothing(page) -> None:
    page.save(0, theme="dark")
    page.events.clear()
    for version in (0, 2):
        assert page.save(version, theme="light").status_code == 409
    assert page.client.get(PAGE).json()["values"] == {"theme": "dark"}
    # Each attempt is on record, and none as a success.
    assert page.outcomes() == [("settings_update_attempt", "attempted")] * 2


def test_a_save_is_audited_before_and_after(page) -> None:
    page.save(0, theme="dark")
    attempt, saved = page.events
    assert (attempt.decision, attempt.outcome) == ("skip", "attempted")
    assert attempt.attributes == {"expected_version": 0}
    assert (saved.decision, saved.outcome, saved.attributes) == ("allow", "success", {"version": 1})
    for event in page.events:
        assert (event.actor_subject, event.authentication_source) == ("admin-id", "test-idp")
        assert (event.action, event.resource_id) == ("settings.manage", admin._SETTINGS_KEY)


@pytest.mark.parametrize(
    "values",
    [
        {"": 1},
        {"  ": 1},
        {"k" * 121: 1},
        *(
            {name: "x"}
            for name in (
                "api_TOKEN",
                "Password",
                "a.secret",
                "credentials",
                "api_key",
                "PRIVATE_KEY",
            )
        ),
        {"text": "x" * 4001},
        {"observatory.settings.features.nothing": True},
        {"observatory.settings.audit.protect_main": "yes"},
        {"nested": {"a": 1}},
        {f"key{number}": 1 for number in range(101)},
    ],
)
def test_a_setting_that_cannot_be_kept_is_refused(page, values) -> None:
    said = page.client.put(PAGE, json={"expected_version": 0, "values": values})
    assert said.status_code == 422
    assert page.client.get(PAGE).json()["version"] == 0


@pytest.mark.parametrize("number", ["inf", "-inf", "nan"])
def test_a_setting_is_a_number_that_json_has(number) -> None:
    with pytest.raises(ValueError, match="finite"):
        admin.AdminSettingsUpdate(expected_version=0, values={"rows": float(number)})


def test_the_largest_settings_are_accepted(page) -> None:
    values = {"k" * 120: "x" * 4000} | {f"key{number}": None for number in range(99)}
    assert page.save(0, **values).status_code == 200


@pytest.mark.parametrize("version", [True, "1", None])
def test_settings_that_were_damaged_are_not_overwritten(page, version) -> None:
    damaged = {"version": version, "values": {}}
    page.settings.put(SettingsScope.GLOBAL, admin._SETTINGS_KEY, damaged)
    assert page.save(1, theme="dark").status_code == 503
    assert page.settings.get(SettingsScope.GLOBAL, admin._SETTINGS_KEY).settings == damaged


def test_without_their_storage_settings_are_unavailable(page, monkeypatch) -> None:
    def down(*_args: Any) -> None:
        raise StorageUnavailableError("gone")

    monkeypatch.setattr(page.settings, "get", down)
    monkeypatch.setattr(page.settings, "mutate", down)
    assert page.client.get(PAGE).status_code == 503
    assert page.save(0, theme="dark").status_code == 503
    assert page.outcomes() == [("settings_update_attempt", "attempted")]


# -- nobody signed in ---------------------------------------------------------------------------


def test_nobody_changes_or_signs_anything_without_signing_in(page, monkeypatch) -> None:
    monkeypatch.setattr(admin, "get_request_principal", lambda _request: None)
    assert page.save(0, theme="dark").status_code == 401
    assert page.client.get("/api/v1/signatures").status_code == 401
    question = {"action": "a", "resource_type": "b", "resource_id": "c"}
    assert page.client.get("/api/v1/admin/permissions", params=question).status_code == 401
    assert page.events == []


_SIGNATURE = {
    "action": "incident.resolve",
    "target_type": "incident",
    "target_id": "i",
    "target_version": "1",
    "justification": "Looked at it",
}


@pytest.mark.parametrize(
    "said",
    [
        AuthResult(authenticated=False),
        SimpleNamespace(authenticated=False, principal=object(), session=object()),
        SimpleNamespace(authenticated=True, principal=None, session=object()),
        SimpleNamespace(authenticated=True, principal=object(), session=None),
        SimpleNamespace(authenticated=True, principal=object(), session=object()),
    ],
)
def test_a_signature_needs_a_verified_session(page, monkeypatch, said) -> None:
    monkeypatch.setattr(admin, "authenticate_request", lambda _request: said)
    assert page.client.post("/api/v1/signatures", json=_SIGNATURE).status_code == 401
    assert (page.events, page.authority.signatures("admin-id")) == ([], [])


# -- signatures -----------------------------------------------------------------------------------


def test_a_signature_is_listed_and_audited_with_its_hash(page) -> None:
    made = page.client.post("/api/v1/signatures", json=_SIGNATURE).json()
    assert page.client.get("/api/v1/signatures").json() == {"items": [made]}
    assert page.outcomes() == [
        ("signature_create_attempt", "attempted"),
        ("signature_recorded", "success"),
    ]
    attributes = page.events[1].attributes
    for name in ("signature_id", "signature_hash", "target_version", "meaning"):
        assert attributes[name] == made[name]


def _expected(**changes: Any) -> Any:
    return admin._expected_signature(
        **{
            "actor": "admin-id",
            "action": "incident.resolve",
            "target_type": "incident",
            "target_id": "i",
            "target_version": "1",
        }
        | changes
    )


def test_a_signature_approves_one_thing_once(page) -> None:
    signed = page.client.post("/api/v1/signatures", json=_SIGNATURE).json()["signature_id"]
    page.events.clear()

    for name, value in (
        ("actor", "someone"),
        ("action", "branch.merge"),
        ("target_type", "branch"),
        ("target_id", "j"),
        ("target_version", "2"),
        ("meaning", SignatureMeaning.REVIEWED),
        ("justification", "Something else"),
    ):
        with pytest.raises(admin.HTTPException) as refused:
            admin._consume_signature(page.authority, signed, _expected(**{name: value}))
        assert refused.value.status_code == 409
        assert not isinstance(refused.value, MutationRejected)
    assert {(event.decision, event.outcome) for event in page.events} == {("deny", "failure")}
    assert len(page.events) == 7

    page.events.clear()
    admin._consume_signature(page.authority, signed, _expected(justification="Looked at it"))
    assert page.events == []
    # Only a caller that has not started its change may say that nothing happened.
    with pytest.raises(MutationRejected):
        admin._consume_signature(page.authority, signed, _expected(), mutation_not_started=True)


@pytest.mark.parametrize(
    ("said", "expected"),
    [
        ({}, ("allow", "signed_admin_action", "success", {"signature_id": "s"})),
        (
            {"outcome": "attempted", "target_version": "2"},
            (
                "skip",
                "signed_action_attempt",
                "attempted",
                {"signature_id": "s", "expected_version": "2"},
            ),
        ),
    ],
)
def test_a_signed_action_is_audited_as_what_came_of_it(page, said, expected) -> None:
    actor = AuthPrincipal(subject="ann", principal_type="user", claims={"auth_time": time.time()})
    admin._action_audit(
        actor=actor,
        action="branch.merge",
        target_type="branch",
        target_id="b",
        signature_id="s",
        **said,
    )
    [event] = page.events
    assert (event.decision, event.reason_code, event.outcome, event.attributes) == expected
    assert event.authentication_source == "phlo-authentication"


# -- programs' accounts ---------------------------------------------------------------------------


def test_the_accounts_of_programs_are_listed(page, monkeypatch) -> None:
    monkeypatch.setattr(admin, "project_backend", lambda: None)
    account, _token = page.authority.create_service_account(
        name="report", idempotency_key="k", actor_subject="admin-id"
    )
    [listed] = page.client.get("/api/v1/admin/service-accounts").json()["items"]
    assert listed == {
        "subject": account.subject,
        "name": "report",
        "roles": [],
        "active": True,
        "version": 1,
        "created_at": account.created_at,
    }


def test_the_same_key_for_another_account_and_an_old_version_conflict(access, monkeypatch) -> None:
    authority = IdentityAuthority(InMemorySettingsService())
    monkeypatch.setattr(admin, "_authority", lambda: authority)
    where, headers = "/api/v1/admin/service-accounts", {"Idempotency-Key": "one"}

    def make(name: str) -> Any:
        return access.post(where, json={"name": name, "roles": ["viewer"]}, headers=headers)

    assert make(" ").status_code == 422
    assert make("\x1c").status_code == 422
    account = make(" report ").json()["account"]
    assert make("other").status_code == 409
    old = access.delete(f"{where}/{account['subject']}", headers={"Expected-Version": "2"})
    assert old.status_code == 409
    [kept] = authority.service_accounts()
    assert (kept.name, kept.active) == ("report", True)


# -- what has to be there -------------------------------------------------------------------------


def test_identities_need_their_switch_and_their_storage(monkeypatch) -> None:
    monkeypatch.setenv("PHLO_IDENTITY_AUTHORITY_ENABLED", "0")
    with pytest.raises(BackendUnavailableError, match="disabled"):
        admin._authority()

    monkeypatch.setenv("PHLO_IDENTITY_AUTHORITY_ENABLED", "1")
    opened = object()
    monkeypatch.setattr(admin, "IdentityAuthority", lambda: opened)
    assert admin._authority() is opened

    def down() -> None:
        raise StorageUnavailableError("gone")

    monkeypatch.setattr(admin, "IdentityAuthority", down)
    with pytest.raises(BackendUnavailableError, match="storage is unavailable"):
        admin._authority()


def test_a_question_about_permissions_that_nobody_decides_is_not_a_no(page, monkeypatch) -> None:
    monkeypatch.setattr(admin, "_decide", lambda *_question: None)
    question = {"action": "a", "resource_type": "b", "resource_id": "c"}
    assert page.client.get("/api/v1/admin/permissions", params=question).status_code == 503


def test_hiding_is_tried_on_the_first_environment(monkeypatch) -> None:
    targets = {
        "prod": SimpleNamespace(nessie_ref="main"),
        "staging": SimpleNamespace(nessie_ref="next"),
    }
    engine = SimpleNamespace(scope=lambda env, ref: f"{env}@{ref}")
    monkeypatch.setattr(admin, "get_environment_targets", lambda: targets)
    monkeypatch.setattr(admin, "resolve_read_only_query", lambda: ("example", engine))
    assert admin._first_engine() == (engine, "prod@main")

    def none() -> None:
        raise admin.ReadOnlyQueryUnavailable("no engine")

    monkeypatch.setattr(admin, "resolve_read_only_query", none)
    with pytest.raises(BackendUnavailableError, match="not there to try"):
        admin._first_engine()
