"""Check a version of a project, put it live between runs, and go back to the last one.

The project's folder is what runs: every service mounts it. A deploy therefore
changes that folder to another git commit while nothing runs in it. The version
is first loaded in a copy of its own, so most mistakes never reach the folder;
if the live project then fails to load, the folder returns to the version it had.

Everything a deploy keeps is in ``.phlo/deploy``: ``versions.json`` holds the live
version with the ones before it, and ``under-way.json`` exists only while the
folder may be between two versions, so that a deploy whose process was killed
can be undone.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from phlo.capabilities.interfaces import CodeDeployOrchestrator
from phlo.config.committed_project import committed_file_names
from phlo.config.layout import ACCESS
from phlo.deploy import hold as holds
from phlo.deploy import roles
from phlo.deploy.answers import last_json
from phlo.logging import get_logger
from phlo.runs.code_version import CodeVersion, git, read_code_version, tag_of

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence

logger = get_logger(__name__)

_VERSIONS = "versions.json"
# The readable secrets of the versions before the project encrypted them.
_SECRETS_ASIDE = "secrets-before.env"
_UNDER_WAY = "under-way.json"
_CHECK = "check"
_LOG_KEPT = 200
_POLL_SECONDS = 3.0
_SAY_AGAIN_SECONDS = 60.0
_LAST_LINES = 25


class DeployError(Exception):
    """A deploy was refused or failed; ``hint`` says what can be done next."""

    def __init__(self, message: str, *, hint: str | None = None) -> None:
        super().__init__(message)
        self.hint = hint


class ProjectServices(Protocol):
    """The project's services, as a deploy drives them. The CLI provides it."""

    def ask(self, module: str, *arguments: str) -> Mapping[str, Any]:
        """Run ``python -m module`` where runs execute and return the JSON it printed last."""
        ...

    def can_ask(self) -> bool:
        """Whether that place is up."""
        ...

    def running(self) -> set[str]:
        """The services that are running."""
        ...

    def with_project(self) -> set[str]:
        """The services that read the project's folder."""
        ...

    def stop(self, services: Iterable[str]) -> None:
        """Stop services, giving each time to end what it does."""
        ...

    def start(self, services: Iterable[str]) -> None:
        """Start services as they were and wait until they work."""
        ...

    def apply(self, services: Iterable[str], *, packages: bool) -> None:
        """Start ``services`` on the folder's present code and wait until they work.

        A service the version does not have is skipped. ``packages`` builds the
        images with the packages the version locks.
        """
        ...

    def of_version(self, commit: str) -> set[str]:
        """The services a version starts by default, or nothing when it does not say."""
        ...


@dataclass(frozen=True, slots=True)
class LiveVersion:
    """One version that was put live."""

    commit: str
    name: str | None
    at: str
    by: str | None = None
    # The branch the folder was on, so going back does not leave it detached.
    branch: str | None = None

    @property
    def label(self) -> str:
        """The version as a person knows it."""
        return CodeVersion(self.commit, self.name).label


@dataclass
class Versions:
    """What is live, what was before it (newest last), and every change that was made."""

    live: LiveVersion | None = None
    before: list[LiveVersion] = field(default_factory=list)
    log: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class Plan:
    """A version that was checked and can be put live."""

    target: LiveVersion
    current: LiveVersion
    assets: int
    changed: tuple[tuple[str, str], ...]  # (what git calls the change, path)
    packages: bool = False  # whether it needs other Python packages
    back: bool = False
    # phlo.yaml and the files it includes, before and after.
    settings_files: frozenset[str] = frozenset(("phlo.yaml",))
    # The phlo package that gets another release, with the release before and after.
    release: tuple[str, str, str] | None = None

    @property
    def settings(self) -> bool:
        """Whether services may have other settings, or be other services."""
        return any(
            path in self.settings_files or path.startswith((".phlo/", f"{ACCESS}/"))
            for _, path in self.changed
        )

    def to_dict(self) -> dict[str, Any]:
        """Plain-data form for ``--json``."""
        return {
            "version": self.target.name or self.target.commit,
            "commit": self.target.commit,
            "replaces": self.current.name or self.current.commit,
            "replaces_commit": self.current.commit,
            "assets": self.assets,
            "changed_files": [{"change": kind, "path": path} for kind, path in self.changed],
            "installs_packages": self.packages,
            "changes_phlo": {
                "package": self.release[0],
                "from": self.release[1],
                "to": self.release[2],
            }
            if self.release
            else None,
            "changes_services": self.settings,
        }


@dataclass(frozen=True, slots=True)
class WrittenTable:
    """A table runs wrote since a moment."""

    asset: str
    runs: int
    last_at: str


@dataclass
class Deployment:
    """A project and what a deploy needs to change it."""

    root: Path
    services: ProjectServices
    orchestrator: Any
    report: Callable[[str], None] = lambda _message: None
    by: str | None = None
    wait_seconds: float = 3600.0
    poll_seconds: float = _POLL_SECONDS
    python: str = sys.executable
    # Use the version's roles where the folder's were changed as well.
    replace_roles: bool = False


@dataclass(frozen=True, slots=True)
class _Held:
    """The project as the orchestrator's adapter sees it during a hold."""

    root: Path
    hold_id: str
    services: ProjectServices

    def ask(self, module: str, *arguments: str) -> Mapping[str, Any]:
        return self.services.ask(module, *arguments)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


# --------------------------------------------------------------------------- records


def read_versions(root: Path) -> Versions:
    """The versions put live in this project so far."""
    try:
        kept = json.loads((root / holds.DEPLOY_DIR / _VERSIONS).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return Versions()
    return Versions(
        live=LiveVersion(**kept["live"]) if kept["live"] else None,
        before=[LiveVersion(**item) for item in kept["before"]],
        log=kept["log"],
    )


def _write_versions(root: Path, versions: Versions) -> None:
    versions.log = versions.log[-_LOG_KEPT:]
    holds.write_file(
        holds.deploy_dir(root) / _VERSIONS, json.dumps(asdict(versions), indent=2) + "\n"
    )


def record_first(root: Path, *, by: str | None) -> LiveVersion:
    """Note that the folder's version is live: the first one, which replaces nothing."""
    folder = _folder_version(root)
    live = LiveVersion(folder.commit, folder.name, _now(), by, branch=folder.branch)
    entry = {"version": live.name or live.commit, "commit": live.commit, "replaced": None}
    _write_versions(
        root, Versions(live=live, log=[{**entry, "at": live.at, "by": by, "back": False}])
    )
    return live


@dataclass(frozen=True, slots=True)
class UnderWay:
    """A deploy that has begun to change the folder and has not ended."""

    target: LiveVersion
    current: LiveVersion
    running: tuple[str, ...]
    packages: bool
    settings: bool


def unfinished(root: Path) -> UnderWay | None:
    """The deploy that stopped half-way, or the one at work."""
    try:
        kept = json.loads((root / holds.DEPLOY_DIR / _UNDER_WAY).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    return UnderWay(
        target=LiveVersion(**kept["target"]),
        current=LiveVersion(**kept["current"]),
        running=tuple(kept["running"]),
        packages=kept["packages"],
        settings=kept["settings"],
    )


def written_since(root: Path, moment: str) -> list[WrittenTable]:
    """Tables that runs started since ``moment`` wrote or may have written."""
    from phlo.runs.journal import journal_root, list_runs

    journal = journal_root(root)
    if journal is None:
        return []
    since = datetime.fromisoformat(moment)
    found: dict[str, list[str]] = {}
    for run in list_runs(journal, since=since):
        if run.started_at and datetime.fromisoformat(run.started_at) >= since:
            for asset in run.assets:
                found.setdefault(asset, []).append(run.started_at)
    return [
        WrittenTable(asset, runs=len(starts), last_at=max(starts))
        for asset, starts in sorted(found.items())
    ]


# --------------------------------------------------------------------------- git


def _git(root: Path, *arguments: str, what: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(root), *arguments],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        raise DeployError(f"{what}: {done.stderr.strip() or 'git failed'}")
    return done.stdout


def _require_repository(root: Path) -> None:
    if shutil.which("git") is None:
        raise DeployError("phlo deploy needs git, which is not installed on this machine")
    top = git(root, "rev-parse", "--show-toplevel")
    if top is None or git(root, "rev-parse", "--verify", "HEAD") is None:
        raise DeployError(
            "This project has no git commit yet, so there is no version to put live",
            hint='commit it: git init && git add -A && git commit -m "First version"',
        )
    if Path(top).resolve() != root.resolve():
        raise DeployError(
            f"This project is a folder inside the git repository {top}, and changing its "
            "version would change everything else there",
            hint="keep the project in a repository of its own",
        )


def _uncommitted(root: Path) -> list[str]:
    """What is not in git, besides the roles that people were given, which a deploy keeps."""
    listed = _git(
        root,
        "status",
        "--porcelain",
        "--untracked-files=normal",
        "--",
        ".",
        *(f":(exclude){path}" for path in roles.FILES),
        what="git status",
    )
    return listed.splitlines()


def _require_clean(deployment: Deployment, target: LiveVersion) -> None:
    root = deployment.root
    lines = _uncommitted(root)
    if lines:
        shown = "\n".join(f"  {line}" for line in lines[:10])
        more = f"\n  and {len(lines) - 10} more" if len(lines) > 10 else ""
        raise DeployError(
            f"The project has uncommitted changes, which a deploy would lose:\n{shown}{more}",
            hint="commit them or put them away with git stash, then run this again",
        )
    if not deployment.replace_roles and (both := roles.in_the_way(root, target.commit)):
        raise DeployError(
            f"{' and '.join(both)} changed in this folder and in {target.label} too, so a "
            "deploy would undo access that was given or refused here",
            hint="merge the two and commit the result, or use the version's files with "
            "--replace-roles",
        )


def _resolve(root: Path, version: str) -> LiveVersion:
    commit = git(root, "rev-parse", "--verify", "--end-of-options", f"{version}^{{commit}}")
    if not commit:
        raise DeployError(
            f"There is no version {version} in this repository",
            hint="get the newest ones with git fetch --tags, or list them with git tag",
        )
    is_tag = git(root, "rev-parse", "--verify", f"refs/tags/{version}") is not None
    return LiveVersion(commit, version if is_tag else tag_of(root, commit), at="")


def _folder_version(root: Path) -> LiveVersion:
    """What is in the folder now, with when it went live if a deploy put it there."""
    current = read_code_version(root)
    if current is None:
        raise DeployError("git cannot say which version is in this folder")
    branch = git(root, "symbolic-ref", "--quiet", "--short", "HEAD") or None
    live = read_versions(root).live
    if live is not None and live.commit == current.commit:
        return LiveVersion(live.commit, live.name, live.at, live.by, branch)
    return LiveVersion(current.commit, current.name, at="", branch=branch)


def _changed_files(root: Path, old: str, new: str) -> tuple[tuple[str, str], ...]:
    listed = _git(
        root, "diff", "--name-status", "--no-renames", "-z", old, new, what="Comparing versions"
    )
    parts = listed.split("\0")[:-1]
    names = {"A": "added", "D": "deleted"}
    return tuple(
        (names.get(kind, "changed"), path)
        for kind, path in zip(parts[::2], parts[1::2], strict=True)
    )


# --------------------------------------------------------------------------- check


def _phlo_packages(root: Path, commit: str) -> dict[str, str]:
    """The phlo packages a version locks, or nothing when it has no uv.lock."""
    import tomllib

    text = git(root, "show", f"{commit}:uv.lock")
    if not text:
        return {}
    return {
        package["name"]: str(package.get("version"))
        for package in tomllib.loads(text).get("package", [])
        if package["name"] == "phlo" or package["name"].startswith("phlo-")
        # The project itself may be called phlo-something.
        if not {"virtual", "editable"} & set(package.get("source") or {})
    }


def _wanted_packages(root: Path, commit: str) -> tuple[Any, ...]:
    """What decides which Python packages a version is installed with."""
    import tomllib

    project = tomllib.loads(git(root, "show", f"{commit}:pyproject.toml") or "")
    declared = project.get("project", {})
    return (
        git(root, "show", f"{commit}:uv.lock"),
        declared.get("dependencies"),
        declared.get("optional-dependencies"),
        declared.get("requires-python"),
        project.get("dependency-groups"),
        project.get("tool", {}).get("uv"),
    )


def _installed(names: Iterable[str]) -> dict[str, str]:
    from importlib.metadata import PackageNotFoundError, version

    found = {}
    for name in names:
        with contextlib.suppress(PackageNotFoundError):
            found[name] = version(name)
    return found


def _another_release(
    root: Path, target: LiveVersion, current: LiveVersion, *, back: bool
) -> tuple[str, str, str] | None:
    """The first phlo package that ``target`` has in another release, or refuse the change.

    Services in containers and their data have a release of their own, which only an upgrade
    changes. Without containers a release is packages and no more, as for any other package.
    """
    from phlo.config.project import runs_without_containers

    wanted, locked = (_phlo_packages(root, item.commit) for item in (target, current))
    # Without a lock file, what is installed here is what the project runs.
    installed = {**_installed(wanted), **locked}
    changed = sorted(
        name for name in wanted.keys() & installed.keys() if wanted[name] != installed[name]
    )
    if not changed:
        return None
    name = changed[0]
    differs = f"{target.label} uses {name} {wanted[name]} and this project runs {installed[name]}"
    if not runs_without_containers(root):
        raise DeployError(
            f"{differs}. Changing the phlo release also changes the services and "
            "their data, which a deploy does not do",
            hint="change it with phlo upgrade, commit the result, and deploy that",
        )
    if back:
        raise DeployError(
            f"{differs}. The older release may not read what the newer one wrote",
            hint="restore the backup that was made before the change: phlo backup list",
        )
    return name, installed[name], wanted[name]


def _link(target: Path, link: Path) -> None:
    if os.name == "nt" and target.is_dir():
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target)


def _share_local_files(root: Path, copy: Path) -> list[Path]:
    """Let the copy use what git leaves out of ``.phlo``: secrets, certificates, engines."""
    from phlo.config.project_secrets import encrypted_secrets_path, plaintext_secrets_path

    links = []
    (copy / ".phlo").mkdir(exist_ok=True)
    left_out = {holds.DEPLOY_DIR.name}
    if encrypted_secrets_path(copy / ".phlo").exists():
        # The version brings its secrets, and phlo refuses to choose between two sets.
        left_out.add(plaintext_secrets_path(copy / ".phlo").parent.name)
    for entry in sorted((root / ".phlo").iterdir()):
        link = copy / ".phlo" / entry.name
        if entry.name not in left_out and not link.exists():
            _link(entry.resolve(), link)
            links.append(link)
    return links


def _remove_copy(root: Path, copy: Path, links: Iterable[Path]) -> None:
    for link in links:
        # Before the folder: nothing may follow a link into the live project's files.
        if os.name == "nt" and link.is_dir():
            link.rmdir()
        else:
            link.unlink()
    git(root, "worktree", "remove", "--force", str(copy), timeout=120)
    if copy.exists():
        shutil.rmtree(copy, ignore_errors=True)
        git(root, "worktree", "prune")


def _leftover_links(copy: Path) -> list[Path]:
    folder = copy / ".phlo"
    if not folder.is_dir():
        return []
    return [item for item in folder.iterdir() if item.is_symlink() or item.is_junction()]


def _run(argv: Sequence[str], *, cwd: Path, what: str) -> str:
    environment = {key: value for key, value in os.environ.items() if key != "VIRTUAL_ENV"}
    done = subprocess.run(
        list(argv),
        cwd=cwd,
        env={**environment, "PHLO_PROJECT_PATH": str(cwd), "PHLO_RUN_JOURNAL": "false"},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        said = (done.stdout + "\n" + done.stderr).strip().splitlines()
        raise DeployError(f"{what} failed:\n" + "\n".join(said[-_LAST_LINES:]))
    return done.stdout


def _uv(root: Path) -> str:
    found = shutil.which("uv")
    if found is None:
        raise DeployError(
            "This version changes the Python packages, and installing them needs uv",
            hint="install uv: https://docs.astral.sh/uv/",
        )
    if not (root / "uv.lock").is_file():
        raise DeployError(
            "This version changes pyproject.toml and has no uv.lock, so what to install is "
            "not fixed",
            hint="run uv lock, commit uv.lock, and deploy that",
        )
    return found


def _environment_python(root: Path) -> str:
    folder = root / ".venv"
    return str(folder / ("Scripts/python.exe" if os.name == "nt" else "bin/python"))


def _require_same_orchestrator(
    deployment: Deployment, target: LiveVersion, answer: Mapping[str, Any]
) -> None:
    wanted, here = answer["orchestrator"], deployment.orchestrator.metadata.name
    if wanted != here:
        raise DeployError(
            f"{target.label} runs its jobs with {wanted} and this project with {here}. "
            "Each keeps its own runs and schedules, which a deploy does not move",
            hint="stop the services, check the version out with git, and start them again",
        )


def _check(deployment: Deployment, target: LiveVersion, *, packages: bool) -> int:
    """Load the version in a copy of its own; how many assets it has."""
    root = deployment.root
    copy = holds.deploy_dir(root) / _CHECK
    _remove_copy(root, copy, _leftover_links(copy))
    links: list[Path] = []
    try:
        _git(
            root,
            "worktree",
            "add",
            "--quiet",
            "--detach",
            "--force",
            str(copy),
            target.commit,
            what=f"Copying {target.label}",
        )
        links = _share_local_files(root, copy)
        python = deployment.python
        if packages:
            deployment.report(f"Installing the packages of {target.label} in a separate copy")
            uv = _uv(copy)
            _point_at_neighbours(root, copy / "uv.lock")
            _run([uv, "sync", "--frozen"], cwd=copy, what="Installing its packages")
            python = _environment_python(copy)
        output = _run([python, "-m", "phlo.deploy.check"], cwd=copy, what=f"Loading {target.label}")
        answer = last_json(output)
        if "error" in answer:
            said = str(answer["error"]).replace(str(copy) + os.sep, "")
            raise DeployError(f"{target.label} does not load, so nothing was changed:\n{said}")
        _require_same_orchestrator(deployment, target, answer)
        return int(answer["assets"])
    finally:
        _remove_copy(root, copy, links)


_LOCAL_SOURCE = re.compile(r'\b(editable|directory|path|virtual) = "(\.\./[^"]*)"')


def _point_at_neighbours(root: Path, lock: Path) -> None:
    """Let the copy's lock name packages beside the project by their full path.

    The copy is deeper down than the project, so ``../package`` would lead elsewhere.
    """
    text = lock.read_text(encoding="utf-8")
    lock.write_text(
        _LOCAL_SOURCE.sub(
            lambda found: f'{found[1]} = "{Path(os.path.normpath(root / found[2])).as_posix()}"',
            text,
        ),
        encoding="utf-8",
    )


def _under_way() -> DeployError:
    return DeployError("Another deploy is under way", hint="see it: phlo deploy --status")


def _require_none_under_way(root: Path) -> None:
    """Refuse while another deploy works; then its half-way state is not a failure."""
    if holds.deploy_at_work(root):
        raise _under_way()
    if holds.paused(root):
        raise DeployError("A backup or restore is at work", hint="run this again when it is done")
    _require_no_unfinished(root)


def _require_no_unfinished(root: Path) -> None:
    if (left := unfinished(root)) is not None:
        raise DeployError(
            f"The deploy of {left.target.label} stopped half-way",
            hint=f"return to {left.current.label} first: phlo deploy --back",
        )


def _require_orchestrator(deployment: Deployment) -> CodeDeployOrchestrator:
    orchestrator = deployment.orchestrator
    if not isinstance(orchestrator, CodeDeployOrchestrator):
        raise DeployError(
            "This project's orchestrator cannot hold its runs, so its code cannot be changed safely"
        )
    return orchestrator


def plan_deploy(deployment: Deployment, version: str) -> Plan | None:
    """Check ``version`` and say what putting it live changes; None when it is live already."""
    root = deployment.root
    _require_repository(root)
    _require_none_under_way(root)
    _require_orchestrator(deployment)
    target = _resolve(root, version)
    return _plan(deployment, target, back=False)


def version_before(root: Path, versions: Versions) -> LiveVersion | None:
    """The version ``phlo deploy --back`` returns to."""
    live = versions.live
    # Something other than phlo changed the folder: the version before that is the live one.
    if live is not None and live.commit != git(root, "rev-parse", "HEAD"):
        return live
    return versions.before[-1] if versions.before else None


def plan_back(deployment: Deployment) -> Plan:
    """Check the version that was live before this one."""
    root = deployment.root
    _require_repository(root)
    _require_none_under_way(root)
    _require_orchestrator(deployment)
    target = version_before(root, read_versions(root))
    if target is None:
        raise DeployError(
            "There is no version to go back to: phlo deploy has not replaced one here yet",
            hint="put any version live by its name: phlo deploy VERSION",
        )
    if git(root, "cat-file", "-e", f"{target.commit}^{{commit}}") is None:
        raise DeployError(
            f"{target.label} is no longer in this repository",
            hint="get it with git fetch, then run this again",
        )
    plan = _plan(deployment, target, back=True)
    if plan is None:
        raise DeployError(
            f"The folder already has {target.label}",
            hint=f"put it live: phlo deploy {target.label}",
        )
    return plan


def _plan(deployment: Deployment, target: LiveVersion, *, back: bool) -> Plan | None:
    root = deployment.root
    _require_clean(deployment, target)
    current = _folder_version(root)
    versions = read_versions(root)
    if target.commit == current.commit:
        if back or (versions.live is not None and versions.live.commit == target.commit):
            return None
        # The folder has it already (a git pull), but what runs may still be older.
        old = versions.live or current
    else:
        old = current
    changed = _changed_files(root, old.commit, target.commit)
    release = _another_release(root, target, old, back=back)
    deployment.report(f"Checking {target.label} in a separate copy")
    packages = _wanted_packages(root, old.commit) != _wanted_packages(root, target.commit)
    assets = _check(deployment, target, packages=packages)
    return Plan(
        target,
        old,
        assets=assets,
        changed=changed,
        packages=packages,
        back=back,
        release=release,
        settings_files=frozenset(
            name for version in (old, target) for name in committed_file_names(root, version.commit)
        ),
    )


# --------------------------------------------------------------------------- put live


def put_live(deployment: Deployment, plan: Plan) -> LiveVersion:
    """Change the folder to the planned version while nothing runs in it."""
    root = deployment.root
    orchestrator = _require_orchestrator(deployment)
    with holds.only_deploy(root) as alone:
        if not alone:
            raise _under_way()
        _require_no_unfinished(root)
        _require_clean(deployment, plan.target)
        before = _folder_version(root)
        roles.forget(root)  # Of a deploy whose process was killed at its very end.
        hold = holds.place_hold(root, plan.target.label)
        held = _Held(root, hold.id, deployment.services)
        running = deployment.services.running()
        # Those that only start runs come back last, once the code is known to load.
        starters = set(orchestrator.services_starting_runs()) & running
        try:
            _wait_for_runs(deployment, orchestrator, held, starters)
        except BaseException:
            _release(deployment, orchestrator, held, starters)
            raise
        going = UnderWay(
            target=plan.target,
            current=before,
            running=tuple(sorted(running)),
            packages=plan.packages,
            settings=plan.settings,
        )
        holds.write_file(
            holds.deploy_dir(root) / _UNDER_WAY, json.dumps(asdict(going), indent=2) + "\n"
        )
        try:
            _change(deployment, orchestrator, held, plan.target, going, starters)
        except BaseException as exc:
            deployment.report(f"{plan.target.label} did not go live; returning to {before.label}")
            _undo(deployment, orchestrator, held, going, starters, exc)
            raise DeployError(
                f"{plan.target.label} did not go live, and {before.label} is live again:\n"
                f"{exc or type(exc).__name__}"
            ) from exc
        roles.forget(root)
        (root / holds.DEPLOY_DIR / _UNDER_WAY).unlink()
        live = _record(deployment, plan, before)
        _release(deployment, orchestrator, held, starters)
        return live


def finish_back(deployment: Deployment) -> LiveVersion:
    """Return to the version a deploy that stopped half-way was replacing."""
    root = deployment.root
    orchestrator = _require_orchestrator(deployment)
    with holds.only_deploy(root) as alone:
        if not alone:
            raise _under_way()
        going = unfinished(root)
        hold = holds.current_hold(root)
        if going is None:
            raise DeployError("No deploy stopped half-way here")
        if hold is None:
            hold = holds.place_hold(root, going.current.label)
        held = _Held(root, hold.id, deployment.services)
        starters = set(orchestrator.services_starting_runs()) & set(going.running)
        _undo(deployment, orchestrator, held, going, starters, None)
        return going.current


def drop_stale_hold(deployment: Deployment) -> bool:
    """End the hold of a deploy that was killed before it changed anything."""
    root = deployment.root
    orchestrator = _require_orchestrator(deployment)
    with holds.only_deploy(root) as alone:
        hold = holds.current_hold(root)
        if not alone or hold is None or unfinished(root) is not None:
            return False
        starters = set(orchestrator.services_starting_runs())
        held = _Held(root, hold.id, deployment.services)
        # Only a running stack had its starters stopped by the hold.
        _release(
            deployment, orchestrator, held, starters if deployment.services.can_ask() else set()
        )
        return True


def _wait_for_runs(
    deployment: Deployment,
    orchestrator: CodeDeployOrchestrator,
    held: _Held,
    starters: set[str],
) -> None:
    """Return once nothing runs and nothing new starts."""
    deadline = time.monotonic() + deployment.wait_seconds
    root = deployment.root
    # Commands first: one may still need the orchestrator to start its next run.
    _wait_until_empty(deployment, lambda: holds.running_commands(root), deadline)
    if not deployment.services.can_ask():
        return  # Nothing is up that could run anything.
    deployment.services.stop(starters)
    _wait_until_empty(deployment, lambda: orchestrator.hold_runs(held), deadline)


def _wait_until_empty(
    deployment: Deployment, running: Callable[[], Sequence[str]], deadline: float
) -> None:
    said: tuple[str, ...] = ()
    said_at = 0.0
    while names := tuple(running()):
        now = time.monotonic()
        if now > deadline:
            raise DeployError(
                f"Still running after {deployment.wait_seconds / 60:g} minutes, so nothing was "
                f"changed: {_listed(names)}",
                hint="run this again later, or wait longer with --wait-minutes",
            )
        if names != said or now - said_at > _SAY_AGAIN_SECONDS:
            deployment.report(f"Waiting for {_listed(names)}")
            said, said_at = names, now
        time.sleep(deployment.poll_seconds)


def _listed(names: Sequence[str]) -> str:
    return ", ".join(names[:5]) + (f" and {len(names) - 5} more" if len(names) > 5 else "")


def _switch(root: Path, version: LiveVersion) -> None:
    """Make the folder hold ``version``, on its branch when that still points at it."""
    where = ["--detach", version.commit]
    if version.branch and git(root, "rev-parse", f"refs/heads/{version.branch}") == version.commit:
        where = [version.branch]
    _git(root, "checkout", "--quiet", *where, "--", what=f"Changing to {version.label}")
    _use_its_secrets(root)


def _use_its_secrets(root: Path) -> None:
    """Put the readable secrets aside for a version that has them encrypted, or back."""
    from phlo.config.project_secrets import encrypted_secrets_path, plaintext_secrets_path

    readable = plaintext_secrets_path(root / ".phlo")
    aside = root / holds.DEPLOY_DIR / _SECRETS_ASIDE
    if encrypted_secrets_path(root / ".phlo").exists():
        if readable.exists():
            readable.replace(aside)
    elif aside.exists() and not readable.exists():
        readable.parent.mkdir(parents=True, exist_ok=True)
        aside.replace(readable)


def _change(
    deployment: Deployment,
    orchestrator: CodeDeployOrchestrator,
    held: _Held,
    target: LiveVersion,
    going: UnderWay,
    starters: set[str],
) -> None:
    root, services = deployment.root, deployment.services
    affected = (set(going.running) & services.with_project()) - starters
    added: set[str] = set()
    removed: set[str] = set()
    ending = set(affected)
    if going.settings:
        ours, theirs = (
            services.of_version(commit)
            for commit in (_git(root, "rev-parse", "HEAD", what="git").strip(), target.commit)
        )
        if ours and theirs:
            # An added service starts only next to others: the stack may be down.
            added = theirs - ours if going.running else set()
            removed = ours - theirs
            ending |= removed & services.running()
    if ending:
        deployment.report(f"Stopping {', '.join(sorted(ending))}")
        services.stop(ending)
    roles.set_aside(root)
    if git(root, "rev-parse", "HEAD") != target.commit:
        deployment.report(f"Changing the project's folder to {target.label}")
        roles.clear(root)
        _switch(root, target)
    roles.put_back(root, going.current.commit, target.commit)
    if going.packages:
        deployment.report("Installing its Python packages")
        _run([_uv(root), "sync", "--frozen"], cwd=root, what="Installing the packages")
    # Services with other settings change too, not only those with the project.
    starting = (set(going.running) - starters - removed | added) if going.settings else affected
    if starting:
        deployment.report(
            "Starting the services" if going.settings else f"Starting {_listed(sorted(starting))}"
        )
        services.apply(starting, packages=going.packages)
    if services.can_ask():
        deployment.report("Loading the project where it runs")
        assets = orchestrator.loaded_assets(held)
        deployment.report(f"Loaded {assets} asset{'' if assets == 1 else 's'}")


def _release(
    deployment: Deployment,
    orchestrator: CodeDeployOrchestrator,
    held: _Held,
    starters: set[str],
) -> None:
    """Let runs start again, whatever was held of them."""
    if deployment.services.can_ask():
        orchestrator.release_runs(held)
        deployment.services.start(starters)
    holds.lift_hold(deployment.root)


def _undo(
    deployment: Deployment,
    orchestrator: CodeDeployOrchestrator,
    held: _Held,
    going: UnderWay,
    starters: set[str],
    cause: BaseException | None,
) -> None:
    """Return to the version before; the hold stays when that fails too."""
    root = deployment.root
    try:
        roles.set_aside(root)
        # Files the failed version's services wrote over tracked ones are its own.
        _git(root, "reset", "--hard", "--quiet", what="Undoing the change")
        _change(deployment, orchestrator, held, going.current, going, starters)
    except Exception as exc:
        first = f"{going.target.label} did not go live:\n{cause}\n" if cause else ""
        raise DeployError(
            f"{first}Returning to {going.current.label} failed as well, so no run starts now:\n"
            f"{exc}",
            hint="fix what it names, then run phlo deploy --back",
        ) from exc
    roles.forget(root)
    (root / holds.DEPLOY_DIR / _UNDER_WAY).unlink(missing_ok=True)
    _release(deployment, orchestrator, held, starters)


def _record(deployment: Deployment, plan: Plan, folder: LiveVersion) -> LiveVersion:
    versions = read_versions(deployment.root)
    target = plan.target
    # At the time the hold ends, not when it was asked for: runs since then are its own.
    live = LiveVersion(target.commit, target.name, _now(), deployment.by, branch=target.branch)
    if plan.back:
        if versions.before and versions.before[-1].commit == target.commit:
            versions.before.pop()
    else:
        # What the folder held counts, even when git, not phlo, had put it there.
        replaced = versions.live if folder.commit == target.commit else folder
        if replaced is not None:
            versions.before.append(replaced)
    versions.live = live
    versions.log.append(
        {
            "version": live.name or live.commit,
            "commit": live.commit,
            "replaced": plan.current.commit,
            "at": live.at,
            "by": live.by,
            "back": plan.back,
        }
    )
    _write_versions(deployment.root, versions)
    return live
