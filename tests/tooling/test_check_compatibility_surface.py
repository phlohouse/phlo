"""The stability-policy check: covered surfaces change only with a recorded entry."""

from __future__ import annotations

import copy
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest
from packaging.version import Version

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "check_compatibility_surface", ROOT / "scripts/check_compatibility_surface.py"
)
assert _spec is not None and _spec.loader is not None
checker = importlib.util.module_from_spec(_spec)
sys.modules["check_compatibility_surface"] = checker
_spec.loader.exec_module(checker)


def _option(name: str, flag: str, **overrides: Any) -> dict[str, Any]:
    return {
        "default": None,
        "envvar": None,
        "is_flag": False,
        "kind": "option",
        "multiple": False,
        "name": name,
        "nargs": 1,
        "options": [flag],
        "required": False,
        "secondary_options": [],
        "type": "text",
        **overrides,
    }


def _surface() -> dict[str, Any]:
    return {
        "cli": [
            {"command": "phlo run", "package": "phlo", "parameters": [_option("env", "--env")]},
            {"command": "phlo old", "package": "phlo", "parameters": []},
        ],
        "http": ["GET /api/v1/things", "GET /health"],
        "python_api": ["ingest", "publish"],
        "entry_points": {"phlo.plugins.services": ["phlo-x: x = phlo_x:X"]},
        "hook_events": {"envelope_version": "1.0", "types": ["IngestionEvent"]},
        "schemas": {"configuration": "1", "database": "5"},
        "plugin_api": "1.0",
    }


def _run(
    new: dict[str, Any],
    entries: list[dict[str, Any]] | None = None,
    *,
    current: str = "0.20.0",
    baseline: str = "0.20.0",
    http: set[str] | None = None,
    cli: set[str] | None = None,
) -> list[str]:
    return checker.check(
        baseline=_surface(),
        surface=new,
        register={"schema_version": 1, "entries": entries or []},
        current_version=Version(current),
        baseline_version=Version(baseline),
        http_routes=http if http is not None else set(new["http"]),
        cli_commands=cli if cli is not None else {c["command"] for c in new["cli"]},
    )


def _removed(surface: str, subject: str, removed_in: str = "0.21.0", **extra: Any) -> dict:
    return {
        "surface": surface,
        "subject": subject,
        "change": "removed",
        "deprecated_in": "0.20.0",
        "removed_in": removed_in,
        "replacement": None,
        "decision": "test",
        **extra,
    }


def test_additions_need_no_entry() -> None:
    new = _surface()
    new["cli"].append({"command": "phlo new", "package": "phlo", "parameters": []})
    new["cli"][0]["parameters"].append(_option("fast", "--fast"))
    new["http"].append("POST /api/v1/things")
    new["python_api"].append("observe")
    new["cli"][0]["parameters"][0]["secondary_options"] = ["--no-env"]
    assert _run(new) == []


def test_a_new_choice_needs_no_entry_but_a_dropped_one_does() -> None:
    baseline = _surface()
    baseline["cli"][0]["parameters"][0]["choices"] = ["dev", "prod"]
    grown = copy.deepcopy(baseline)
    grown["cli"][0]["parameters"][0]["choices"] = ["dev", "prod", "staging"]
    shrunk = copy.deepcopy(baseline)
    shrunk["cli"][0]["parameters"][0]["choices"] = ["dev"]

    def run(new: dict[str, Any]) -> list[str]:
        return checker.check(
            baseline=baseline,
            surface=new,
            register={"schema_version": 1, "entries": []},
            current_version=Version("0.20.0"),
            baseline_version=Version("0.20.0"),
            http_routes=set(new["http"]),
            cli_commands={c["command"] for c in new["cli"]},
        )

    assert run(grown) == []
    [error] = run(shrunk)
    assert "cli 'phlo run --env' was changed" in error


@pytest.mark.parametrize(
    ("mutate", "expected"),
    [
        (lambda s: s["cli"].pop(), "cli 'phlo old' was removed"),
        (lambda s: s["cli"][0]["parameters"].clear(), "cli 'phlo run --env' was removed"),
        (
            lambda s: s["cli"][0]["parameters"][0].update(default="prod"),
            "cli 'phlo run --env' was changed",
        ),
        (
            lambda s: s["cli"][0]["parameters"].append(_option("x", "--x", required=True)),
            "cli 'phlo run --x' was changed",
        ),
        (lambda s: s["http"].remove("GET /api/v1/things"), "'GET /api/v1/things' was removed"),
        (lambda s: s["python_api"].remove("publish"), "python 'phlo.publish' was removed"),
        (lambda s: s["entry_points"].update({"phlo.plugins.services": []}), "phlo-x: x"),
        (lambda s: s["hook_events"].update(types=[]), "IngestionEvent"),
        (lambda s: s["schemas"].update(database="6"), "schema 'database' was changed"),
        (lambda s: s.update(plugin_api="2.0"), "plugin_api 'version' was changed"),
    ],
)
def test_an_unrecorded_break_fails(mutate: Any, expected: str) -> None:
    new = copy.deepcopy(_surface())
    mutate(new)
    errors = _run(new)
    assert len(errors) == 1 and expected in errors[0]


def test_a_plugin_api_minor_bump_is_compatible() -> None:
    new = _surface()
    new["plugin_api"] = "1.1"
    assert _run(new) == []


def test_a_recorded_removal_after_a_deprecation_release_passes() -> None:
    new = _surface()
    new["cli"].pop()
    assert _run(new, [_removed("cli", "phlo old")]) == []


def test_a_removal_needs_a_prior_deprecation_release() -> None:
    new = _surface()
    new["cli"].pop()
    errors = _run(new, [_removed("cli", "phlo old", deprecated_in="0.21.0")])
    assert errors and "deprecation must ship in a release before" in errors[0]


def test_a_pre_1_0_exception_may_skip_the_deprecation() -> None:
    new = _surface()
    new["cli"].pop()
    entry = _removed("cli", "phlo old", without_deprecation=True)
    del entry["deprecated_in"]
    assert _run(new, [entry]) == []


def test_from_1_0_removals_wait_for_a_major_and_never_skip_deprecation() -> None:
    new = _surface()
    new["cli"].pop()
    minor = _run(
        new,
        [_removed("cli", "phlo old", "1.3.0", deprecated_in="1.2.0")],
        baseline="1.2.0",
        current="1.2.0",
    )
    assert any("major release" in error for error in minor)
    skip = _removed("cli", "phlo old", "2.0.0", without_deprecation=True)
    assert any(
        "deprecated first" in e for e in _run(new, [skip], baseline="1.2.0", current="1.2.0")
    )
    major = _removed("cli", "phlo old", "2.0.0", deprecated_in="1.2.0")
    assert _run(new, [major], baseline="1.2.0", current="1.2.0") == []


def test_a_deprecation_whose_removal_release_arrived_fails() -> None:
    entry = {
        "surface": "http",
        "subject": "/api/legacy",
        "change": "deprecated",
        "deprecated_in": "0.20.0",
        "removed_in": "0.21.0",
        "replacement": "/api/v1/legacy",
        "decision": "test",
    }
    http = {"GET /api/legacy/x"}
    assert _run(_surface(), [entry], current="0.20.0", http=http) == []
    errors = _run(_surface(), [entry], current="0.21.0", http=http)
    assert errors and "due for removal in 0.21.0" in errors[0]


@pytest.mark.parametrize(
    ("project", "baseline", "expected"),
    [
        ("0.19.0", "0.19.0", "0.20.0"),  # main between releases: judged as the next minor
        ("0.20.0", "0.19.0", "0.20.0"),  # the release pull request's bumped version
        ("0.19.1", "0.19.0", "0.19.1"),  # a patch release pull request
        ("1.2.0", "1.2.0", "1.3.0"),
    ],
)
def test_the_tree_is_judged_as_the_release_it_will_ship_as(
    project: str, baseline: str, expected: str
) -> None:
    assert checker.release_version(Version(project), Version(baseline)) == Version(expected)


def test_a_removal_due_next_release_fails_on_main_before_the_version_bump() -> None:
    """Main still says 0.19.0, but a deprecation due in 0.20.0 must fail there already."""
    entry = {
        "surface": "http",
        "subject": "/api/legacy",
        "change": "deprecated",
        "deprecated_in": "0.19.0",
        "removed_in": "0.20.0",
        "replacement": "/api/v1/legacy",
        "decision": "test",
    }
    current = checker.release_version(Version("0.19.0"), Version("0.19.0"))
    errors = _run(
        _surface(), [entry], current=str(current), baseline="0.19.0", http={"GET /api/legacy/x"}
    )
    assert errors and "due for removal in 0.20.0 (next release is 0.20.0)" in errors[0]


def test_register_entries_must_match_what_exists() -> None:
    removed = _removed("cli", "phlo run")
    assert any("recorded as removed but exists" in e for e in _run(_surface(), [removed]))
    gone = {**_removed("http", "/api/legacy"), "change": "deprecated"}
    assert any("is gone" in e for e in _run(_surface(), [gone], http=set()))


def test_the_repository_register_is_valid() -> None:
    register = json.loads((ROOT / checker.REGISTER).read_text(encoding="utf-8"))
    project_version = Version("0.0.0")
    errors = [
        e for entry in register["entries"] for e in checker._entry_errors(entry, project_version)
    ]
    assert errors == []
