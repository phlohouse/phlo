#!/usr/bin/env python3
"""Hand authenticated daily scanner findings to the existing issue-based agent intake."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import tempfile
from pathlib import Path
from time import monotonic, sleep

import github_api as github

PRODUCER = "security / dependency assessment"
SECURITY_WORKFLOW = ".github/workflows/security.yml"
# GitHub can list a run before it lists the job that run just finished, so poll.
PRODUCER_WAIT_SECONDS = 120
PRODUCER_POLL_SECONDS = 5


TITLE_PREFIX = "security(deps): "
UNAVAILABLE = f"{TITLE_PREFIX}dependency assessment unavailable"
# Text above this marker is the maintainers'; the scan rewrites everything below it.
MARKER = "<!-- phlo-dependency-scan -->"
INTRO = (
    "Phlo agent owns advisory triage, compatibility analysis and coordination with "
    "Renovate. Maintainers own escalation if automation is unavailable. "
    "An agent cannot approve an exception or replace the scanner verdict.\n\n"
    "The daily scan keeps this issue current and closes it once no lock carries an "
    "affected version."
)


def requests(report: dict, run_url: str) -> dict[str, str]:
    """One request per vulnerable package, across all its versions, advisories and locks."""
    if report.get("assessment") != "complete":
        return {
            UNAVAILABLE: "Repository maintainers own restoring the independent scanner and manually "
            "triaging dependency risk until intake is available. No clean verdict exists.\n\n"
            f"Independent assessment: {run_url}"
        }
    grouped: dict[str, dict[str, tuple[set[str], set[str]]]] = {}
    for finding in report["introduced"] + report["existing"]:
        title = f"{TITLE_PREFIX}{finding['ecosystem']}/{finding['name']}"
        advisories, paths = grouped.setdefault(title, {}).setdefault(
            finding["version"], (set(), set())
        )
        advisories.update(finding["advisories"])
        paths.add(finding["lockfile"])
    return {title: _body(versions, run_url) for title, versions in grouped.items()}


def _body(versions: dict[str, tuple[set[str], set[str]]], run_url: str) -> str:
    lines = [MARKER, INTRO, "", f"Independent assessment: {run_url}"]
    for version in sorted(versions):
        advisories, paths = versions[version]
        lines += ["", f"Version {version}: {', '.join(sorted(advisories))}", ""]
        lines += [f"- `{path}`" for path in sorted(paths)]
    return "\n".join(lines)


def _facts(body: str) -> tuple[set[tuple[str, str]], set[str]]:
    """The (version, advisory) pairs and consumer locks a request names, ignoring run links."""
    findings = {
        (version, advisory.strip())
        for version, line in re.findall(r"^Version (\S+): (.+)$", body, re.M)
        for advisory in line.split(",")
    }
    return findings, _consumer_paths(body)


def _gh(*args: str) -> str:
    result = subprocess.run(["gh", *args], check=True, capture_output=True, text=True)
    return result.stdout or ""


def publish(report: dict, run: dict) -> None:
    """Keep one issue (or advisory PR note) per vulnerable package; close what the scan clears."""
    issues = [
        issue
        for issue in github.pages(
            f"repos/{github.REPOSITORY}/issues?state=open&labels=security", ""
        )
        if "pull_request" not in issue
    ]
    pulls = github.pages(f"repos/{github.REPOSITORY}/pulls?state=open", "")
    requested = requests(report, run["html_url"])
    owners: dict[str, str] = {}
    for title, body in requested.items():
        matching = _matching_pull(title, body, pulls)
        if matching:
            owners[title] = f"#{matching['number']}"
            comments = github.pages(
                f"repos/{github.REPOSITORY}/issues/{matching['number']}/comments", ""
            )
            recorded = [c.get("body") or "" for c in comments if title in (c.get("body") or "")]
            advisories, paths = _facts(body)
            known = [_facts(text) for text in recorded]
            if not any(advisories <= a and paths <= p for a, p in known):
                _gh(
                    "pr",
                    "comment",
                    str(matching["number"]),
                    "--repo",
                    github.REPOSITORY,
                    "--body",
                    f"{title}\n\n{body}",
                )
            continue
        existing = next((issue for issue in issues if issue.get("title") == title), None)
        if existing:
            owners[title] = f"#{existing['number']}"
            old = existing.get("body") or ""
            if _facts(old) != _facts(body):
                notes = old.split(MARKER)[0] if MARKER in old else ""
                _gh(
                    "issue",
                    "edit",
                    str(existing["number"]),
                    "--repo",
                    github.REPOSITORY,
                    "--body",
                    notes + body,
                )
            continue
        created = _gh(
            "issue",
            "create",
            "--repo",
            github.REPOSITORY,
            "--title",
            title,
            "--body",
            body,
            "--label",
            "security",
            "--label",
            "dependencies",
        )
        # gh prints the new issue's URL; fall back to naming it by title.
        number = re.search(r"/issues/(\d+)\s*$", created)
        owners[title] = f"#{number.group(1)}" if number else f"the `{title}` issue"
    if report.get("assessment") == "complete":
        _close_cleared(issues, requested, owners, run["html_url"])


def _close_cleared(
    issues: list[dict], requested: dict[str, str], owners: dict[str, str], run_url: str
) -> None:
    """Close scan issues that a complete scan no longer backs, including per-advisory ones."""
    for issue in issues:
        title = issue.get("title") or ""
        if not title.startswith(TITLE_PREFIX) or title in requested:
            continue
        if not {"security", "dependencies"} <= _labels(issue) and title != UNAVAILABLE:
            continue
        legacy = re.fullmatch(r"security\(deps\): \S+ in ([^/\s]+/\S+) \S+", title)
        owner = owners.get(f"{TITLE_PREFIX}{legacy.group(1)}") if legacy else None
        if owner:
            reason, text = (
                "not planned",
                f"Superseded by {owner}, which tracks every advisory for this package.",
            )
        else:
            reason, text = "completed", f"The daily scan no longer finds this: {run_url}"
        _gh(
            "issue",
            "close",
            str(issue["number"]),
            "--repo",
            github.REPOSITORY,
            "--reason",
            reason,
            "--comment",
            text,
        )


def _labels(issue: dict) -> set[str]:
    return {
        label if isinstance(label, str) else label.get("name", "")
        for label in issue.get("labels", [])
    }


def _consumer_paths(body: str) -> set[str]:
    return set(re.findall(r"^- `([^`]+)`$", body, re.M))


def _matching_pull(title: str, body: str, pulls: list[dict]) -> dict | None:
    """An ordinary version bump is not proof that a PR addresses this package's advisories."""
    finding = re.fullmatch(r"security\(deps\): ([^/\s]+)/(\S+)", title)
    if not finding:
        return None
    ecosystem, package = finding.groups()
    # Include ecosystem-qualified names, but do not match another scoped package.
    package_pattern = rf"(?<![\w@./-])(?:{re.escape(ecosystem)}/)?{re.escape(package)}(?![\w./-])"
    advisories = sorted({advisory for _version, advisory in _facts(body)[0]})
    for pull in pulls:
        text = f"{pull.get('title', '')}\n{pull.get('body') or ''}"
        if not re.search(package_pattern, text):
            continue
        if any(re.search(rf"(?<![\w-]){re.escape(a)}(?![\w-])", text) for a in advisories):
            return pull
    return None


def handoff(run_id: int, attempt: int, sha: str) -> None:
    """Bind the notification to its exact producer attempt before reading data."""
    run = github.api(f"repos/{github.REPOSITORY}/actions/runs/{run_id}/attempts/{attempt}")
    workflow = github.api(f"repos/{github.REPOSITORY}/actions/workflows/security.yml")
    repository = github.api(f"repos/{github.REPOSITORY}")
    rejected = _allowlist_failures(run, workflow, repository, run_id, attempt, sha)
    if rejected:
        raise _refusal("; ".join(rejected))
    _await_producer(run_id, attempt, sha)
    with tempfile.TemporaryDirectory() as directory:
        try:
            artifact = github.download_artifact(
                run, f"dependency-assessment-{run_id}-{attempt}", Path(directory)
            )
            report = json.loads((artifact / "dependency-assessment.json").read_text())
        except (OSError, ValueError, subprocess.CalledProcessError):
            report = {"assessment": "unavailable"}
    if isinstance(report, dict) and "head" in report and report["head"] != sha:
        raise ValueError("Assessment names a different inspected SHA")
    if not valid_report(report, sha):
        report = {"assessment": "unavailable"}
    publish(report, run)


def _refusal(reason: str) -> ValueError:
    """Refuse intake, naming the predicate and the values it observed."""
    return ValueError(
        "Only an allowlisted daily scan with one completed dependency producer may "
        f"open remediation issues: {reason}"
    )


def _allowlist_failures(
    run: dict, workflow: dict, repository: dict, run_id: int, attempt: int, sha: str
) -> list[str]:
    """Name every allowlist predicate that failed and the value that failed it."""
    facts = [
        ("event", run.get("event"), "schedule"),
        ("head_branch", run.get("head_branch"), "main"),
        ("default_branch", repository.get("default_branch"), "main"),
        ("run_id", run.get("id"), run_id),
        ("run_attempt", run.get("run_attempt"), attempt),
        ("head_sha", run.get("head_sha"), sha),
        ("repository.full_name", run.get("repository", {}).get("full_name"), github.REPOSITORY),
        (
            "head_repository.full_name",
            run.get("head_repository", {}).get("full_name"),
            github.REPOSITORY,
        ),
        ("workflow_id", run.get("workflow_id"), workflow.get("id")),
        ("workflow.path", workflow.get("path"), SECURITY_WORKFLOW),
        ("run.path", run.get("path", "").split("@")[0], SECURITY_WORKFLOW),
    ]
    failures = [
        f"{name}={observed!r} (expected {expected!r})"
        for name, observed, expected in facts
        if observed != expected
    ]
    if attempt < 1:
        failures.append(f"run_attempt={attempt!r} (expected at least 1)")
    # GitHub calls a run queued while its next jobs wait for a runner.
    # _await_producer checks that the scan itself has completed.
    if run.get("status") not in {"queued", "in_progress", "completed"}:
        failures.append(
            f"status={run.get('status')!r} (expected 'queued', 'in_progress' or 'completed')"
        )
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        failures.append(f"head_sha={sha!r} (expected a full lowercase commit SHA)")
    return failures


def _await_producer(run_id: int, attempt: int, sha: str) -> None:
    """Wait out list lag, but judge a completed job's immutable identity immediately."""
    deadline = monotonic() + PRODUCER_WAIT_SECONDS
    while True:
        jobs = github.pages(
            f"repos/{github.REPOSITORY}/actions/runs/{run_id}/attempts/{attempt}/jobs", "jobs"
        )
        producers = [job for job in jobs if job.get("name") == PRODUCER]
        completed = [job for job in producers if job.get("status") == "completed"]
        if completed:
            if len(completed) > 1:
                raise _refusal(
                    f"{len(completed)} completed producers: {_producer_states(completed)}"
                )
            producer = completed[0]
            if (
                producer.get("run_id") != run_id
                or producer.get("run_attempt") != attempt
                or producer.get("head_sha") != sha
            ):
                raise _refusal(_producer_states(completed))
            return
        if monotonic() >= deadline:
            raise _refusal(
                f"no producer completed within {PRODUCER_WAIT_SECONDS}s: {_producer_states(producers)}"
            )
        sleep(PRODUCER_POLL_SECONDS)


def _producer_states(producers: list[dict]) -> str:
    """Report the producer states observed, so a refusal is diagnosable."""
    if not producers:
        return f"no job named {PRODUCER!r}"
    return ", ".join(
        f"status={job.get('status')!r} run_id={job.get('run_id')!r} "
        f"run_attempt={job.get('run_attempt')!r} head_sha={job.get('head_sha')!r}"
        for job in producers
    )


def valid_report(report: object, sha: str) -> bool:
    """Validate the complete dependency_delta queue report, not a clean-looking fragment."""
    if not isinstance(report, dict) or report.get("assessment") != "complete":
        return False
    if report.get("head") != sha or report.get("base") != sha or report.get("mode") != "queue":
        return False
    if not isinstance(report.get("inventory"), dict):
        return False
    for category in ("introduced", "existing", "unaccepted"):
        if not isinstance(report.get(category), list):
            return False
        for finding in report[category]:
            if not isinstance(finding, dict):
                return False
            if any(
                not isinstance(finding.get(key), str) or not finding[key].strip()
                for key in ("lockfile", "ecosystem", "name", "version")
            ):
                return False
            advisories = finding.get("advisories")
            if not isinstance(advisories, list) or not advisories:
                return False
            if any(not isinstance(item, str) or not item.strip() for item in advisories):
                return False
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True, type=int)
    parser.add_argument("--run-attempt", required=True, type=int)
    parser.add_argument("--sha", required=True)
    args = parser.parse_args()
    handoff(args.run_id, args.run_attempt, args.sha)


if __name__ == "__main__":
    main()
