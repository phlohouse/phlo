"""Check PR selection against asymmetric workspace changes."""

import importlib.util
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "select_ci", Path(__file__).resolve().parents[2] / "scripts/select_ci.py"
)
assert SPEC and SPEC.loader
select_ci = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(select_ci)
select = select_ci.select


def test_docs_only_skips_package_groups() -> None:
    selection = select({"docs/getting-started.md", "README.md", "changes/opt-in-retention.md"})
    assert selection == {
        "groups": [],
        "python": False,
        "frontend": False,
        "integration": False,
        "docs": True,
        "mutation": False,
        "reasons": {"docs": "explicit inert documentation", "code": "no executable changes"},
    }


def test_source_changes_leave_isolated_package_groups_to_dependency_changes() -> None:
    selection = select({"packages/phlo-trino/src/phlo_trino/plugin.py"})
    # Workspace coverage runs these package tests; isolation only checks manifests.
    assert selection["groups"] == []
    assert selection["python"] is True
    assert selection["integration"] is True
    assert "phlo-nessie" in selection["reasons"]["python"]


def test_broad_changes_leave_isolated_groups_to_the_queue_unless_they_change_them() -> None:
    for path in ("scripts/select_ci.py", "src/phlo/__init__.py"):
        selection = select({path})
        assert selection["groups"] == []
        assert all(selection[lane] for lane in ("python", "frontend", "integration", "docs"))
    for path in (".github/ci-package-groups.json", ".github/workflows/ci.yml"):
        assert select({path})["groups"] == select(set())["groups"]


def test_trino_manifest_selects_reverse_dependency_groups() -> None:
    selection = select({"packages/phlo-trino/pyproject.toml"})
    # Nessie depends on Trino; Iceberg and Dagster depend on Nessie.
    assert {entry["group"] for entry in selection["groups"]} == {
        "api",
        "orchestrators",
        "data",
        "interfaces",
        "platform",
        "runtime",
    }
    assert selection["python"] is True
    assert selection["integration"] is True
    # PRs run each selected group once on the 3.12 baseline; 3.13 runs nightly.
    assert sorted((entry["group"], entry["python-version"]) for entry in selection["groups"]) == [
        (group, "3.12")
        for group in ("api", "data", "interfaces", "orchestrators", "platform", "runtime")
    ]


def test_workspace_manifests_and_empty_diff_run_everything() -> None:
    for paths in ({"uv.lock"}, {"pyproject.toml", "scripts/select_ci.py"}, set()):
        selection = select(paths)
        assert {entry["group"] for entry in selection["groups"]} == {
            "platform",
            "orchestrators",
            "data",
            "api",
            "runtime",
            "interfaces",
        }
        assert selection["frontend"] is True


def test_leaf_package_does_not_run_unrelated_groups() -> None:
    selection = select({"packages/phlo-traefik/pyproject.toml"})
    assert [(entry["group"], entry["python-version"]) for entry in selection["groups"]] == [
        ("platform", "3.12"),
    ]


def test_non_documentation_under_docs_and_unknown_package_inputs_fail_open() -> None:
    for path in ("docs/example.py", "docs/build.js", "packages/README.txt"):
        selection = select({path})
        assert all(selection[lane] for lane in ("python", "frontend", "integration", "docs"))
        assert selection["reasons"]


def test_observatory_metadata_selects_frontend() -> None:
    assert select({"packages/phlo-observatory/pyproject.toml"})["frontend"] is True


def test_api_changes_run_real_client_contract_and_browser_gates() -> None:
    assert select({"packages/phlo-api/src/phlo_api/v1_contract.py"})["frontend"] is True
    assert select({"packages/phlo-traefik/src/phlo_traefik/plugin.py"})["frontend"] is False
