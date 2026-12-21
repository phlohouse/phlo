"""Regression contracts for dependency risk and failed assessment handling."""

import importlib.util
import json
import subprocess
import sys
from datetime import UTC
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "dependency_delta", Path(__file__).resolve().parents[2] / "scripts/dependency_delta.py"
)
assert SPEC and SPEC.loader
delta = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(delta)


def test_new_advisory_on_unchanged_dependency_does_not_block() -> None:
    package = ("PyPI", "example", "1.0")
    inventory = {"uv.lock": {package}}
    result = delta.compare(inventory, inventory, {package: ["NEW-ADVISORY"]})
    assert result["introduced"] == []
    assert result["existing"][0]["advisories"] == ["NEW-ADVISORY"]


def test_added_or_changed_vulnerable_version_blocks_when_the_old_one_was_clean() -> None:
    old, new = ("npm", "example", "1.0.0"), ("npm", "example", "1.0.1")
    report = delta.compare({"app": {old}}, {"app": {new}}, {new: ["CVE-1"]})
    assert report["introduced"][0]["version"] == "1.0.1"
    assert report["existing"] == []


def test_moving_to_a_version_with_fewer_advisories_does_not_block() -> None:
    # orjson 3.12.0 -> 3.11.9: drops PYSEC-2026-4404, keeps the unfixed rest.
    old, new = ("PyPI", "orjson", "3.12.0"), ("PyPI", "orjson", "3.11.9")
    results = {old: ["A", "B", "C", "D"], new: ["A", "C", "D"]}
    report = delta.compare({"app": {old}}, {"app": {new}}, results)
    assert report["introduced"] == []
    assert report["existing"][0]["version"] == "3.11.9"


def test_moving_to_a_version_with_the_same_advisories_does_not_block() -> None:
    # orjson 3.11.8 -> 3.11.9: same unfixed advisories, no fixed release exists.
    old, new = ("PyPI", "orjson", "3.11.8"), ("PyPI", "orjson", "3.11.9")
    results = {old: ["A", "C", "D"], new: ["A", "C", "D"]}
    report = delta.compare({"uv.lock": {old}}, {"uv.lock": {new}}, results)
    assert report["introduced"] == []
    assert report["existing"][0]["version"] == "3.11.9"


def test_adding_a_version_next_to_a_worse_one_still_blocks() -> None:
    # The worse version stays in the lockfile, so nothing was replaced.
    kept, added = ("npm", "example", "1.0.0"), ("npm", "example", "1.1.0")
    results = {kept: ["X", "Y"], added: ["X"]}
    report = delta.compare({"app": {kept}}, {"app": {kept, added}}, results)
    assert [item["version"] for item in report["introduced"]] == ["1.1.0"]


def test_splitting_one_version_into_two_lesser_ones_still_blocks() -> None:
    old = ("npm", "example", "1.0.0")
    first, second = ("npm", "example", "1.1.0"), ("npm", "example", "1.2.0")
    results = {old: ["X", "Y"], first: ["X"], second: ["Y"]}
    report = delta.compare({"app": {old}}, {"app": {first, second}}, results)
    assert sorted(item["version"] for item in report["introduced"]) == ["1.1.0", "1.2.0"]


def test_moving_to_a_version_with_any_new_advisory_still_blocks() -> None:
    old, new = ("PyPI", "orjson", "3.11.8"), ("PyPI", "orjson", "3.13.0")
    results = {old: ["A", "C", "D"], new: ["A", "B", "C", "D"]}
    report = delta.compare({"app": {old}}, {"app": {new}}, results)
    assert report["introduced"][0]["version"] == "3.13.0"
    swapped = {old: ["A", "C"], new: ["A", "D"]}
    assert delta.compare({"app": {old}}, {"app": {new}}, swapped)["introduced"]


def test_moving_vulnerable_dependency_to_another_product_is_new_risk() -> None:
    package = ("npm", "example", "1.0.0")
    report = delta.compare({"docs": {package}}, {"agent": {package}}, {package: ["CVE-1"]})
    assert report["introduced"][0]["lockfile"] == "agent"


def test_fixed_dependency_and_removed_dependency_do_not_block() -> None:
    old, new = ("npm", "example", "1.0.0"), ("npm", "example", "2.0.0")
    assert delta.compare({"app": {old}}, {"app": {new}}, {new: []})["introduced"] == []
    assert delta.compare({"app": {old}}, {"app": set()}, {})["introduced"] == []


def test_uv_registry_names_are_normalized_and_workspace_packages_excluded() -> None:
    content = b"""[[package]]
name = "Some_Package"
version = "1.2"
source = { registry = "https://pypi.org/simple" }
[[package]]
name = "phlo"
version = "0.14.0"
source = { editable = "." }
"""
    assert delta.parse_lock("uv.lock", content) == {("PyPI", "some-package", "1.2")}


def test_uv_git_sourced_packages_are_excluded() -> None:
    """Git-pinned deps have no PyPI version OSV can assess — excluded like
    workspace links, not a parse error."""
    content = b"""[[package]]
name = "observe-core"
version = "0.3.0"
source = { git = "https://github.com/phlohouse/phlo-observe.git?tag=observe-core%2Fv0.3.0#b478056dfadd5ff275d7fbaf7171f2319c52d48f" }
[[package]]
name = "some_package"
version = "1.0"
source = { registry = "https://pypi.org/simple" }
"""
    assert delta.parse_lock("uv.lock", content) == {("PyPI", "some-package", "1.0")}


def test_npm_nested_scopes_and_aliases_preserve_real_package_identity() -> None:
    content = json.dumps(
        {
            "lockfileVersion": 3,
            "packages": {
                "": {"name": "local-app", "version": "1.0.0"},
                "node_modules/a/node_modules/@scope/dep": {
                    "version": "2.0.0",
                    "resolved": "https://registry.npmjs.org/@scope/dep/-/dep-2.0.0.tgz",
                },
                "node_modules/alias": {
                    "name": "real-name",
                    "version": "1.0.0",
                    "resolved": "https://registry.npmjs.org/real-name/-/real-name-1.0.0.tgz",
                },
                "node_modules/local": {"link": True},
            },
        }
    ).encode()
    assert delta.parse_lock("package-lock.json", content) == {
        ("npm", "@scope/dep", "2.0.0"),
        ("npm", "real-name", "1.0.0"),
    }


def test_npm_workspace_metadata_is_excluded_but_its_dependencies_are_audited() -> None:
    content = json.dumps(
        {
            "lockfileVersion": 3,
            "packages": {
                "": {"workspaces": ["replacement"]},
                "replacement": {"name": "private-ui"},
                "node_modules/private-ui": {"link": True},
                "replacement/node_modules/example": {
                    "version": "2.3.4",
                    "resolved": "https://registry.npmjs.org/example/-/example-2.3.4.tgz",
                },
            },
        }
    ).encode()
    assert delta.parse_lock("package-lock.json", content) == {("npm", "example", "2.3.4")}


def test_all_current_product_locks_are_readable() -> None:
    root = Path(__file__).resolve().parents[2]
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root).decode().strip()
    assert len(delta.inventory(sha)) >= 15


@pytest.mark.parametrize("response", [{"results": []}, {"results": [{"next_page_token": "x"}]}])
def test_incomplete_scanner_response_is_not_clean(monkeypatch, response) -> None:
    import io

    monkeypatch.setattr(
        delta.urllib.request, "urlopen", lambda *a, **kw: io.BytesIO(json.dumps(response).encode())
    )
    with pytest.raises(ValueError):
        delta.query_osv([("npm", "example", "1.0.0")])


def test_bad_base_writes_unavailable_report_and_fails(tmp_path) -> None:
    root = Path(__file__).resolve().parents[2]
    output = tmp_path / "report.json"
    result = subprocess.run(
        [
            sys.executable,
            str(root / "scripts/dependency_delta.py"),
            "--base",
            "not-a-sha",
            "--head",
            "0" * 40,
            "--output",
            str(output),
        ],
        capture_output=True,
    )
    assert result.returncode == 2
    assert json.loads(output.read_text())["assessment"] == "unavailable"


@pytest.mark.parametrize(
    "source",
    ["git+https://github.com/example/dep.git", "file:../dep", "https://example.com/dep.tgz", ""],
)
def test_non_registry_npm_source_is_unavailable_even_with_a_normal_version(source):
    content = json.dumps(
        {
            "lockfileVersion": 3,
            "packages": {"node_modules/example": {"version": "1.0.0", "resolved": source}},
        }
    ).encode()
    with pytest.raises(ValueError, match="Unsupported npm source"):
        delta.parse_lock("package-lock.json", content)


def test_added_nested_lock_is_new_risk_and_deleted_lock_disappears():
    package = ("PyPI", "example", "1.0")
    report = delta.compare(
        {"uv.lock": {package}}, {"examples/nested/uv.lock": {package}}, {package: ["CVE-1"]}
    )
    assert report["introduced"][0]["lockfile"] == "examples/nested/uv.lock"
    assert not report["existing"]


def test_self_approved_waiver_window_and_invalid_records(tmp_path, monkeypatch):
    import io
    from datetime import datetime

    ledger = tmp_path / "ledger.json"
    record = {
        "lockfile": "uv.lock",
        "ecosystem": "PyPI",
        "name": "example",
        "version": "1.0",
        "advisory": "CVE-1",
        "severity": "high",
        "exploited": False,
        "owner": "maintainer-a",
        "rationale": "Fix is being validated",
        "first_seen": "2026-10-01T00:00:00+00:00",
        "expires": "2026-10-31T00:00:00+00:00",
    }
    finding = {key: record[key] for key in ("lockfile", "ecosystem", "name", "version")}
    finding["advisories"] = ["CVE-1"]
    now = datetime(2026, 10, 6, tzinfo=UTC)
    monkeypatch.setattr(
        delta.urllib.request,
        "urlopen",
        lambda *a, **kw: io.BytesIO(b'{"database_specific":{"severity":"HIGH"}}'),
    )
    ledger.write_text(json.dumps([record]))
    assert delta.assess_existing([finding], ledger, now) == []
    for changes in (
        {"severity": "unknown"},
        {"expires": "2026-10-05T00:00:00+00:00"},
        {"expires": "2026-11-01T00:00:00+00:00"},
        {"owner": "phlo-agent"},
        {"owner": ""},
        {"exploited": True},
        {"reviewed_by": "maintainer-b"},
    ):
        ledger.write_text(json.dumps([{**record, **changes}]))
        with pytest.raises(ValueError):
            delta.assess_existing([finding], ledger, now)
    ledger.write_text("[]")
    assert delta.assess_existing([finding], ledger, now) == [finding]
    ledger.write_text("[{}]")
    with pytest.raises(ValueError):
        delta.assess_existing([], ledger, now)


@pytest.mark.parametrize("mode, expected", [("delta", 0), ("queue", 1), ("release", 1)])
def test_full_modes_block_existing_debt(mode, expected, tmp_path, monkeypatch):
    package = ("npm", "example", "1.0.0")
    lockfile = "packages/phlo-observatory/src/phlo_observatory/package-lock.json"
    monkeypatch.setattr(delta, "inventory", lambda ref: {lockfile: {package}})
    monkeypatch.setattr(
        delta,
        "advisory_detail",
        lambda advisory: {
            "database_specific": {"severity": "HIGH"},
            "affected": [
                {
                    "package": {"ecosystem": "npm", "name": "example"},
                    "ranges": [{"events": [{"introduced": "0"}, {"fixed": "1.0.1"}]}],
                }
            ],
        },
    )
    monkeypatch.setattr(delta, "query_osv", lambda packages: {package: ["CVE-1"]})
    ledger = tmp_path / "ledger.json"
    ledger.write_text("[]")
    output = tmp_path / "assessment.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "dependency_delta",
            "--base",
            "a" * 40,
            "--head",
            "b" * 40,
            "--mode",
            mode,
            "--ledger",
            str(ledger),
            "--output",
            str(output),
        ],
    )
    assert delta.main() == expected
    report = json.loads(output.read_text())
    assert report["assessment"] == "complete"
    assert report["existing"] and not report["introduced"]


def test_tracked_nested_inventory_reads_revision_not_worktree(tmp_path, monkeypatch):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=tmp_path).decode().strip()

    git("init", "-q")
    lock = tmp_path / "examples/nested/uv.lock"
    lock.parent.mkdir(parents=True)
    lock.write_text(
        '[[package]]\nname="example"\nversion="1.0"\nsource={registry="https://pypi.org/simple"}\n'
    )
    git("add", ".")
    git("-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-qm", "fixture")
    sha = git("rev-parse", "HEAD")
    lock.write_text("invalid untrusted worktree content")
    monkeypatch.chdir(tmp_path)
    package = ("PyPI", "example", "1.0")
    inventory = delta.inventory(sha)
    assert inventory == {"examples/nested/uv.lock": {package}}
    assert delta.compare({}, inventory, {package: ["CVE-1"]})["introduced"]


def osv(severity: str | None, fixed: bool, name: str = "example") -> dict:
    events = [{"introduced": "0"}] + ([{"fixed": "2.0"}] if fixed else [])
    detail = {
        "affected": [
            {"package": {"ecosystem": "PyPI", "name": name}, "ranges": [{"events": events}]}
        ]
    }
    if severity:
        detail["database_specific"] = {"severity": severity}
    return detail


@pytest.mark.parametrize(
    "lockfile, severity, fixed, blocks",
    [
        ("uv.lock", "CRITICAL", True, True),
        ("uv.lock", "HIGH", True, True),
        ("uv.lock", None, True, True),
        ("uv.lock", "MODERATE", True, False),
        ("uv.lock", "HIGH", False, False),
        ("examples/lakehouses/customer360/uv.lock", "CRITICAL", True, False),
    ],
)
def test_release_blocks_only_fixable_severe_findings_in_shipped_locks(
    lockfile, severity, fixed, blocks
) -> None:
    finding = {
        "lockfile": lockfile,
        "ecosystem": "PyPI",
        "name": "Example",
        "version": "1.0",
        "advisories": ["GHSA-1"],
    }
    result = delta.release_blocking([finding], lambda _: osv(severity, fixed))
    assert bool(result) is blocks


def test_release_honours_an_active_waiver(tmp_path) -> None:
    from datetime import datetime

    finding = {
        "lockfile": "uv.lock",
        "ecosystem": "PyPI",
        "name": "example",
        "version": "1.0",
        "advisories": ["GHSA-1"],
    }
    ledger = tmp_path / "ledger.json"
    ledger.write_text(
        json.dumps(
            [
                {
                    **{key: finding[key] for key in ("lockfile", "ecosystem", "name", "version")},
                    "advisory": "GHSA-1",
                    "severity": "critical",
                    "exploited": False,
                    "owner": "iamgp",
                    "rationale": "Upstream fix breaks the Iceberg writer; pinned until 1.2",
                    "first_seen": "2026-11-18T00:00:00+00:00",
                    "expires": "2026-11-25T00:00:00+00:00",
                }
            ]
        )
    )

    def detail(_):
        return osv("CRITICAL", True)

    shipped = delta.release_blocking([finding], detail)
    assert shipped
    now = datetime(2026, 11, 20, tzinfo=UTC)
    assert delta.assess_existing(shipped, ledger, now, detail) == []
    later = datetime(2026, 11, 26, tzinfo=UTC)
    with pytest.raises(ValueError, match="Expired"):
        delta.assess_existing(shipped, ledger, later, detail)


def test_release_rates_an_unrated_advisory_through_its_ghsa_alias() -> None:
    finding = {
        "lockfile": "uv.lock",
        "ecosystem": "PyPI",
        "name": "example",
        "version": "1.0",
        "advisories": ["PYSEC-1"],
    }
    details = {"PYSEC-1": {**osv(None, True), "aliases": ["CVE-1", "GHSA-low"]}}
    details["GHSA-low"] = osv("LOW", True)
    assert delta.release_blocking([finding], details.__getitem__) == []
    details["GHSA-low"] = osv("HIGH", True)
    assert delta.release_blocking([finding], details.__getitem__)[0]["severity"] == "high"


def test_a_waiver_on_an_unrated_advisory_is_checked_against_its_ghsa_rating(tmp_path) -> None:
    from datetime import datetime

    finding = {
        "lockfile": "uv.lock",
        "ecosystem": "PyPI",
        "name": "example",
        "version": "1.0",
        "advisories": ["PYSEC-1"],
    }
    details = {
        "PYSEC-1": {**osv(None, True), "aliases": ["GHSA-1"]},
        "GHSA-1": osv("HIGH", True),
    }
    ledger = tmp_path / "ledger.json"
    record = {
        **{key: finding[key] for key in ("lockfile", "ecosystem", "name", "version")},
        "advisory": "PYSEC-1",
        "severity": "high",
        "exploited": False,
        "owner": "iamgp",
        "rationale": "No compatible fix yet; the vulnerable path is not reachable",
        "first_seen": "2026-11-18T00:00:00+00:00",
        "expires": "2026-12-01T00:00:00+00:00",
    }
    ledger.write_text(json.dumps([record]))
    shipped = delta.release_blocking([finding], details.__getitem__)
    now = datetime(2026, 11, 20, tzinfo=UTC)
    assert delta.assess_existing(shipped, ledger, now, details.__getitem__) == []
    ledger.write_text(json.dumps([{**record, "severity": "moderate"}]))
    with pytest.raises(ValueError, match="Unconfirmed severity"):
        delta.assess_existing(shipped, ledger, now, details.__getitem__)


def test_an_unpublished_ghsa_alias_leaves_the_advisory_unrated() -> None:
    finding = {
        "lockfile": "uv.lock",
        "ecosystem": "PyPI",
        "name": "example",
        "version": "1.0",
        "advisories": ["PYSEC-1"],
    }
    details = {"PYSEC-1": {**osv(None, True), "aliases": ["GHSA-unpublished"]}}

    def detail(advisory: str) -> dict:
        if advisory not in details:
            raise delta.AdvisoryNotPublished(advisory)
        return details[advisory]

    # Unrated and fixable still blocks a release.
    assert delta.release_blocking([finding], detail)[0]["severity"] == "unknown"
    # With no fix there is nothing to block on, and the alias is never read.
    details["PYSEC-1"] = {**osv(None, False), "aliases": ["GHSA-unpublished"]}
    assert delta.release_blocking([finding], detail) == []


def test_queue_reports_unfixed_existing_advisories_as_notices() -> None:
    finding = {
        "lockfile": "uv.lock",
        "ecosystem": "PyPI",
        "name": "example",
        "version": "1.0",
        "advisories": ["GHSA-fixed", "GHSA-unfixed"],
    }
    details = {"GHSA-fixed": osv("HIGH", True), "GHSA-unfixed": osv("HIGH", False)}
    fixable, unfixed = delta.split_unfixed([finding], details.__getitem__)
    assert [item["advisories"] for item in fixable] == [["GHSA-fixed"]]
    assert [item["advisories"] for item in unfixed] == [["GHSA-unfixed"]]


def test_a_fix_for_an_older_range_or_a_git_commit_does_not_make_a_finding_fixable() -> None:
    """orjson PYSEC-2026-4406: 3.8.x was fixed, 3.10.6 to 3.13.0 (latest) has no fix."""
    detail = {
        "affected": [
            {
                "package": {"ecosystem": "PyPI", "name": "orjson"},
                "ranges": [
                    {"type": "GIT", "events": [{"introduced": "abc"}, {"fixed": "def"}]},
                    {
                        "type": "ECOSYSTEM",
                        "events": [
                            {"introduced": "3.8.4"},
                            {"fixed": "3.8.10"},
                            {"introduced": "3.10.6"},
                            {"last_affected": "3.13.0"},
                        ],
                    },
                ],
            }
        ]
    }
    assert not delta.advisory_fixable(detail, "PyPI", "orjson", "3.11.8")
    assert not delta.advisory_fixable(detail, "PyPI", "orjson", "3.13.0")
    assert delta.advisory_fixable(detail, "PyPI", "orjson", "3.8.5")
    # An open-ended range has no fix either.
    detail["affected"][0]["ranges"][1]["events"] = [{"introduced": "0"}]
    assert not delta.advisory_fixable(detail, "PyPI", "orjson", "3.11.8")
