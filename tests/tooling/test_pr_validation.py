"""Pre-merge gates must cover every lane and cannot accept skipped work."""

import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("ci_shard", ROOT / "scripts/ci_shard.py")
assert SPEC and SPEC.loader
SHARD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SHARD)


def workflow(name):
    return yaml.safe_load((ROOT / ".github/workflows" / name).read_text())


@pytest.mark.parametrize("base,expected", [("0" * 40, "b" * 40), ("a" * 40, "a" * 40)])
def test_security_base_handles_branch_creation_without_changing_real_bases(
    tmp_path, base, expected
):
    steps = workflow("pr.yml")["jobs"]["introduced"]["steps"]
    step = next(step for step in steps if step.get("id") == "base")
    output = tmp_path / "output"
    head = "b" * 40
    subprocess.run(
        ["bash", "-e", "-c", step["run"]],
        env=dict(os.environ, BASE_SHA=base, HEAD_SHA=head, GITHUB_OUTPUT=str(output)),
        check=True,
    )
    outputs = dict(line.split("=", 1) for line in output.read_text().splitlines())
    assert outputs["sha"] == expected
    consumers = [
        step
        for step in steps
        if step.get("env", {}).get("BASE_SHA") == "${{ steps.base.outputs.sha }}"
    ]
    assert len(consumers) == 2


def test_one_pr_orchestrator_and_no_candidate_duplication() -> None:
    pr = workflow("pr.yml")
    assert set(pr.get("on") or pr[True]) == {"pull_request", "merge_group", "workflow_call"}
    assert pr["jobs"]["required"]["needs"] == [
        "changes",
        "introduced",
        "ci",
        "integration",
        "containers",
    ]
    for name in (
        "ci.yml",
        "integration.yml",
        "security.yml",
        "container-security.yml",
        "release-candidate.yml",
        "mutation.yml",
    ):
        definition = workflow(name)
        assert not {"pull_request", "merge_group"} & set(definition.get("on") or definition[True])
    assert not (ROOT / ".github/workflows/dependency-validation.yml").exists()


@pytest.mark.parametrize("bad_result", ["failure", "cancelled", "skipped", "", "success"])
def test_required_gate_executes_fail_closed(bad_result) -> None:
    step = workflow("pr.yml")["jobs"]["required"]["steps"][0]
    for lane in (
        "CHANGES",
        "INTRODUCED",
        "CI",
        "CONTAINERS",
        "INTEGRATION",
    ):
        env = dict(os.environ, **dict.fromkeys(step["env"], "success"))
        env["INTEGRATION_SELECTED"] = "true"
        env[lane] = bad_result
        result = subprocess.run(["bash", "-c", step["run"]], env=env, capture_output=True)
        assert (result.returncode == 0) == (bad_result == "success")
    env["INTEGRATION_SELECTED"] = "false"
    for result, passes in (("skipped", True), ("success", False)):
        env["INTEGRATION"] = result
        gate = subprocess.run(["bash", "-c", step["run"]], env=env, capture_output=True)
        assert (gate.returncode == 0) == passes


@pytest.mark.parametrize("result", ["success", "failure", "cancelled", "skipped", ""])
def test_selected_integration_changes_require_the_complete_integration_result(result) -> None:
    """When integration is selected, the required gate enforces its result fail-closed."""
    step = workflow("pr.yml")["jobs"]["required"]["steps"][0]
    assert step["env"]["INTEGRATION"] == "${{ needs.integration.result }}"
    env = dict(os.environ, **dict.fromkeys(step["env"], "success"))
    env.update(
        INTEGRATION=result,
        INTEGRATION_SELECTED="true",
        DOCS="skipped",
        DOCS_SELECTED="false",
    )
    actual = subprocess.run(["bash", "-c", step["run"]], env=env, capture_output=True)
    assert (actual.returncode == 0) == (result == "success")


@pytest.mark.parametrize(
    "body",
    [
        "",
        "import pytest\npytest.skip('local', allow_module_level=True)",
        "def test_skip():\n import pytest\n pytest.skip('unavailable')",
        "def test_fail():\n assert False",
        "import pytest\n@pytest.mark.xfail\ndef test_xfail():\n assert False",
        "def test_pass():\n assert True\ndef test_skip():\n import pytest\n pytest.skip('local')",
        "def test_ok():\n assert True",
    ],
)
def test_required_suite_executes_and_rejects_skips(tmp_path, body) -> None:
    path = tmp_path / "test_contract.py"
    path.write_text(body)

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-p",
            "scripts.ci_required",
            str(path),
            f"--junitxml={tmp_path / 'result.xml'}",
            "-o",
            "addopts=",
        ],
        cwd=ROOT,
        capture_output=True,
    )
    assert (result.returncode == 0) == ("test_ok" in body), result.stdout
    assert (tmp_path / "result.xml").exists()


def test_merge_queue_executes_full_selection(tmp_path) -> None:
    step = _select_step(workflow("pr.yml")["jobs"]["changes"])
    output = tmp_path / "output"
    summary = tmp_path / "summary"
    env = dict(
        os.environ,
        REUSED="false",
        EVENT_NAME="merge_group",
        GITHUB_OUTPUT=str(output),
        GITHUB_STEP_SUMMARY=str(summary),
    )
    subprocess.run(["bash", "-c", step["run"]], cwd=ROOT, env=env, check=True)
    values = dict(line.split("=", 1) for line in output.read_text().splitlines())
    selection = json.loads(values["selection"])
    assert "phlo-api" in selection["packages"]
    assert all(
        selection[lane] for lane in ("python", "frontend", "integration", "docs", "mutation")
    )
    assert summary.read_text().strip()


@pytest.mark.parametrize("missing", [None, "BASE_SHA", "HEAD_SHA"])
def test_pr_selection_fetches_exact_endpoints_from_a_shallow_merge(tmp_path, missing) -> None:
    """An older event base must not be replaced by the merge's newer first parent."""
    source = tmp_path / "source"
    source.mkdir()

    def git(*args, cwd=source):
        return subprocess.check_output(["git", *args], cwd=cwd, text=True).strip()

    def commit(message):
        git("add", ".")
        git("-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-qm", message)
        return git("rev-parse", "HEAD")

    git("init", "-qb", "main")
    for name, contents in {
        "scripts/select_ci.py": (ROOT / "scripts/select_ci.py").read_text(),
        ".github/ci-package-groups.json": json.dumps({"platform": "phlo-traefik"}),
        "packages/phlo-traefik/pyproject.toml": '[project]\nname="phlo-traefik"\n',
        "packages/phlo-traefik/src/plugin.py": '"""Original implementation."""\n',
        "README.md": "Original documentation\n",
    }.items():
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents)
    base = commit("event base")
    git("checkout", "-qb", "pull-head")
    (source / "README.md").write_text("Updated documentation\n")
    head = commit("docs-only PR")
    git("checkout", "-q", "main")
    (source / "packages/phlo-traefik/src/plugin.py").write_text(
        '"""Implementation added after the PR event."""\n'
    )
    later_base = commit("base advances before GitHub creates the merge")
    git(
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.com",
        "merge",
        "--no-ff",
        "-qm",
        "test merge",
        "pull-head",
    )
    merge = git("rev-parse", "HEAD")
    assert git("rev-parse", "HEAD^") == later_base != base
    expected = json.loads(
        subprocess.check_output(
            [sys.executable, "scripts/select_ci.py", "--base", base, "--head", head],
            cwd=source,
            text=True,
        )
    )
    assert expected["docs"] is True and expected["python"] is False

    checkout = tmp_path / "checkout"
    git("clone", "-q", "--depth=1", source.as_uri(), str(checkout))
    assert git("rev-list", "--count", "HEAD", cwd=checkout) == "1"
    for sha in (base, head):
        assert (
            subprocess.run(
                ["git", "cat-file", "-e", f"{sha}^{{commit}}"], cwd=checkout, capture_output=True
            ).returncode
            != 0
        )
    job = workflow("pr.yml")["jobs"]["changes"]
    assert job["steps"][0]["with"] == {
        "persist-credentials": False,
        "fetch-depth": "${{ github.event_name == 'merge_group' && '0' || '1' }}",
        "filter": "blob:none",
    }
    step = _select_step(job)
    output = tmp_path / "output"
    env = dict(
        os.environ,
        REUSED="false",
        RUNNER_TEMP=str(tmp_path),
        GITHUB_RUN_ID="4242",
        EVENT_NAME="pull_request",
        BASE_SHA=base,
        HEAD_SHA=head,
        GITHUB_OUTPUT=str(output),
        GITHUB_STEP_SUMMARY=str(tmp_path / "summary"),
        GIT_TERMINAL_PROMPT="0",
    )
    if missing:
        env[missing] = "f" * 40
    actual = subprocess.run(
        ["bash", "-c", step["run"]], cwd=checkout, env=env, capture_output=True, text=True
    )
    assert git("rev-parse", "HEAD", cwd=checkout) == merge
    assert git("rev-parse", "--is-shallow-repository", cwd=checkout) == "true"
    if missing:
        assert actual.returncode != 0
        assert not output.exists()
    else:
        assert actual.returncode == 0, actual.stderr
        values = dict(line.split("=", 1) for line in output.read_text().splitlines())
        assert json.loads(values["selection"]) == expected
        # The run records the exact merge tree it tests, for the queue to match.
        assert json.loads((tmp_path / "validated-tree.json").read_text()) == {
            "tree": git("rev-parse", "HEAD^{tree}", cwd=checkout),
            "head": head,
            "run_id": 4242,
        }


def test_commit_identity_check_reads_only_what_the_pull_request_adds(tmp_path) -> None:
    """A tool's commit that main already has is not the pull request's; its own commits are."""
    source = tmp_path / "source"
    checkout = tmp_path / "checkout"
    (source / "scripts").mkdir(parents=True)
    script = "scripts/check_commit_identity.py"
    (source / script).write_text((ROOT / script).read_text())

    def git(*args, name="Ada", cwd=source):
        identity = ("-c", f"user.name={name}", "-c", "user.email=ada@example.com")
        return subprocess.check_output(["git", *identity, *args], cwd=cwd, text=True).strip()

    def commit(message, name="Ada"):
        git("commit", "-q", "--allow-empty", "-m", message, name=name)
        return git("rev-parse", "HEAD")

    git("init", "-qb", "main")
    git("add", ".")
    commit("start")
    git("branch", "pull")
    commit("on main already", name="Cursor Agent")
    git("checkout", "-q", "pull")
    commit("a person's change")
    git("merge", "-q", "--no-ff", "-m", "Merge main", "main")
    clean = git("rev-parse", "HEAD")
    credited = commit("a tool's change", name="Cursor Agent")
    git("clone", "-q", source.as_uri(), str(checkout))

    steps = workflow("pr.yml")["jobs"]["introduced"]["steps"]
    step = next(step for step in steps if script in step.get("run", ""))
    assert step["env"]["BASE"] == (
        "${{ github.event.pull_request.base.ref || github.event.merge_group.base_sha }}"
    )

    def check(head):
        return subprocess.run(
            ["bash", "-c", step["run"]],
            cwd=checkout,
            env=dict(os.environ, BASE="main", HEAD_SHA=head, GITHUB_EVENT_NAME="pull_request"),
            capture_output=True,
            text=True,
        )

    passed, refused = check(clean), check(credited)
    assert passed.returncode == 0, passed.stdout + passed.stderr
    assert refused.returncode == 1
    assert credited[:10] in refused.stdout


def test_local_skip_remains_successful_without_required_plugin(tmp_path) -> None:
    path = tmp_path / "test_local.py"
    path.write_text("def test_local():\n import pytest\n pytest.skip('intentional local skip')")
    result = subprocess.run(
        [sys.executable, "-m", "pytest", str(path), "-o", "addopts="], cwd=ROOT, capture_output=True
    )
    assert result.returncode == 0, result.stdout


# The conditions that may skip a job inside the reusable PR lanes. A skipped job
# does not fail its workflow, so every other reason to skip would be a hole.
SELECTED = {
    ("ci.yml", "python-tests"): "fromJSON(inputs.selection).python",
    ("ci.yml", "frontend"): "fromJSON(inputs.selection).frontend",
}


@pytest.mark.parametrize("name", ["ci.yml", "integration.yml"])
def test_reusable_lanes_fail_when_any_job_fails(name) -> None:
    """The caller gates on the workflow's own result, so no job may hide its outcome."""
    definition = workflow(name)
    for job_id, job in definition["jobs"].items():
        assert not job.get("continue-on-error"), job_id
        assert job.get("if") == SELECTED.get((name, job_id)), job_id
    if name == "ci.yml":
        inputs = (definition.get("on") or definition[True])["workflow_call"]["inputs"]
        assert inputs["selection"]["required"] is True


def test_the_pr_gate_waits_for_at_most_four_runners_in_a_row() -> None:
    """Each link in a chain of jobs waits for a runner again when GitHub is busy."""

    def depth(name, key, below) -> int:
        jobs = workflow(name)["jobs"]
        job = jobs[key]
        needs = job.get("needs", [])
        start = max(
            (depth(name, need, below) for need in ([needs] if isinstance(needs, str) else needs)),
            default=below,
        )
        if "uses" in job:
            called = Path(job["uses"]).name
            return max(depth(called, child, start) for child in workflow(called)["jobs"])
        return start + 1

    assert depth("pr.yml", "required", 0) <= 3


def test_independent_jobs_preserve_named_checks_and_single_setup():
    jobs = workflow("ci.yml")["jobs"]
    quality = jobs["python-quality"]
    for job in (quality, jobs["frontend"]):
        assert sum("actions/checkout@" in step.get("uses", "") for step in job["steps"]) == 1
        assert not any(step.get("continue-on-error") for step in job["steps"])
    for name, checks in {
        "frontend": {
            "Run tests, and smoke the built Node app against the controlled authenticated API",
        },
    }.items():
        assert checks <= {step.get("name") for step in jobs[name]["steps"]}
        assert "needs" not in jobs[name]
        assert jobs[name]["timeout-minutes"] == 15
    assert jobs["frontend"]["name"] == "behaviour / JavaScript"
    quality_names = {step.get("name") for step in quality["steps"]}
    assert {
        "Check private-key hook with a non-allow-listed fixture",
        "Run remaining file hooks",
        "Audit workflow hardening",
        "Lint with ruff",
        "Lint with ast-grep",
        "Type check with ty",
    } <= quality_names
    # This job runs on every pull request, also one that only changes documentation.
    assert "if" not in quality
    docs = next(step for step in quality["steps"] if "Markdown links" in step.get("name", ""))
    assert "if" not in docs
    for check in (
        "check_markdown_links.py",
        "scripts.docs_diagrams --check",
        "check_adr_index.py",
        "check_vocabulary.py",
    ):
        assert check in docs["run"]
    assert "pre-commit" not in jobs and "node-apps" not in jobs
    assert "plugin" not in workflow("pr.yml")["jobs"]


@pytest.mark.parametrize("chrome_available", [False, True])
def test_browser_setup_uses_runner_chrome_without_installing_browser_or_os(
    tmp_path, chrome_available
):
    binary = tmp_path / "bin"
    binary.mkdir()
    (binary / "bash").symlink_to("/bin/bash")
    calls = tmp_path / "calls"
    # Only these executables exist on PATH. An apt or browser install would fail.
    npm = binary / "npm"
    npm.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{calls}"\n')
    npm.chmod(0o755)
    chrome = binary / "google-chrome"
    if chrome_available:
        chrome.write_text('#!/bin/sh\ntest "$1" = --version\n')
        chrome.chmod(0o755)
    output = tmp_path / "env"
    actual = subprocess.run(
        ["/bin/bash", ROOT / "scripts/install_browser_driver.sh"],
        # The x64 runners are those with Chrome, whatever this test runs on.
        env=dict(os.environ, HOSTTYPE="x86_64", PATH=str(binary), GITHUB_ENV=str(output)),
        capture_output=True,
        text=True,
    )
    assert (actual.returncode == 0) == chrome_available
    if chrome_available:
        assert calls.read_text().splitlines() == ["install --global agent-browser@0.38.1"]
        assert dict(line.split("=", 1) for line in output.read_text().splitlines()) == {
            "AGENT_BROWSER_EXECUTABLE_PATH": str(chrome)
        }
    else:
        assert "::error::This runner has no browser" in actual.stderr
        assert not calls.exists()
        assert not output.exists()


def test_required_result_gates_without_a_duplicate_coverage_merge():
    required = workflow("pr.yml")["jobs"]["required"]
    assert {"ci", "integration"} <= set(required["needs"])
    steps = required["steps"]
    # Coverage floors are enforced post-merge by coverage.yml, not duplicated here.
    assert not any("coverage combine" in step.get("run", "") for step in steps)
    assert any("ci_evidence.py emit" in step.get("run", "") for step in steps)
    assert "python-coverage" in workflow("coverage.yml")["jobs"]


@pytest.mark.parametrize("producer", ["WORKSPACE", "POSTGRES"])
@pytest.mark.parametrize("result", ["success", "failure", "cancelled", "skipped", ""])
def test_measured_coverage_requires_every_successful_producer(producer, result):
    step = workflow("coverage.yml")["jobs"]["python-coverage"]["steps"][0]
    env = dict(os.environ, WORKSPACE="success", POSTGRES="success")
    env[producer] = result
    actual = subprocess.run(["bash", "-c", step["run"]], env=env, capture_output=True)
    assert (actual.returncode == 0) == (result == "success")


@pytest.mark.parametrize("first_fails", [False, True])
def test_container_lint_attempts_all_selected_files_and_preserves_failure(tmp_path, first_fails):
    job = workflow("container-security.yml")["jobs"]["checks"]
    step = next(
        step for step in job["steps"] if step.get("name") == "Lint generated-service Dockerfiles"
    )
    binary = tmp_path / "bin"
    binary.mkdir()
    executable = binary / "docker"
    executable.write_text(
        '#!/bin/sh\nbody="$(cat)"\nprintf "%s\\n" "$body" >> "$RUNNER_TEMP/calls"\n'
        'if [ "$FIRST_FAILS" = true ] && [ "$body" = first ]; then exit 1; fi\n'
    )
    executable.chmod(0o755)
    for name in ("first", "second"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "Dockerfile").write_text(name)
    env = dict(
        os.environ,
        PATH=f"{binary}:{os.environ['PATH']}",
        RUNNER_TEMP=str(tmp_path),
        FIRST_FAILS=str(first_fails).lower(),
        TARGETS=json.dumps(
            {
                "include": [
                    {"package": name, "dockerfile": "Dockerfile"} for name in ("first", "second")
                ]
            }
        ),
    )
    actual = subprocess.run(["bash", "-c", step["run"]], cwd=tmp_path, env=env, capture_output=True)
    assert actual.returncode == int(first_fails)
    assert (tmp_path / "calls").read_text().splitlines() == ["first", "second"]


def _run_shard(root: Path, index: int, *arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "scripts.ci_shard", "-q", "-s", *arguments]
        + [f"--ci-shard-index={index}", "--ci-shard-count=3"],
        cwd=root,
        env={
            **os.environ,
            "PYTHONPATH": str(ROOT),
            "PYTEST_ADDOPTS": "",
            "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
        },
        capture_output=True,
        text=True,
        check=False,
    )


def test_each_test_file_is_imported_and_run_by_exactly_one_shard(tmp_path) -> None:
    (tmp_path / "pytest.ini").write_text("[pytest]\ntestpaths = tests packages/*/tests\n")
    files = {f"tests/test_{i}.py" for i in range(9)} | {
        "packages/one/tests/test_same.py",
        "packages/two/tests/deeper/test_same.py",
    }
    for name in files:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"print('imported {name}')\ndef test_case():\n    print('ran {name}')\n")

    seen: list[str] = []
    for index in range(3):
        result = _run_shard(tmp_path, index, "--import-mode=importlib")
        assert result.returncode == 0, result.stdout + result.stderr
        imported = re.findall(r"imported (\S+)", result.stdout)
        assert imported
        assert sorted(imported) == sorted(re.findall(r"ran (\S+)", result.stdout))
        seen += imported
    assert sorted(seen) == sorted(files)


def test_one_shard_runs_all_tests_of_a_package(tmp_path) -> None:
    """A test that breaks next to its package's other tests has to meet them here."""
    (tmp_path / "pytest.ini").write_text("[pytest]\ntestpaths = tests packages/*/tests\n")
    package = {f"packages/one/tests/{name}.py" for name in ("test_a", "test_b", "deeper/test_c")}
    for name in package | {f"tests/test_{i}.py" for i in range(9)}:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"def test_case():\n    print('ran {name}')\n")
    runs = [_run_shard(tmp_path, index).stdout for index in range(3)]
    ran = [package & set(re.findall(r"ran (\S+)", output)) for output in runs]
    assert sorted(ran, key=len) == [set(), set(), package]


def test_every_process_works_out_the_same_shard_plan() -> None:
    """Sets have another order in each process, and a sum of fractions depends on it."""
    from concurrent.futures import ThreadPoolExecutor

    code = (
        "from pathlib import Path; from types import SimpleNamespace as N\n"
        "from scripts.ci_shard import plan_files\n"
        "options = {'--ci-shard-count': 4, '--ci-shard-index': 0}\n"
        "root = Path.cwd()\n"
        "config = N(getoption=options.get, rootpath=root, args=['tests', 'packages'],\n"
        "    invocation_params=N(dir=root), getini=lambda name: ['test_*.py'])\n"
        "print(sorted((str(file), shard) for file, shard in plan_files(config).items()))\n"
    )

    def _plan_for_seed(seed: int) -> str:
        return subprocess.run(
            [sys.executable, "-c", code],
            cwd=ROOT,
            env={**os.environ, "PYTHONHASHSEED": str(seed)},
            capture_output=True,
            text=True,
            check=True,
        ).stdout

    with ThreadPoolExecutor(max_workers=4) as pool:
        plans = set(pool.map(_plan_for_seed, range(4)))
    assert len(plans) == 1


def test_a_test_outside_the_shard_plan_stops_the_run(tmp_path) -> None:
    (tmp_path / "conftest.py").write_text(
        "import pytest\n"
        "def pytest_collect_file(file_path, parent):\n"
        "    if file_path.name == 'extra.py':\n"
        "        return pytest.Module.from_parent(parent, path=file_path)\n"
    )
    (tmp_path / "extra.py").write_text("def test_case():\n    pass\n")
    (tmp_path / "test_known.py").write_text("def test_case():\n    pass\n")
    result = _run_shard(tmp_path, 0)
    assert result.returncode != 0
    assert "No CI shard owns" in result.stdout + result.stderr


def test_slow_files_listed_for_balance_still_exist() -> None:
    assert [name for name in SHARD.SLOW_FILES if not (ROOT / name).is_file()] == []


def test_balanced_shards_is_order_independent_and_complete() -> None:
    from hypothesis import given, settings
    from hypothesis import strategies as st

    @settings(max_examples=50, deadline=None)
    @given(
        weights=st.dictionaries(
            keys=st.text(alphabet="abcdefghijklmnopqrstuvwxyz_/", min_size=1, max_size=12),
            values=st.floats(min_value=0.1, max_value=200.0, allow_nan=False, allow_infinity=False),
            min_size=1,
            max_size=20,
        ),
        count=st.integers(min_value=1, max_value=6),
    )
    def check(weights: dict[str, float], count: int) -> None:
        forward = SHARD.balanced_shards(weights, count)
        reversed_plan = SHARD.balanced_shards(dict(reversed(list(weights.items()))), count)
        assert forward == reversed_plan
        assert set(forward) == set(weights)
        assert all(0 <= shard < count for shard in forward.values())

    check()


def test_supported_python_versions_run_on_prs_or_nightly() -> None:
    ci = workflow("ci.yml")["jobs"]
    assert "python-core-tests" not in ci
    nightly = workflow("nightly.yml")["jobs"]
    newer_python = nightly["newer-python"]
    setup = next(
        step
        for step in newer_python["steps"]
        if step.get("uses") == "./.github/actions/python-workspace"
    )
    assert setup["with"]["python-version"] == "${{ matrix.python-version }}"
    assert newer_python["env"]["UV_PYTHON"] == "${{ matrix.python-version }}"
    from phlo.cli.python_support import NEWEST_SUPPORTED, OLDEST_SUPPORTED

    newest = f"{NEWEST_SUPPORTED[0]}.{NEWEST_SUPPORTED[1]}"
    assert newest in newer_python["strategy"]["matrix"]["python-version"]
    assert (ROOT / ".python-version").read_text().strip() == ".".join(map(str, OLDEST_SUPPORTED))
    assert "newer-python" in nightly["nightly-status"]["needs"]


def test_provider_images_are_built_where_docker_keeps_them() -> None:
    steps = workflow("provider-artifacts.yml")["jobs"]["installed-provider-artifacts"]["steps"]
    verify = next(step for step in steps if step.get("id") == "installed_provider_artifacts")
    assert verify["env"]["BUILDX_BUILDER"] == "default"


def test_only_main_writes_the_compiled_packages_and_python_can_check_them() -> None:
    action = yaml.safe_load((ROOT / ".github/actions/python-workspace/action.yml").read_text())
    steps = {step.get("name"): step for step in action["runs"]["steps"]}
    restore = steps["Restore compiled packages"]
    compiled = steps["Compile packages"]
    saved = steps["Save compiled packages"]
    assert restore["with"]["path"] == saved["with"]["path"]
    assert "github.ref == 'refs/heads/main'" in compiled["if"]
    assert saved["if"] == compiled["if"]
    # An older lock file's cache may be restored: only a hash catches changed source.
    assert "--invalidation-mode checked-hash" in compiled["run"]


def test_nightly_runs_every_package_alone(tmp_path) -> None:
    nightly = workflow("nightly.yml")["jobs"]
    step = nightly["package-selection"]["steps"][-1]
    output = tmp_path / "output"
    subprocess.run(
        ["bash", "-c", step["run"]],
        cwd=ROOT,
        env=dict(os.environ, GITHUB_OUTPUT=str(output)),
        check=True,
    )
    groups = json.loads(output.read_text().split("=", 1)[1])
    configured = json.loads((ROOT / ".github/ci-package-groups.json").read_text())
    assert {entry["group"]: entry["packages"] for entry in groups} == configured
    package_tests = nightly["package-tests"]
    assert package_tests["strategy"]["matrix"] == {
        "include": "${{ fromJSON(needs.package-selection.outputs.groups) }}"
    }
    status = nightly["nightly-status"]
    assert "package-tests" in status["needs"]
    assert "$PACKAGE_TESTS" in status["steps"][-1]["run"]


def test_ruleset_requires_exact_pr_gate_and_all_green_squash_queue() -> None:
    ruleset = json.loads((ROOT / "security/release-candidate-ruleset.json").read_text())
    rules = {r["type"]: r.get("parameters") for r in ruleset["rules"]}
    assert rules["required_status_checks"]["required_status_checks"] == [
        {"context": "pr / required", "integration_id": 15368}
    ]
    assert rules["merge_queue"]["grouping_strategy"] == "ALLGREEN"
    assert rules["merge_queue"]["merge_method"] == "SQUASH"


def _select_step(job: dict) -> dict:
    return next(step for step in job["steps"] if step.get("id") == "select")


def test_a_reused_queue_entry_runs_only_the_cheap_lanes(tmp_path) -> None:
    pr = workflow("pr.yml")
    changes = pr["jobs"]["changes"]
    output = tmp_path / "output"
    env = dict(
        os.environ,
        REUSED="true",
        EVENT_NAME="merge_group",
        GITHUB_OUTPUT=str(output),
        GITHUB_STEP_SUMMARY=str(tmp_path / "summary"),
    )
    subprocess.run(["bash", "-c", _select_step(changes)["run"]], cwd=ROOT, env=env, check=True)
    values = dict(line.split("=", 1) for line in output.read_text().splitlines())
    selection = json.loads(values["selection"])
    assert not any(
        selection[lane] for lane in ("python", "frontend", "integration", "docs", "mutation")
    )
    reuse = next(step for step in changes["steps"] if step.get("id") == "reuse")
    assert reuse["if"] == "github.event_name == 'merge_group'"
    assert "ci_evidence.py tree-reuse" in reuse["run"]
    # Only a verified reuse may skip lanes; the default is the full queue run.
    assert changes["outputs"]["reused"] == "${{ steps.reuse.outputs.reused || 'false' }}"
    assert _select_step(changes)["env"]["REUSED"] == "${{ steps.reuse.outputs.reused || 'false' }}"
    # Container lane always reruns against the queue base; security runs inside changes.
    for lane in ("changes", "containers"):
        assert "if" not in pr["jobs"][lane]
    required = pr["jobs"]["required"]
    evidence = [step for step in required["steps"] if "merge_group" in str(step.get("if", ""))]
    assert evidence and all(
        "needs.changes.outputs.reused != 'true'" in step["if"] for step in evidence
    )


@pytest.mark.parametrize(
    "lane",
    [
        "crash-recovery",
        "ducklake-stack",
        "lived-in-project",
        "live-packages",
        "platform-support",
        "scale-benchmark",
        "transform-stack",
        "wap-matrix",
    ],
)
def test_live_stack_lanes_keep_the_images_they_build_uncompressed(lane) -> None:
    mirrors = [
        step
        for job in workflow(f"{lane}.yml")["jobs"].values()
        for step in job.get("steps", [])
        if step.get("uses") == "./.github/actions/docker-mirror"
    ]
    assert mirrors
    assert all(step["with"]["builds-images"] == "true" for step in mirrors)


@pytest.mark.parametrize(
    "path", sorted((ROOT / ".github/workflows").glob("*.yml")), ids=lambda path: path.name
)
def test_every_step_does_one_thing(path) -> None:
    """actionlint cannot tell a step that waits from an empty one, so its message is ignored."""
    for job_id, job in workflow(path.name)["jobs"].items():
        steps = job.get("steps", [])
        started = {step.get("id") for step in steps if step.get("background")}
        for step in steps:
            assert len({"run", "uses", "wait"} & set(step)) == 1, (job_id, step)
            assert step.get("wait") is None or step["wait"] in started, (job_id, step)
        # A failed background step fails its job only where the job waits for it.
        assert started == {step["wait"] for step in steps if "wait" in step}, job_id
