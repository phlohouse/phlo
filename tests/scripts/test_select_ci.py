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


def test_docs_only_runs_no_code_lanes() -> None:
    selection = select(
        {
            "docs/getting-started.md",
            "README.md",
            ".github/CONTRIBUTING.md",
            "changes/opt-in-retention.md",
        }
    )
    assert selection == {
        "packages": [],
        "broad": False,
        "python": False,
        "frontend": False,
        "integration": False,
        "docs": True,
        "mutation": False,
        "reasons": {"docs": "explicit inert documentation", "code": "no executable changes"},
    }


def test_a_package_change_selects_its_dependents() -> None:
    selection = select({"packages/phlo-trino/src/phlo_trino/plugin.py"})
    # Nessie depends on Trino; Iceberg and Dagster depend on Nessie.
    assert {"phlo-trino", "phlo-nessie", "phlo-iceberg"} <= set(selection["packages"])
    assert "phlo-traefik" not in selection["packages"]
    assert selection["python"] is True
    assert selection["integration"] is True
    assert "phlo-nessie" in selection["reasons"]["python"]


def test_a_leaf_package_change_selects_only_itself() -> None:
    assert select({"packages/phlo-traefik/pyproject.toml"})["packages"] == ["phlo-traefik"]


def test_broad_changes_and_an_empty_diff_run_everything() -> None:
    for paths in ({"uv.lock"}, {"scripts/select_ci.py"}, {"src/phlo/__init__.py"}, set()):
        selection = select(paths)
        assert "phlo-api" in selection["packages"]
        assert all(selection[lane] for lane in ("python", "frontend", "integration", "docs"))


def test_non_documentation_under_docs_and_unknown_package_inputs_fail_open() -> None:
    for path in ("docs/example.py", "docs/build.js", "packages/README.txt"):
        selection = select({path})
        assert all(selection[lane] for lane in ("python", "frontend", "integration", "docs"))
        assert selection["reasons"]


def test_observatory_metadata_selects_frontend() -> None:
    assert select({"packages/phlo-observatory/pyproject.toml"})["frontend"] is True
    page = "packages/phlo-catalog-plugin/src/phlo_catalog_plugin/observatory_assets/catalog.js"
    assert select({page})["frontend"] is True
    assert select({"packages/phlo-stencil/observatory_ui/pages.tsx"})["frontend"] is True


def test_release_notes_do_not_select_the_documentation_checks() -> None:
    only_note = select({"changes/ci-faster-pr.md"})
    assert only_note["python"] is False
    assert only_note["docs"] is False

    pkg_with_note = select({"packages/phlo-traefik/src/phlo_traefik/plugin.py", "changes/note.md"})
    assert pkg_with_note["python"] is True
    assert pkg_with_note["docs"] is False


def test_api_changes_run_real_client_contract_and_browser_gates() -> None:
    assert select({"packages/phlo-api/src/phlo_api/v1_contract.py"})["frontend"] is True
    assert select({"packages/phlo-traefik/src/phlo_traefik/plugin.py"})["frontend"] is False
