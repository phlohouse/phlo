"""Fail when a covered public surface changes without a recorded deprecation.

Compares the generated compatibility surface
(``docs/reference/generated/compatibility-surface.json``) with the same file
at the last release tag, and checks every removal or incompatible change
against ``registry/compatibility/register.json``. Additions are always
allowed. The rules are the stability policy's (ADR 0100):

- A removed or incompatibly changed command, option, route, public name,
  entry point, hook event type or schema version needs a register entry.
- A removal was deprecated in an earlier release, unless it is a recorded
  pre-1.0 exception (``without_deprecation``).
- From 1.0.0, removals and incompatible changes ship only in a major release.
- A deprecation whose removal release has been reached fails until the name is
  removed, so a removal release cannot pass silently. Between releases the
  project version still names the last release, so the check judges the tree
  as the next minor release (``release_version``): an overdue removal fails
  every pull request into main, not only the release pull request that bumps
  the version.

Run ``python scripts/check_compatibility_surface.py`` after
``make docs-reference-generate``. The baseline is the newest ``v*`` tag
reachable from HEAD, or ``--baseline-ref``.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from packaging.version import Version

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

ROOT = Path(__file__).resolve().parents[1]
SURFACE = "docs/reference/generated/compatibility-surface.json"
HTTP_INVENTORY = "docs/reference/generated/http-api.json"
CLI_INVENTORY = "docs/reference/generated/cli.json"
REGISTER = "registry/compatibility/register.json"
CHANGES = frozenset({"deprecated", "removed", "changed"})
SURFACES = frozenset({"cli", "http", "python", "entry_point", "hook_event", "schema", "plugin_api"})
# Lists that only grow compatibly: a new flag alias or a new allowed value
# breaks no existing command line. Dropping an entry is still a change.
_ADDITIVE_LIST_KEYS = ("options", "secondary_options", "choices")


@dataclass(frozen=True)
class Break:
    """One removal or incompatible change between the baseline and HEAD."""

    surface: str
    subject: str
    change: str  # "removed" or "changed"

    def __str__(self) -> str:
        return f"{self.surface} {self.subject!r} was {self.change}"


def _parameter_subject(command: str, parameter: Mapping[str, Any]) -> str:
    options = parameter.get("options") or []
    label = options[0] if options else f"<{parameter['name']}>"
    return f"{command} {label}"


def _matching_parameter(
    parameter: Mapping[str, Any], candidates: list[dict[str, Any]]
) -> dict[str, Any] | None:
    """Match an option by its flags (two options may share a destination), else by name."""
    flags = set(parameter.get("options") or [])
    for candidate in candidates:
        if flags and flags & set(candidate.get("options") or []):
            return candidate
    if flags:
        return None
    return next((c for c in candidates if c["name"] == parameter["name"]), None)


def _parameter_changed(old: Mapping[str, Any], new: Mapping[str, Any]) -> bool:
    for key in set(old) | set(new):
        if key == "name":  # the Python destination, not part of the command line
            continue
        before, after = old.get(key), new.get(key)
        if before == after:
            continue
        if key in _ADDITIVE_LIST_KEYS and set(before or []) <= set(after or []):
            continue
        if key == "required" and before and not after:
            continue
        if key == "envvar" and before is None:
            continue
        return True
    return False


def _cli_breaks(old: list[dict[str, Any]], new: list[dict[str, Any]]) -> Iterable[Break]:
    current = {command["command"]: command for command in new}
    for command in old:
        name = command["command"]
        if name not in current:
            yield Break("cli", name, "removed")
            continue
        for parameter in command["parameters"]:
            subject = _parameter_subject(name, parameter)
            replacement = _matching_parameter(parameter, current[name]["parameters"])
            if replacement is None:
                yield Break("cli", subject, "removed")
            elif _parameter_changed(parameter, replacement):
                yield Break("cli", subject, "changed")
        added_required = [
            p
            for p in current[name]["parameters"]
            if p.get("required") and p["name"] not in {q["name"] for q in command["parameters"]}
        ]
        for parameter in added_required:
            yield Break("cli", _parameter_subject(name, parameter), "changed")


def _entry_points(surface: Mapping[str, Any]) -> set[str]:
    return {
        f"{group} {item.split(' = ', 1)[0]}"
        for group, items in surface["entry_points"].items()
        for item in items
    }


def breaks(old: Mapping[str, Any], new: Mapping[str, Any]) -> list[Break]:
    """Return every removal or incompatible change from ``old`` to ``new``."""
    found = list(_cli_breaks(old["cli"], new["cli"]))
    found += [
        Break("http", route, "removed") for route in sorted(set(old["http"]) - set(new["http"]))
    ]
    found += [
        Break("python", f"phlo.{name}", "removed")
        for name in sorted(set(old["python_api"]) - set(new["python_api"]))
    ]
    found += [
        Break("entry_point", item, "removed")
        for item in sorted(_entry_points(old) - _entry_points(new))
    ]
    old_hooks, new_hooks = old["hook_events"], new["hook_events"]
    found += [
        Break("hook_event", name, "removed")
        for name in sorted(set(old_hooks["types"]) - set(new_hooks["types"]))
    ]
    if old_hooks["envelope_version"] != new_hooks["envelope_version"]:
        found.append(Break("hook_event", "envelope_version", "changed"))
    for name, version in old["schemas"].items():
        if new["schemas"].get(name) != version:
            found.append(Break("schema", name, "changed"))
    old_api, new_api = old.get("plugin_api"), new.get("plugin_api")
    if old_api is not None and Version(new_api).major != Version(old_api).major:
        found.append(Break("plugin_api", "version", "changed"))
    return found


def _covers(entry: Mapping[str, Any], item: Break) -> bool:
    if entry["surface"] != item.surface:
        return False
    subject, target = entry["subject"], item.subject
    if target == subject or target.startswith((subject + " ", subject + "/")):
        return True
    # An HTTP entry may name a path for every method: "/api/v1/x" covers "GET /api/v1/x".
    method_free = target.split(" ", 1)[-1]
    return item.surface == "http" and (
        method_free == subject or method_free.startswith(subject + "/")
    )


def _release(entry: Mapping[str, Any]) -> Version:
    key = {"deprecated": "removed_in", "removed": "removed_in", "changed": "changed_in"}
    return Version(entry[key[entry["change"]]])


def _entry_errors(entry: Mapping[str, Any], current: Version) -> list[str]:
    label = f"{entry.get('surface')} {entry.get('subject')!r}"
    errors: list[str] = []
    if entry.get("surface") not in SURFACES or entry.get("change") not in CHANGES:
        return [f"{label}: unknown surface or change kind"]
    if not entry.get("decision") or "replacement" not in entry:
        errors.append(f"{label}: an entry names its replacement (or null) and its decision")
    release = _release(entry)
    exception = bool(entry.get("without_deprecation"))
    if exception and release >= Version("1.0.0"):
        errors.append(f"{label}: from 1.0.0 every removal or change is deprecated first")
    if release >= Version("1.0.0") and (release.minor, release.micro) != (0, 0):
        errors.append(f"{label}: from 1.0.0 removals and changes ship in a major release")
    if entry["change"] in {"deprecated", "removed"} and not exception:
        deprecated_in = entry.get("deprecated_in")
        if deprecated_in is None or Version(deprecated_in) >= release:
            errors.append(f"{label}: the deprecation must ship in a release before {release}")
    if entry["change"] == "deprecated" and current >= release:
        errors.append(
            f"{label}: due for removal in {release} (next release is {current}); remove it, "
            "or move its removal release with a recorded decision"
        )
    return errors


def _still_present(entry: Mapping[str, Any], http: set[str], cli: set[str]) -> bool | None:
    subject = entry["subject"]
    if entry["surface"] == "http":
        return any(
            route.split(" ", 1)[1] == subject
            or route.split(" ", 1)[1].startswith(subject + "/")
            or route == subject
            for route in http
        )
    if entry["surface"] == "cli" and not subject.split()[-1].startswith(("-", "<")):
        return subject in cli
    return None


def check(
    *,
    baseline: Mapping[str, Any],
    surface: Mapping[str, Any],
    register: Mapping[str, Any],
    current_version: Version,
    baseline_version: Version,
    http_routes: set[str],
    cli_commands: set[str],
) -> list[str]:
    """Return every policy violation; an empty list passes."""
    entries = register["entries"]
    errors = [error for entry in entries for error in _entry_errors(entry, current_version)]
    if errors:
        return errors
    for item in breaks(baseline, surface):
        covering = [e for e in entries if e["change"] != "deprecated" and _covers(e, item)]
        if not covering:
            errors.append(
                f"{item} since {baseline_version} with no entry in {REGISTER}. Restore it, "
                "or deprecate it first and record the removal (stability policy)."
            )
            continue
        entry = covering[0]
        if _release(entry) <= baseline_version:
            errors.append(f"{item}: its entry names {_release(entry)}, already released")
        if baseline_version >= Version("1.0.0") and _release(entry).major == baseline_version.major:
            errors.append(
                f"{item}: a {baseline_version.major}.x release cannot remove or change it"
            )
    for entry in entries:
        present = _still_present(entry, http_routes, cli_commands)
        if entry["change"] == "removed" and present:
            errors.append(
                f"{entry['surface']} {entry['subject']!r} is recorded as removed but exists"
            )
        if entry["change"] == "deprecated" and present is False:
            errors.append(
                f"{entry['surface']} {entry['subject']!r} is gone; record it as removed instead"
            )
    return errors


def release_version(project: Version, baseline: Version) -> Version:
    """Return the release this tree will ship as.

    The release pull request bumps the project version past the last tag, so a
    bumped version is used as it is. Otherwise main still carries the last
    release's version and the next release is at least its next minor, which
    is what the release tooling cuts for a ``feat`` commit. Judging the tree as
    that release makes a deprecation due in it fail on ordinary pull requests
    and in the merge queue, before the release pull request goes red.
    """
    if project > baseline:
        return project
    return Version(f"{baseline.major}.{baseline.minor + 1}.0")


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout


def _baseline_ref(explicit: str | None) -> str:
    if explicit:
        return explicit
    try:
        return _git("describe", "--tags", "--match", "v[0-9]*", "--abbrev=0", "HEAD").strip()
    except subprocess.CalledProcessError as exc:
        raise SystemExit(
            "No release tag is reachable from HEAD. Fetch tags (git fetch --tags) or pass "
            "--baseline-ref v<release>."
        ) from exc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--baseline-ref", help="release tag to compare with (default: newest)")
    args = parser.parse_args(argv)
    ref = _baseline_ref(args.baseline_ref)
    try:
        baseline = json.loads(_git("show", f"{ref}:{SURFACE}"))
    except subprocess.CalledProcessError as exc:
        raise SystemExit(f"{ref} has no {SURFACE}; pass a later --baseline-ref") from exc
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    http = json.loads((ROOT / HTTP_INVENTORY).read_text(encoding="utf-8"))
    cli = json.loads((ROOT / CLI_INVENTORY).read_text(encoding="utf-8"))
    baseline_version = Version(ref.removeprefix("v"))
    errors = check(
        baseline=baseline,
        surface=json.loads((ROOT / SURFACE).read_text(encoding="utf-8")),
        register=json.loads((ROOT / REGISTER).read_text(encoding="utf-8")),
        current_version=release_version(Version(project["project"]["version"]), baseline_version),
        baseline_version=baseline_version,
        http_routes={f"{e['method']} {e['path']}" for e in http["endpoints"]},
        cli_commands={command["command"] for command in cli["commands"]},
    )
    for error in errors:
        print(f"compatibility surface: {error}", file=sys.stderr)
    if not errors:
        print(f"compatibility surface: no unrecorded break since {ref}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
