"""Engine-agnostic access policies: validation and the enforcer capability lookup."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, cast

import pytest

from phlo.application.access_policies import check_access_policies
from phlo.security import access_policy
from phlo.security.access_policy import AppliesTo, policy_for_table
from phlo.security.labelled import parse_access_policies
from phlo.security.policies_now import policies_for_reader
from phlo.security.reader import Reader, reading_as

POLICY = {
    "table": "sales.customers",
    "users": ["analyst"],
    "column_masks": {"email": "'***'"},
    "row_filter": "region = 'EU'",
}


ANA = Reader(frozenset({"ana-id", "ana@example.com"}), frozenset(), frozenset())


def _no_enforcers(monkeypatch: pytest.MonkeyPatch, enforcers: list | None = None) -> None:
    registry = SimpleNamespace(list=lambda family: enforcers or [])
    monkeypatch.setattr("phlo.application.access_policies.discover_capabilities", lambda: None)
    monkeypatch.setattr(
        "phlo.application.access_policies.get_capability_registry", lambda: registry
    )


def test_absent_key_is_the_default_and_needs_no_enforcer(monkeypatch: pytest.MonkeyPatch) -> None:
    _no_enforcers(monkeypatch)
    assert check_access_policies({}) is None
    assert check_access_policies({"trino": {}}) is None


def test_configured_without_an_enforcer_fails_from_the_capability_lookup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _no_enforcers(monkeypatch)
    with pytest.raises(ValueError) as error:
        check_access_policies({"access_policies": [POLICY]})
    message = str(error.value)
    assert message.startswith("access_policies is configured")
    assert access_policy.CAPABILITY in message


def test_every_declared_enforcer_validates(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []

    class Enforcer:
        def validate(self, policies) -> None:
            seen.append(policies.tables[0].table)
            raise ValueError("access_policies.0.row_filter: engine says no")

    _no_enforcers(monkeypatch, [SimpleNamespace(name="engine", provider=Enforcer())])
    with pytest.raises(
        ValueError, match=r"access_policies\.0\.row_filter \(sales\.customers\): engine says no"
    ):
        check_access_policies({"access_policies": [POLICY]})
    assert seen == ["sales.customers"]


@pytest.mark.parametrize(
    ("config", "message"),
    [
        ({"access_policies": "x"}, "access_policies: must be a list"),
        ({"access_policies": []}, "access_policies: must be a list"),
        ({"access_policies": [{**POLICY, "table": "customers"}]}, "access_policies.0.table"),
        ({"access_policies": [{**POLICY, "except_users": ["a"]}]}, "set either users"),
        ({"access_policies": [{"table": "s.t", "users": ["a"]}]}, "column_masks and/or"),
        ({"access_policies": [{**POLICY, "users": ["a b"]}]}, "access_policies.0.users"),
        ({"access_policies": [{**POLICY, "row_filter": " "}]}, "access_policies.0.row_filter"),
        ({"access_policies": [{**POLICY, "extra": 1}]}, "access_policies.0.extra"),
        (
            {"access_policies": [POLICY, {**POLICY, "users": ["analyst", "b"]}]},
            "access_policies.1: user 'analyst' is already restricted",
        ),
    ],
)
def test_invalid_policies_name_the_key(config: dict, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        parse_access_policies(config)


class _Registry:
    def __init__(self, families: dict[str, list[str]], seen: list[str]) -> None:
        self.families = families
        self.seen = seen

    def list(self, family: str) -> list[SimpleNamespace]:
        seen = self.seen

        class Enforcer:
            def __init__(self, name: str) -> None:
                self.name = name

            def validate(self, policies) -> None:
                seen.append(self.name)

        return [
            SimpleNamespace(name=name, provider=Enforcer(name))
            for name in self.families.get(family, [])
        ]


def _registry(monkeypatch: pytest.MonkeyPatch, families: dict[str, list[str]]) -> list[str]:
    seen: list[str] = []
    registry = _Registry(families, seen)
    monkeypatch.setattr("phlo.application.access_policies.discover_capabilities", lambda: None)
    monkeypatch.setattr(
        "phlo.application.access_policies.get_capability_registry", lambda: registry
    )
    monkeypatch.delenv("PHLO_DEFAULT_CAPABILITIES", raising=False)
    return seen


def test_selected_engine_without_the_capability_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    _registry(
        monkeypatch,
        {"query_engine": ["clickhouse", "trino"], "access_policy_enforcer": ["trino"]},
    )
    config = {
        "access_policies": [POLICY],
        "capabilities": {"defaults": {"query_engine": "clickhouse"}},
    }
    with pytest.raises(ValueError, match="selected query engine 'clickhouse' does not declare"):
        check_access_policies(config)


def test_only_the_selected_engine_validates_its_dialect(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _registry(
        monkeypatch,
        {"query_engine": ["duckdb", "trino"], "access_policy_enforcer": ["duckdb", "trino"]},
    )
    config = {
        "access_policies": [POLICY],
        "capabilities": {"defaults": {"query_engine": "duckdb"}},
    }
    assert check_access_policies(config) is not None
    assert seen == ["duckdb"]


def test_family_default_engine_is_the_selected_one(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _registry(
        monkeypatch,
        {"query_engine": ["duckdb", "trino"], "access_policy_enforcer": ["trino"]},
    )
    assert check_access_policies({"access_policies": [POLICY]}) is not None
    assert seen == ["trino"]


def test_policy_for_table_folds_case_for_every_part() -> None:
    from phlo.security.access_policy import policy_for_table

    policies = parse_access_policies(
        {"access_policies": [{**POLICY, "catalog": "Lake", "table": "Sales.Customers"}]}
    )
    assert policy_for_table(policies, "sales", "customers", "lake") is not None
    assert policy_for_table(policies, "SALES", "CUSTOMERS", None) is not None
    assert policy_for_table(policies, "sales", "customers", "iceberg") is None


def _surface_registry(
    monkeypatch: pytest.MonkeyPatch, surfaces: tuple = (), gap: str | None = None
) -> None:
    from phlo.security.access_policy import AccessPolicySurface

    class Enforcer:
        def validate(self, policies) -> None:
            return None

    enforcer = SimpleNamespace(
        name="engine",
        provider=Enforcer(),
        surfaces=surfaces
        or (
            AccessPolicySurface("engine", "Own user", "listed_users", gap=gap),
            AccessPolicySurface("engine-preview", "Service identity", "everyone"),
        ),
    )
    families = {
        "access_policy_enforcer": [enforcer],
        "query_engine": [SimpleNamespace(name="engine"), SimpleNamespace(name="copies")],
    }
    registry = SimpleNamespace(list=lambda family: families.get(family, []))
    monkeypatch.setattr("phlo.application.access_policies.discover_capabilities", lambda: None)
    monkeypatch.setattr(
        "phlo.application.access_policies.get_capability_registry", lambda: registry
    )
    monkeypatch.delenv("PHLO_DEFAULT_CAPABILITIES", raising=False)


def test_table_view_reads_masks_and_surfaces_from_capabilities(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from phlo.application.access_policies import describe_table_access

    _surface_registry(monkeypatch)
    config = {"access_policies": [POLICY], "capabilities": {"defaults": {"query_engine": "engine"}}}
    view = describe_table_access(config, "Sales", "Customers")
    assert view.status == "protected"
    (policy,) = view.policies
    assert policy.users == ["analyst"]
    assert [(mask.column, mask.mask) for mask in policy.column_masks] == [("email", "'***'")]
    assert policy.row_filter == "region = 'EU'"
    # Nobody said who asks, so all of it counts as hidden from them.
    assert view.hidden_from_you == policy
    with reading_as(ANA):
        assert describe_table_access(config, "Sales", "Customers").hidden_from_you is None
    assert [(s.name, s.applies_to) for s in view.enforcers[0].surfaces] == [
        ("engine", "listed_users"),
        ("engine-preview", "everyone"),
    ]
    assert view.enforcers[0].selected is True
    assert view.unenforced_engines == ["copies"]


def test_table_view_says_who_still_sees_everything(monkeypatch: pytest.MonkeyPatch) -> None:
    from phlo.application.access_policies import describe_table_access

    monkeypatch.setattr("phlo.application.access_policies.runs_without_containers", lambda: False)
    _surface_registry(monkeypatch, gap="Whoever asks the engine itself sees it.")

    def still_open(policy: dict, **settings: object) -> list[str]:
        config = {"access_policies": [policy], **settings}
        return describe_table_access(config, "sales", "customers").still_open

    by_role = {**POLICY, "users": None, "roles": ["sales"]}
    # In the engine's own words, and only about a rule that it does not keep to.
    assert still_open(by_role) == ["Whoever asks the engine itself sees it."]
    assert still_open(POLICY) == []
    nobody = {
        "authentication": {"provider": "static", "static": {"enabled": True, "dev_mode": True}}
    }
    (words,) = still_open(POLICY, **nobody)
    assert words.startswith("Nobody signs in") and "phlo services init --auth" in words
    assert describe_table_access(nobody, "sales", "customers").still_open == []


def test_table_view_reports_open_unconfigured_and_invalid(monkeypatch: pytest.MonkeyPatch) -> None:
    from phlo.application.access_policies import describe_table_access

    _surface_registry(monkeypatch)
    assert describe_table_access({}, "sales", "customers").status == "not_configured"
    assert describe_table_access({"access_policies": [POLICY]}, "sales", "orders").status == "open"
    invalid = describe_table_access({"access_policies": [{"table": "x"}]}, "sales", "customers")
    assert invalid.status == "invalid"
    assert invalid.message is not None and "access_policies.0.table" in invalid.message


def test_table_view_reports_an_unenforced_selected_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    from phlo.application.access_policies import describe_table_access

    _surface_registry(monkeypatch)
    view = describe_table_access(
        {"access_policies": [POLICY], "capabilities": {"defaults": {"query_engine": "copies"}}},
        "sales",
        "customers",
    )
    assert view.status == "unenforced"
    assert view.policies == []
    assert "selected query engine 'copies'" in (view.message or "")


def test_an_enforcer_without_surfaces_applies_to_listed_users(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from phlo.application.access_policies import describe_table_access

    _surface_registry(monkeypatch)
    registry = SimpleNamespace(
        list=lambda family: (
            [SimpleNamespace(name="engine", provider=SimpleNamespace(validate=lambda p: None))]
            if family == "access_policy_enforcer"
            else [SimpleNamespace(name="engine")]
        )
    )
    monkeypatch.setattr(
        "phlo.application.access_policies.get_capability_registry", lambda: registry
    )
    view = describe_table_access({"access_policies": [POLICY]}, "sales", "customers")
    assert [(s.name, s.applies_to) for s in view.enforcers[0].surfaces] == [
        ("engine", "listed_users")
    ]


@pytest.mark.parametrize(
    ("entry", "user", "applies_to", "restricted"),
    [
        ({"users": ["analyst"]}, "analyst", "listed_users", True),
        ({"users": ["analyst"]}, "admin", "listed_users", False),
        ({"except_users": ["dagster"]}, "dagster", "listed_users", False),
        ({"except_users": ["dagster"]}, "analyst", "listed_users", True),
        ({"users": ["analyst"]}, "admin", "everyone", True),
        ({"users": ["analyst"]}, "analyst", "nobody", False),
    ],
)
def test_is_restricted(entry: dict, user: str, applies_to: AppliesTo, restricted: bool) -> None:
    from phlo.security.access_policy import TableAccessPolicy, is_restricted

    policy = TableAccessPolicy.model_validate(
        {"table": "sales.customers", "column_masks": {"email": "'x'"}, **entry}
    )
    assert is_restricted(policy, user, applies_to) is restricted


def test_a_surface_must_say_who_it_restricts() -> None:
    from phlo.security.access_policy import AccessPolicySurface

    with pytest.raises(ValueError, match="applies_to must be"):
        AccessPolicySurface("engine", "Somewhere", cast(Any, "some"))


def test_table_view_lists_allow_listed_readers_and_denied_users(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from phlo.application.access_policies import describe_table_access

    _surface_registry(monkeypatch)
    config = {
        "access_policies": [
            POLICY,
            {"users": ["consumer_a"], "tables": ["sales.orders"]},
            {"users": ["bi_tool"], "tables": ["sales.*"]},
        ],
        "capabilities": {"defaults": {"query_engine": "engine"}},
    }
    orders = describe_table_access(config, "Sales", "Orders")
    assert orders.status == "open"
    assert orders.allow_listed_readers == ["consumer_a", "bi_tool"]
    assert orders.allow_listed_denied == []
    customers = describe_table_access(config, "sales", "customers")
    assert customers.status == "protected"
    assert customers.allow_listed_readers == ["bi_tool"]
    assert customers.allow_listed_denied == ["consumer_a"]


def test_allow_lists_parse_next_to_table_policies() -> None:
    policies = parse_access_policies(
        {
            "access_policies": [
                {"users": ["a"], "tables": ["sales.orders"]},
                POLICY,
                {"users": ["a", "b"], "tables": ["marts.*"], "catalog": "iceberg"},
            ]
        }
    )
    assert policies is not None
    assert [entry.table for entry in policies.tables] == ["sales.customers"]
    assert policies.allow_listed_users == ["a", "b"]
    assert policies.allowed_tables("a") == [
        (None, "sales", "orders"),
        ("iceberg", "marts", "*"),
    ]
    assert policies.allowed_tables("analyst") is None
    assert policies.may_read("a", "marts", "anything", "iceberg")
    assert not policies.may_read("a", "marts", "anything", "other")
    assert not policies.may_read("b", "sales", "orders")
    assert policies.may_read("analyst", "sales", "orders")


def test_empty_allow_list_reads_no_tables() -> None:
    policies = parse_access_policies(
        {"access_policies": [{"users": ["a"], "tables": []}, {"users": ["b"], "tables": ["s.*"]}]}
    )
    assert policies is not None
    assert policies.allow_listed_users == ["a", "b"]
    assert policies.allowed_tables("a") == []
    assert not policies.may_read("a", "s", "t")
    assert policies.may_read("b", "s", "t")


def test_unlisted_query_readers_names_read_users_no_allow_list_names() -> None:
    from phlo.security.access_policy import unlisted_query_readers

    config = {
        "query_auth": {
            "enabled": True,
            "users": [{"user": "a", "access": "read"}, {"user": "w", "access": "write"}],
        },
        "access_policies": [{"users": ["b"], "tables": ["s.t"]}],
    }
    policies = parse_access_policies(config)
    assert unlisted_query_readers(config, policies) == ["a"]
    # Without allow-lists nobody is limited, so nothing looks revoked.
    assert (
        unlisted_query_readers(config, parse_access_policies({"access_policies": [POLICY]})) == []
    )
    assert unlisted_query_readers({**config, "query_auth": {"enabled": False}}, policies) == []


def test_check_overlaps_rejects_case_insensitive_table_and_catalog_duplicates() -> None:
    from phlo.security.labelled import parse_access_policies

    with pytest.raises(ValueError, match="already restricted"):
        parse_access_policies(
            {
                "access_policies": [
                    {
                        "catalog": "Iceberg",
                        "table": "Sales.Customers",
                        "users": ["analyst"],
                        "column_masks": {"email": "'***'"},
                    },
                    {
                        "catalog": "iceberg",
                        "table": "sales.customers",
                        "users": ["analyst"],
                        "column_masks": {"phone": "'***'"},
                    },
                ]
            }
        )


def _someone(*roles: str, working_as: tuple[str, ...] | None = None) -> Reader:
    return Reader(
        frozenset({"ana@example.com"}),
        frozenset(roles),
        frozenset(roles if working_as is None else working_as),
    )


def _policies(*entries: dict[str, Any]):
    policies = parse_access_policies(
        {"access_policies": [{"table": "sales.customers", **entry} for entry in entries]}
    )
    assert policies is not None
    return policies


MASK = {"column_masks": {"email": "'***'"}}


@pytest.mark.parametrize(
    ("who", "reader", "restricted"),
    [
        ({"roles": ["analyst"]}, _someone("analyst"), True),
        ({"roles": ["analyst"]}, _someone("developer"), False),
        # Another role that they have does not show more, and neither does working in it.
        ({"roles": ["analyst"]}, _someone("analyst", "developer"), True),
        (
            {"roles": ["analyst"]},
            _someone("analyst", "developer", working_as=("developer",)),
            True,
        ),
        # An administrator who works as an analyst sees what an analyst does.
        ({"roles": ["analyst"]}, _someone("admin", working_as=("analyst",)), True),
        ({"except_roles": ["finance"]}, _someone("finance", "analyst"), False),
        ({"except_roles": ["finance"]}, _someone("finance", working_as=("analyst",)), True),
        ({"except_roles": ["finance"]}, _someone(), True),
        ({"users": ["ana@example.com"], "roles": ["analyst"]}, _someone(), True),
        (
            {"except_users": ["ana@example.com"], "except_roles": ["finance"]},
            _someone(),
            False,
        ),
        ({"users": ["someone"]}, None, True),
        ({"except_roles": ["finance"]}, None, True),
    ],
)
def test_who_a_policy_restricts(who: dict, reader: Reader | None, restricted: bool) -> None:
    policies = _policies({**who, **MASK})
    assert policies.tables[0].restricts(reader) is restricted
    assert (policies.for_reader(reader) is None) is not restricted
    assert policies.keys_sparing(reader) == ([] if restricted else [policies.tables[0].key])


def test_everything_that_applies_to_someone_is_hidden_at_once() -> None:
    policies = _policies(
        {"roles": ["analyst"], **MASK, "row_filter": "region = 'EU'"},
        {"roles": ["temp"], "column_masks": {"EMAIL": "''", "phone": "''"}, "row_filter": "id > 1"},
    )
    both = policy_for_table(policies.for_reader(_someone("analyst", "temp")), "sales", "customers")
    assert both is not None
    assert both.column_masks == {"email": "'***'", "phone": "''"}
    assert both.row_filter == "(region = 'EU') AND (id > 1)"
    one = policy_for_table(policies.for_reader(_someone("temp")), "sales", "customers")
    assert one is not None and one.row_filter == "id > 1"


def test_a_table_has_few_entries_about_roles() -> None:
    with pytest.raises(ValueError, match="more than 4 entries about roles"):
        _policies(*({"roles": [f"r{at}"], **MASK} for at in range(5)))


@pytest.mark.parametrize(
    "who",
    [
        {"roles": ["a"], "except_roles": ["b"]},
        {"users": ["a"], "except_roles": ["b"]},
        {"roles": []},
        {"roles": [" "]},
    ],
)
def test_an_unclear_who_is_refused(who: dict) -> None:
    with pytest.raises(ValueError, match="access_policies.0"):
        _policies({**who, **MASK})


def test_a_change_of_the_files_counts_at_once(tmp_path) -> None:
    (tmp_path / "phlo.yaml").write_text("name: shop\n")
    assert policies_for_reader(tmp_path) is None
    folder = tmp_path / "access/tables"
    folder.mkdir(parents=True)
    (folder / "customers.yaml").write_text(
        "access_policies:\n"
        "  - table: sales.customers\n    roles: [analyst]\n    row_filter: id > 1\n"
    )
    assert policies_for_reader(tmp_path) is not None
    with reading_as(_someone("developer")):
        assert policies_for_reader(tmp_path) is None
    with reading_as(_someone("analyst")):
        assert policies_for_reader(tmp_path) is not None
