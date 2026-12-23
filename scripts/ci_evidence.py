#!/usr/bin/env python3
"""Record full queue validation and reuse only authenticated exact-SHA evidence."""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import os
import re
import subprocess
import tempfile
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import container_security
import dependency_delta
import github_api as github
import select_ci
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ".github/workflows/pr.yml"
SCHEMA = "phlo.merge-validation/v1"
AGGREGATE = "pr / required"
# Most PRs leave these to the merge queue, which runs them unless the PR run it
# reuses passed every group.
ISOLATED_PREFIX = "ci / python / package tests ("


def policy_digest(root: Path = ROOT) -> str:
    """Bind the evidence to the checked-in validation implementation and policy."""
    paths = (
        subprocess.check_output(
            ["git", "ls-files", "-z", ".github", "scripts", "security", "pyproject.toml"], cwd=root
        )
        .decode()
        .strip("\0")
        .split("\0")
    )
    digest = hashlib.sha256()
    for path in sorted(paths):
        digest.update(path.encode() + b"\0" + (root / path).read_bytes() + b"\0")
    return digest.hexdigest()


def expected_jobs(root: Path = ROOT) -> set[str]:
    """Expand the full workflow graph, including every configured matrix entry."""
    groups = select_ci.select(set(), root)["groups"]
    targets = container_security.affected_images({"pyproject.toml"}, root)["include"]

    def expand(path: str, prefix: str = "") -> set[str]:
        jobs = yaml.safe_load((root / path).read_text())["jobs"]
        names = set()
        for key, job in jobs.items():
            name = prefix + job.get("name", key)
            if "uses" in job:
                names.update(expand(job["uses"].removeprefix("./"), name + " / "))
                continue
            matrix = job.get("strategy", {}).get("matrix", {})
            if not matrix:
                names.add(name)
                continue
            if "include" in matrix:
                if matrix["include"] != "${{ fromJSON(inputs.selection).groups }}":
                    raise ValueError("Unknown dynamic matrix; cannot prove full coverage")
                entries = groups
            else:
                keys = list(matrix)
                values = [targets if key == "target" else matrix[key] for key in keys]
                if any(not isinstance(value, list) for value in values):
                    raise ValueError("Unknown dynamic matrix; cannot prove full coverage")
                entries = [dict(zip(keys, row, strict=True)) for row in itertools.product(*values)]
            for entry in entries:

                def substitute(match: re.Match, values: dict = entry) -> str:
                    value = values
                    for part in match[1].split("."):
                        value = value[part]
                    return str(value)

                names.add(re.sub(r"\$\{\{ matrix\.([\w.-]+) \}\}", substitute, name))
        return names

    return expand(WORKFLOW)


def queue_only_jobs(expected: set[str]) -> set[str]:
    """The isolated package tests, which the queue runs itself unless the PR did."""
    isolated = {name for name in expected if name.startswith(ISOLATED_PREFIX)}
    if not isolated:
        raise ValueError("No isolated package tests are configured")
    return isolated


def validate_producer(run: dict, workflow: dict, sha: str) -> None:
    """A selected PR, different workflow, repository or SHA is never reusable."""
    if (
        not re.fullmatch(r"[0-9a-f]{40}", sha)
        or run.get("head_sha") != sha
        or run.get("repository", {}).get("full_name") != github.REPOSITORY
        or run.get("head_repository", {}).get("full_name") != github.REPOSITORY
        or run.get("workflow_id") != workflow.get("id")
        or workflow.get("path") != WORKFLOW
        or run.get("path", "").split("@")[0] != WORKFLOW
        or run.get("event") != "merge_group"
        or not run.get("head_branch", "").startswith(
            ("gh-readonly-queue/main/", "gh-readonly-queue/beta/")
        )
    ):
        raise ValueError("Not allowlisted exact-SHA full merge-queue evidence")


def successful_jobs(jobs: list[dict], expected: set[str], sha: str) -> dict[str, str]:
    """Reject incomplete matrices and skipped, cancelled or failed required jobs."""
    matching = [job for job in jobs if job["name"] in expected]
    if len(matching) != len(expected) or {job["name"] for job in matching} != expected:
        raise ValueError("Missing or duplicate required matrix entry")
    if any(
        job.get("status") != "completed"
        or job.get("conclusion") != "success"
        or job.get("head_sha") != sha
        for job in matching
    ):
        raise ValueError("Required job did not complete successfully at the exact SHA")
    return {job["name"]: "success" for job in matching}


def passed(jobs: list[dict], expected: set[str], sha: str) -> bool:
    """Whether every expected job succeeded; a PR may rightly have skipped them."""
    try:
        successful_jobs(jobs, expected, sha)
    except ValueError:
        return False
    return True


def validate_manifest(
    manifest: dict,
    run: dict,
    jobs: list[dict],
    expected: set[str],
    digest: str,
    *,
    now: datetime | None = None,
) -> None:
    """Cross-check claims against live run-attempt metadata and current policy."""
    if (
        manifest.get("schema") != SCHEMA
        or manifest.get("repository") != github.REPOSITORY
        or manifest.get("sha") != run["head_sha"]
        or manifest.get("run_id") != run["id"]
        or manifest.get("run_attempt") != run["run_attempt"]
        or manifest.get("profile") != "full"
        or manifest.get("policy_digest") != digest
        or set(manifest.get("expected_jobs", [])) != expected
        or run.get("status") != "completed"
        or run.get("conclusion") != "success"
    ):
        raise ValueError("Stale, selected, unsuccessful or inconsistent validation manifest")
    started = datetime.fromisoformat(run["run_started_at"])
    age = (now or datetime.now(UTC)) - started
    if not timedelta(0) <= age <= timedelta(hours=24):
        raise ValueError("Queue security assessment is older than 24 hours")
    live = successful_jobs(jobs, expected, run["head_sha"])
    if manifest.get("jobs") != {name: result for name, result in live.items() if name != AGGREGATE}:
        raise ValueError("Manifest conclusions differ from GitHub job evidence")


def run_jobs(run: dict) -> list[dict]:
    return github.pages(
        f"repos/{github.REPOSITORY}/actions/runs/{run['id']}/attempts/{run['run_attempt']}/jobs",
        "jobs",
    )


def settled_jobs(
    run: dict,
    expected: set[str],
    *,
    reads: int = 12,
    delay: float = 10.0,
    sleep: Callable[[float], object] = time.sleep,
) -> list[dict]:
    """Re-read the job list until every expected job has settled.

    The run job list lags a lane's own completion by tens of seconds, so the
    aggregate can observe a finished required job as ``in_progress``. The last
    read is returned as observed; ``successful_jobs`` still rejects anything
    that has not completed.
    """
    jobs = run_jobs(run)
    for _ in range(reads - 1):
        pending = sorted(
            job["name"]
            for job in jobs
            if job["name"] in expected and job.get("status") != "completed"
        )
        if not pending:
            break
        print(f"Waiting for GitHub to settle {len(pending)} required job(s): {pending}")
        sleep(delay)
        jobs = run_jobs(run)
    return jobs


def assessment_record(run: dict, destination: Path) -> dict:
    """Bind the successful assessment to the entire revision-bound dependency inventory."""
    artifact = github.download_artifact(run, "dependency-delta", destination)
    payload = (artifact / "dependency-delta.json").read_bytes()
    report = json.loads(payload)
    inventory = {
        path: [list(package) for package in sorted(packages)]
        for path, packages in dependency_delta.inventory(run["head_sha"]).items()
    }
    if (
        report.get("assessment") != "complete"
        or report.get("head") != run["head_sha"]
        or report.get("mode") not in {"queue", "delta"}
        or report.get("inventory") != inventory
        or report.get("introduced") != []
        or (report.get("mode") == "queue" and report.get("unaccepted") != [])
    ):
        raise ValueError("Queue assessment is incomplete, blocked or covers a different inventory")
    return {
        "artifact": "dependency-delta",
        "sha256": hashlib.sha256(payload).hexdigest(),
        "inventory": inventory,
    }


def emit(output: Path) -> None:
    """Run inside the required aggregate, after all full-queue lanes succeed."""
    workflow = github.api(f"repos/{github.REPOSITORY}/actions/workflows/pr.yml")
    run = github.api(f"repos/{github.REPOSITORY}/actions/runs/{os.environ['GITHUB_RUN_ID']}")
    validate_producer(run, workflow, os.environ["GITHUB_SHA"])
    if run["run_attempt"] != int(os.environ["GITHUB_RUN_ATTEMPT"]):
        raise ValueError("Producer attempt changed")
    expected = expected_jobs()
    jobs = settled_jobs(run, expected - {AGGREGATE})
    conclusions = successful_jobs(jobs, expected - {AGGREGATE}, run["head_sha"])
    durations = {
        job["name"]: (
            datetime.fromisoformat(job["completed_at"]) - datetime.fromisoformat(job["started_at"])
        ).total_seconds()
        for job in jobs
        if job.get("completed_at") and job.get("started_at")
    }
    manifest = {
        "schema": SCHEMA,
        "repository": github.REPOSITORY,
        "sha": run["head_sha"],
        "workflow": WORKFLOW,
        "run_id": run["id"],
        "run_attempt": run["run_attempt"],
        "profile": "full",
        "policy_digest": policy_digest(),
        "expected_jobs": sorted(expected),
        "jobs": conclusions,
        "job_seconds": durations,
        "created_at": run["created_at"],
        "started_at": run["run_started_at"],
    }
    with tempfile.TemporaryDirectory() as temporary:
        manifest["dependency_assessment"] = assessment_record(run, Path(temporary))
    output.write_text(json.dumps(manifest, indent=2) + "\n")


def reuse(sha: str, output: Path) -> None:
    """Missing or invalid evidence means full validation, never a green shortcut."""
    decision = {"reused": False, "sha": sha}
    try:
        workflow = github.api(f"repos/{github.REPOSITORY}/actions/workflows/pr.yml")
        runs = github.pages(
            f"repos/{github.REPOSITORY}/actions/workflows/{workflow['id']}/runs?head_sha={sha}",
            "workflow_runs",
        )
        queue = [run for run in runs if run.get("event") == "merge_group"]
        if not queue:
            raise ValueError("No merge-queue evidence; run the full fallback")
        run = github.api(
            f"repos/{github.REPOSITORY}/actions/runs/{max(queue, key=lambda r: r['id'])['id']}"
        )
        validate_producer(run, workflow, sha)
        if run.get("status") != "completed" or run.get("conclusion") != "success":
            raise ValueError("Latest queue evidence is not complete and successful")
        with tempfile.TemporaryDirectory() as temporary:
            if reused_queue_entry(run, Path(temporary)):
                pull_run = reused_pull_run(run, workflow, sha, Path(temporary))
                decision.update(tested_by=pull_run)
            else:
                name = f"merge-validation-{sha}-{run['id']}-{run['run_attempt']}"
                artifact = github.download_artifact(run, name, Path(temporary))
                manifest = json.loads((artifact / "merge-validation.json").read_text())
                validate_manifest(manifest, run, run_jobs(run), expected_jobs(), policy_digest())
                if manifest.get("dependency_assessment") != assessment_record(run, Path(temporary)):
                    raise ValueError("Dependency evidence differs from the queue manifest")
        decision.update(reused=True, run_id=run["id"], run_attempt=run["run_attempt"])
    except (ValueError, KeyError, TypeError, OSError, subprocess.CalledProcessError) as error:
        decision["reason"] = str(error)
    output.write_text(json.dumps(decision, indent=2) + "\n")
    print(json.dumps(decision))
    if "GITHUB_OUTPUT" in os.environ:
        with Path(os.environ["GITHUB_OUTPUT"]).open("a") as stream:
            stream.write(f"reused={str(decision['reused']).lower()}\n")


TREE_ARTIFACT = "validated-tree"
QUEUE_BRANCH = re.compile(r"^gh-readonly-queue/(?:main|beta)/pr-(\d+)-[0-9a-f]{40}$")


def validate_tested_run(run: dict, workflow: dict, *, now: datetime | None = None) -> None:
    """Only a completed, successful, same-repository PR run of this workflow counts."""
    started = datetime.fromisoformat(run["run_started_at"])
    age = (now or datetime.now(UTC)) - started
    if (
        not re.fullmatch(r"[0-9a-f]{40}", run.get("head_sha", ""))
        or run.get("event") != "pull_request"
        or run.get("repository", {}).get("full_name") != github.REPOSITORY
        or run.get("head_repository", {}).get("full_name") != github.REPOSITORY
        or run.get("workflow_id") != workflow.get("id")
        or workflow.get("path") != WORKFLOW
        or run.get("path", "").split("@")[0] != WORKFLOW
        or run.get("status") != "completed"
        or run.get("conclusion") != "success"
        or not timedelta(0) <= age <= timedelta(hours=24)
    ):
        raise ValueError("Not a fresh, successful, same-repository PR validation run")


def merged_tree(base: str, head: str) -> str:
    """The tree a clean merge of ``head`` onto ``base`` produces; a conflict refuses."""
    subprocess.run(
        ["git", "fetch", "--no-tags", "--quiet", "--filter=blob:none", "origin", base, head],
        check=True,
        cwd=ROOT,
    )
    return (
        subprocess.check_output(["git", "merge-tree", "--write-tree", base, head], cwd=ROOT)
        .decode()
        .split("\n", 1)[0]
        .strip()
    )


def tree_reuse(output: Path, *, now: datetime | None = None) -> None:
    """Reuse a PR run that proved all but the queue's own jobs on these exact bytes.

    The merge queue tests the PR squashed onto the queue base. When the PR's own
    validation ran the full job set on a byte-identical tree, rerunning it proves
    nothing new. Anything unproven means the full queue run, never a shortcut.
    """
    tree = subprocess.check_output(["git", "rev-parse", "HEAD^{tree}"], cwd=ROOT).decode().strip()
    decision: dict[str, object] = {"reused": False, "tree": tree}
    try:
        event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
        group = event["merge_group"]
        match = QUEUE_BRANCH.fullmatch(group["head_ref"].removeprefix("refs/heads/"))
        if not match or group["head_sha"] != os.environ["GITHUB_SHA"]:
            raise ValueError("Not a merge-queue entry for one pull request")
        number = int(match[1])
        pull = github.api(f"repos/{github.REPOSITORY}/pulls/{number}")
        head = pull["head"]["sha"]
        if pull["head"]["repo"]["full_name"] != github.REPOSITORY:
            raise ValueError("Fork pull requests always get the full queue run")
        workflow = github.api(f"repos/{github.REPOSITORY}/actions/workflows/pr.yml")
        runs = github.pages(
            f"repos/{github.REPOSITORY}/actions/workflows/{workflow['id']}/runs"
            f"?head_sha={head}&event=pull_request",
            "workflow_runs",
        )
        if not runs:
            raise ValueError("No PR validation run for the queued head")
        run = github.api(
            f"repos/{github.REPOSITORY}/actions/runs/{max(runs, key=lambda r: r['id'])['id']}"
        )
        validate_tested_run(run, workflow, now=now)
        if merged_tree(group["base_sha"], head) != tree:
            raise ValueError("The queued commit is not the PR head merged onto the queue base")
        with tempfile.TemporaryDirectory() as temporary:
            artifact = github.download_artifact(run, TREE_ARTIFACT, Path(temporary))
            record = json.loads((artifact / "validated-tree.json").read_text())
        if record != {"tree": tree, "head": head, "run_id": run["id"]}:
            raise ValueError("The PR run tested a different tree")
        expected = expected_jobs()
        isolated = queue_only_jobs(expected)
        expected -= isolated
        jobs = settled_jobs(run, expected)
        successful_jobs(jobs, expected, head)
        decision.update(
            reused=True,
            package_tests=passed(jobs, isolated, head),
            pull_request=number,
            head=head,
            run_id=run["id"],
            run_attempt=run["run_attempt"],
        )
    except (ValueError, KeyError, TypeError, OSError, subprocess.CalledProcessError) as error:
        decision["reason"] = str(error)
    output.write_text(json.dumps(decision, indent=2) + "\n")
    print(json.dumps(decision))
    if "GITHUB_OUTPUT" in os.environ:
        with Path(os.environ["GITHUB_OUTPUT"]).open("a") as stream:
            stream.write(f"reused={str(decision['reused']).lower()}\n")
            package_tests = decision.get("package_tests") is True
            stream.write(f"package_tests={str(package_tests).lower()}\n")


def reused_queue_entry(run: dict, destination: Path) -> dict | None:
    """The queue run's own reuse decision, when it reused a PR run."""
    name = f"tree-reuse-{run['head_sha']}"
    artifacts = github.pages(
        f"repos/{github.REPOSITORY}/actions/runs/{run['id']}/artifacts", "artifacts"
    )
    if not any(item.get("name") == name for item in artifacts):
        return None
    folder = github.download_artifact(run, name, destination)
    decision = json.loads((folder / "tree-reuse.json").read_text())
    return decision if decision.get("reused") is True else None


def reused_pull_run(queue: dict, workflow: dict, sha: str, destination: Path) -> int:
    """Main reuses a queue entry that reused a PR run only after re-proving that run.

    The queue run itself must be complete and green (dependency risk and container
    policy ran there against the queue base) and the PR run it named must still
    be the fresh, complete, green run of the identical tree. The isolated package
    tests must have passed in the run that the decision says ran them.
    """
    decision = reused_queue_entry(queue, destination / "queue")
    if decision is None:
        raise ValueError("The queue entry did not reuse a PR run")
    tree = (
        subprocess.check_output(["git", "rev-parse", f"{sha}^{{tree}}"], cwd=ROOT).decode().strip()
    )
    if decision.get("tree") != tree:
        raise ValueError("The queue reuse decision names a different tree")
    run = github.api(f"repos/{github.REPOSITORY}/actions/runs/{int(decision['run_id'])}")
    validate_tested_run(run, workflow)
    if run["head_sha"] != decision.get("head"):
        raise ValueError("The reused PR run tested a different head")
    record_dir = github.download_artifact(run, TREE_ARTIFACT, destination / "pull")
    record = json.loads((record_dir / "validated-tree.json").read_text())
    if record != {"tree": tree, "head": run["head_sha"], "run_id": run["id"]}:
        raise ValueError("The PR run tested a different tree")
    expected = expected_jobs()
    isolated = queue_only_jobs(expected)
    if decision.get("package_tests") is True:
        successful_jobs(run_jobs(run), expected, run["head_sha"])
    else:
        successful_jobs(run_jobs(run), expected - isolated, run["head_sha"])
        successful_jobs(run_jobs(queue), isolated, sha)
    assessment_record(queue, destination / "assessment")
    return run["id"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("emit", "reuse", "tree-reuse"))
    parser.add_argument("--sha", default=os.environ.get("GITHUB_SHA"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "emit":
        emit(args.output)
    elif args.command == "tree-reuse":
        tree_reuse(args.output)
    else:
        reuse(args.sha, args.output)


if __name__ == "__main__":
    main()
