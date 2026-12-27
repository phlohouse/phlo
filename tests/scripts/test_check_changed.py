"""Exercise local selection and native command execution, not workflow YAML."""

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import check_changed
import select_ci


def test_git_paths_include_committed_staged_unstaged_and_untracked(tmp_path: Path) -> None:
    def git(*args: str) -> None:
        subprocess.run(
            ["git", "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false", *args],
            cwd=tmp_path,
            check=True,
            capture_output=True,
        )

    git("init")
    git("config", "user.email", "test@example.com")
    git("config", "user.name", "Test")
    for name in ("committed", "staged", "unstaged", "deleted", "old name"):
        (tmp_path / name).write_text("initial")
    git("add", ".")
    git("commit", "-m", "base")
    git("tag", "base")
    assert select_ci.git_paths("base", root=tmp_path) == set()
    assert select_ci.select(select_ci.git_paths("base", root=tmp_path))["frontend"]
    (tmp_path / "committed").write_text("new")
    git("add", "committed")
    git("commit", "-m", "change")
    (tmp_path / "staged").write_text("new")
    git("add", "staged")
    (tmp_path / "unstaged").write_text("new")
    (tmp_path / "deleted").unlink()
    git("mv", "old name", "new name")
    (tmp_path / "untracked\nname").write_text("new")
    (tmp_path / ".gitignore").write_text("ignored\n")
    (tmp_path / "ignored").write_text("ignored")
    assert select_ci.git_paths("base", root=tmp_path) == {"committed"}
    assert select_ci.git_paths("base", working_tree=True, root=tmp_path) == {
        "committed",
        "staged",
        "unstaged",
        "deleted",
        "old name",
        "new name",
        "untracked\nname",
        ".gitignore",
    }


@pytest.mark.parametrize(
    ("paths", "expected", "surface"),
    [
        (
            {"README.md"},
            [
                "check_markdown_links",
                "scripts.docs_diagrams",
                "check_adr_index",
                "release_changes_transformer",
                "docs-reference-check",
            ],
            "docs",
        ),
    ],
)
def test_main_executes_only_selected_commands(
    monkeypatch, capsys, tmp_path, paths, expected, surface
) -> None:
    monkeypatch.setattr(sys, "argv", ["check_changed.py", "--base", "test-base"])
    monkeypatch.setattr(select_ci, "git_paths", lambda base, **kw: paths)
    completed = tmp_path / "completed"

    def run(command, *, cwd, check):
        assert cwd == select_ci.ROOT
        assert check is True
        if command[0] == "python3":
            checks = [command[2] if command[1] == "-m" else Path(command[1]).stem]
        elif command[0] == "make":
            checks = command[1:]
        elif command[0] == "npm":
            assert command[1] == "--prefix" and command[3] == "run"
            checks = [f"{command[2]}:{command[4]}"]
        else:
            raise AssertionError(f"Unexpected native check: {command}")
        with completed.open("a") as output:
            output.writelines(f"{check_name}\n" for check_name in checks)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(check_changed.subprocess, "run", run)
    check_changed.main()
    assert completed.read_text().splitlines() == expected
    output = capsys.readouterr().out
    assert output.splitlines()[0] == f"Selected: {surface}"
    assert "Remaining required CI contracts" in output


def test_package_commands_follow_selected_packages_and_full_diff() -> None:
    selection = select_ci.select({"packages/phlo-traefik/src/phlo_traefik/plugin.py"})
    commands = check_changed.commands(selection)
    tests = [command for command in commands if "pytest" in command]
    assert [command[-1] for command in tests] == ["packages/phlo-traefik/tests"]
    assert "not integration" in tests[0]
    assert not any(command[0] in {"npm", "node", "docker"} for command in commands)
    full = check_changed.commands(select_ci.select(set()))
    assert [
        "uv",
        "run",
        "--locked",
        "pytest",
        "-m",
        "not integration",
        "-n",
        "auto",
        "--dist",
        "worksteal",
        "--timeout=300",
    ] in full
    assert ["make", "lint-ts", "format-ts", "typecheck-ts"] in full


def test_quick_run_takes_the_nearest_tests_and_leaves_the_rest_to_ci(tmp_path) -> None:
    files = {
        "tests/test_direct.py": "from phlo.cli.output import echo\n",
        "tests/test_from_parent.py": "from phlo.cli import (\n    contract,\n    output,\n)\n",
        "tests/test_patches.py": "patch('phlo.cli.output.echo')\n",
        "tests/test_script.py": "import some_tool\n",
        "tests/test_guard.py": "for path in ROOT.rglob('*.py'): ...\n",
        "tests/test_changed.py": "",
        "tests/test_other.py": "from phlo.cli import outputs, contract\n",
        "packages/phlo-x/tests/test_manifest.py": "open('service.yaml')\n",
        "packages/phlo-x/tests/test_scan.py": "root.glob('*')\n",
    }
    for name, source in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source)
    paths = {
        "src/phlo/cli/output.py",
        "scripts/some_tool.py",
        "packages/phlo-x/src/phlo_x/service.yaml",
        "tests/test_changed.py",
    }
    assert check_changed.nearest_tests(paths, tmp_path) == [
        "packages/phlo-x/tests/test_manifest.py",
        "tests/test_changed.py",
        "tests/test_direct.py",
        "tests/test_from_parent.py",
        "tests/test_guard.py",
        "tests/test_patches.py",
        "tests/test_script.py",
    ]
    # A changed test runs with the others of its package, as it does at night.
    together = check_changed.nearest_tests({"packages/phlo-x/tests/test_scan.py"}, tmp_path)
    assert together == [
        "packages/phlo-x/tests/test_manifest.py",
        "packages/phlo-x/tests/test_scan.py",
        "tests/test_guard.py",
    ]
    # Without a change that a test names, the repository scans still run.
    assert check_changed.nearest_tests(set(), tmp_path) == ["tests/test_guard.py"]


def test_quick_run_covers_a_frontend_change() -> None:
    paths = {"packages/phlo-observatory/src/phlo_observatory/src/routes/index.tsx"}
    commands = check_changed.quick_commands(select_ci.select(paths), paths)
    assert ["make", "lint-ts", "format-ts", "typecheck-ts"] in commands
    for task in ("knip", "test"):
        assert ["npm", "--prefix", check_changed.OBSERVATORY, "run", task] in commands


def test_dry_run_does_not_execute_and_failures_stop(monkeypatch) -> None:
    monkeypatch.setattr(select_ci, "git_paths", lambda *args, **kw: {"README.md"})
    calls = []

    def fail(command, **kwargs):
        calls.append(command)
        raise subprocess.CalledProcessError(7, command)

    monkeypatch.setattr(check_changed.subprocess, "run", fail)
    monkeypatch.setattr(sys, "argv", ["check_changed.py", "--dry-run"])
    check_changed.main()
    assert calls == []
    monkeypatch.setattr(sys, "argv", ["check_changed.py"])
    with pytest.raises(subprocess.CalledProcessError):
        check_changed.main()
    assert len(calls) == 1


def test_a_changed_requirement_checks_the_example_locks() -> None:
    manifest = {"packages/phlo-traefik/pyproject.toml"}
    source = {"packages/phlo-traefik/src/phlo_traefik/plugin.py"}
    check = ["make", "check-example-locks"]
    assert check in check_changed.quick_commands(select_ci.select(manifest), manifest)
    assert check not in check_changed.quick_commands(select_ci.select(source), source)
    assert check in check_changed.commands(select_ci.select(source))


@pytest.mark.parametrize("installed", [True, False])
def test_missing_npm_packages_are_installed_before_the_frontend_checks(
    monkeypatch, capsys, tmp_path, installed
) -> None:
    if installed:
        (tmp_path / check_changed.OBSERVATORY / "node_modules").mkdir(parents=True)
    monkeypatch.setattr(select_ci, "ROOT", tmp_path)
    monkeypatch.setattr(
        select_ci, "git_paths", lambda *args, **kw: {"packages/phlo-observatory/pyproject.toml"}
    )
    monkeypatch.setattr(check_changed, "nearest_tests", lambda paths: [])
    monkeypatch.setattr(sys, "argv", ["check_changed.py", "--quick", "--dry-run"])
    check_changed.main()
    planned = [line for line in capsys.readouterr().out.splitlines() if line.startswith("$ ")]
    assert ("$ make setup-js" in planned) is not installed
    assert installed or planned[0] == "$ make setup-js"
    assert "$ make lint-ts format-ts typecheck-ts" in planned


def test_the_commit_hooks_check_every_changed_file_that_is_left(monkeypatch, tmp_path) -> None:
    for name in ("a file.py", "Dockerfile", "$table.tsx"):
        (tmp_path / name).write_text("")
    monkeypatch.setattr(check_changed.shutil, "which", lambda _name: "/usr/bin/docker")
    changed = {"a file.py", "Dockerfile", "$table.tsx", "deleted.py"}
    assert check_changed.hook_commands(changed, tmp_path) == [
        ["make", "prek-files", "FILES='$$table.tsx' Dockerfile 'a file.py'"]
    ]
    assert check_changed.hook_commands({"deleted.py"}, tmp_path) == []
    monkeypatch.setattr(check_changed.shutil, "which", lambda _name: None)
    (command,) = check_changed.hook_commands(changed, tmp_path)
    assert command[-1] == "SKIP=hadolint-docker"
    assert len(check_changed.hook_commands({"a file.py"}, tmp_path)[0]) == 3
