#!/usr/bin/env python3
"""Publish the exact bytes a release build tested, resuming safely after a partial run.

The release workflow builds the release set once, runs the artifact golden
path against those bytes, and then calls ``publish`` on the pinned BOM. Each
step checks what is already public first:

* the ``v<version>`` tag is created only when missing, and must name the
  release commit;
* a PyPI file that already exists is skipped when its SHA-256 matches and
  stops the release when it differs; a new upload carries a PEP 740
  attestation signed by this workflow, checked before and after upload;
* an image tag that already exists must resolve to the tested digest;
* a GitHub release asset that already exists must carry the same digest.

So rerunning a failed release completes it forward and never republishes
different bytes. Any mismatch fails closed for a human to resolve.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

import github_api as github
import release_candidate_bom as bom_module

SIGNING_IDENTITY = (
    "https://github.com/phlohouse/phlo/.github/workflows/release-promotion.yml@refs/heads/main"
)
SIGNING_ISSUER = "https://token.actions.githubusercontent.com"
REPOSITORY_URL = f"https://github.com/{github.REPOSITORY}"
# Signs PEP 740 attestations with the workflow's ambient OIDC identity, as
# ``<file>.publish.attestation``. uv uploads an attestation only when it is
# among the files it is given, so both are passed explicitly.
PYPI_ATTESTATIONS = ["uvx", "--from", "pypi-attestations==0.0.31", "pypi-attestations"]
PYPI_SIMPLE = "https://pypi.org/simple/"
# Projects whose PyPI publisher names its own GitHub environment, ``pypi-<project>``.
# PyPI keeps one pending publisher per environment, so new projects need separate ones.
OWN_ENVIRONMENTS = Path(__file__).resolve().parents[1] / ".github/pypi-own-environments.json"
TOKEN_VARIABLES = (
    "UV_PUBLISH_TOKEN",
    "UV_PUBLISH_USERNAME",
    "UV_PUBLISH_PASSWORD",
    "PYPI_API_TOKEN",
)
# PyPI's JSON API can lag an upload by a few minutes.
PYPI_VISIBILITY_ATTEMPTS = 10
PYPI_VISIBILITY_DELAY_SECONDS = 30
# Reads right after a write (PyPI provenance, a new GitHub release) can briefly
# miss it; wait for it rather than fail a release that did publish.
READ_AFTER_WRITE_ATTEMPTS = 10
READ_AFTER_WRITE_DELAY_SECONDS = 15

Runner = Callable[[list[str]], str]
PypiFiles = Callable[[str, str], dict[str, tuple[str, str]]]


class PublishError(RuntimeError):
    """Public state differs from the tested bytes, or a publish step failed."""


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


def eventually[T](action: Callable[[], T], what: str) -> T:
    """Return ``action()``, retrying while a just-written public state is not readable yet."""
    for attempt in range(1, READ_AFTER_WRITE_ATTEMPTS + 1):
        try:
            return action()
        except PublishError as exc:
            if attempt == READ_AFTER_WRITE_ATTEMPTS:
                raise
            print(
                f"{what} not visible yet ({exc}); retrying in {READ_AFTER_WRITE_DELAY_SECONDS}s",
                flush=True,
            )
            _sleep(READ_AFTER_WRITE_DELAY_SECONDS)
    raise AssertionError("unreachable")


def run(command: list[str]) -> str:
    """Run one command, echoing it, and return its stdout."""
    print("+ " + " ".join(command), flush=True)
    result = subprocess.run(command, check=False, capture_output=True, text=True)
    if result.returncode:
        raise PublishError(
            f"{command[0]} failed ({result.returncode}): {result.stderr.strip() or result.stdout.strip()}"
        )
    return result.stdout


class DryRun:
    """Run only read-only commands; print the publishing commands instead."""

    dry_run = True

    def __call__(self, command: list[str]) -> str:
        read_only = command[:2] == ["git", "ls-remote"] or (
            command[:2] == ["gh", "api"] and "--method" not in command
        )
        if read_only:
            return run(command)
        print("would run: " + " ".join(command), flush=True)
        return ""


def _dry(runner: Runner) -> bool:
    return getattr(runner, "dry_run", False)


def pypi_files(project: str, version: str) -> dict[str, tuple[str, str]]:
    """Return {filename: (sha256, url)} for one PyPI release, empty when unpublished."""
    return bom_module._pypi_release_files(project, version, allow_missing=True)


def pypi_project_exists(project: str) -> bool:
    """True when PyPI has the project at all, whatever its versions."""
    url = f"https://pypi.org/pypi/{project}/json"
    # reason: fixed https PyPI URL; only the project name varies.
    request = urllib.request.Request(url, method="HEAD")
    try:
        # reason: same fixed https PyPI URL as above.
        with urllib.request.urlopen(request, timeout=30):
            return True
    except urllib.error.HTTPError as exc:
        exc.close()
        if exc.code == 404:
            return False
        raise PublishError(f"could not query PyPI for {project}: HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise PublishError(f"could not query PyPI for {project}: {exc.reason}") from exc


def is_release_merge(sha: str) -> bool:
    """True only for the exact merge commit of the ReleaseX release PR into main."""
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise PublishError("release commit must be a full lowercase SHA")
    return github.merged_release_pr(sha) is not None


class Release:
    """One pinned release set: the BOM and the staged distribution files."""

    def __init__(self, candidate: Path, *, rehearsal: bool | None = False) -> None:
        """Load a release BOM; ``rehearsal=True`` needs a rehearsal BOM, ``None`` takes either."""
        provenance = json.loads((candidate / "provenance.json").read_text(encoding="utf-8"))
        if rehearsal is not None and provenance.get("rehearsal", False) is not rehearsal:
            raise PublishError(
                "signing rehearsal needs a rehearsal BOM"
                if rehearsal
                else "refusing to publish a rehearsal BOM"
            )
        self.bom = bom_module.load_bom(candidate / "bom.json")
        self.bom_path = candidate / "bom.json"
        self.upload_dir = candidate.parent / "pypi-upload"
        self.commit = str(self.bom["release_commit"])
        if provenance.get("candidate_sha") != self.commit:
            raise PublishError("provenance and BOM name different commits")
        self.version = next(
            str(artifact["version"])
            for artifact in self.bom["artifacts"]
            if artifact["kind"] == bom_module.KIND_SOURCE
        )
        self.tag = f"v{self.version}"
        staged = bom_module.verify_staged_distributions(self.bom, candidate)
        self.files = {bom_module.file_sha256(path): path for path in staged}
        self.distributions = [
            artifact
            for artifact in self.bom["artifacts"]
            if artifact["kind"] in (bom_module.KIND_SDIST, bom_module.KIND_WHEEL)
        ]
        self.images = [
            artifact
            for artifact in self.bom["artifacts"]
            if artifact["kind"] == bom_module.KIND_FIRST_PARTY_IMAGE
        ]
        if not self.distributions or not self.images:
            raise PublishError("BOM has no distributions or no first-party images")

    def path(self, artifact: dict[str, object]) -> Path:
        return self.files[str(artifact["digest"])]


def publish_tag(release: Release, runner: Runner) -> None:
    """Create the release tag on the release commit, or accept an identical one."""
    output = runner(
        ["git", "ls-remote", "origin", f"refs/tags/{release.tag}", f"refs/tags/{release.tag}^{{}}"]
    )
    refs = dict(line.split()[::-1] for line in output.splitlines() if line.strip())
    existing = refs.get(f"refs/tags/{release.tag}^{{}}", refs.get(f"refs/tags/{release.tag}"))
    if existing == release.commit:
        print(f"{release.tag} already names {release.commit}")
        return
    if existing:
        raise PublishError(f"{release.tag} names {existing}, not release commit {release.commit}")
    runner(["git", "tag", release.tag, release.commit])
    runner(["git", "push", "origin", f"refs/tags/{release.tag}"])


def missing_pypi_files(release: Release, files: PypiFiles) -> list[Path]:
    """Return staged files PyPI lacks; stop on any public file with different bytes."""
    published: dict[tuple[str, str], dict[str, tuple[str, str]]] = {}
    missing = []
    for artifact in release.distributions:
        key = (str(artifact["name"]), str(artifact["version"]))
        if key not in published:
            published[key] = files(*key)
        path = release.path(artifact)
        public = published[key].get(path.name)
        if public is None:
            missing.append(path)
        elif public[0] != artifact["digest"]:
            raise PublishError(f"PyPI {path.name} differs from the tested bytes")
    return missing


def own_environment_projects() -> list[str]:
    """Return the projects that upload from their own ``pypi-<project>`` environment."""
    return json.loads(OWN_ENVIRONMENTS.read_text(encoding="utf-8"))


def of_project(release: Release, paths: list[Path], project: str) -> list[Path]:
    """Return the files among ``paths`` that belong to one project."""
    own = {release.path(item) for item in release.distributions if item["name"] == project}
    return [path for path in paths if path in own]


def verify_pypi(
    release: Release,
    files: PypiFiles,
    *,
    project: str | None = None,
    attempts: int = PYPI_VISIBILITY_ATTEMPTS,
    delay: float = PYPI_VISIBILITY_DELAY_SECONDS,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Wait for every staged file, or one project's, to be public with the tested digest."""
    for attempt in range(1, attempts + 1):
        missing = missing_pypi_files(release, files)
        if project is not None:
            missing = of_project(release, missing, project)
        if not missing:
            return
        if attempt < attempts:
            print(f"PyPI does not list {len(missing)} files yet; retrying in {delay}s", flush=True)
            sleep(delay)
    raise PublishError(f"PyPI still does not list: {', '.join(path.name for path in missing)}")


def stage_uploads(release: Release, paths: list[Path]) -> list[Path]:
    """Copy files to upload into a fresh directory, so their attestations sit beside them.

    The candidate directory must hold only BOM files, so attestations never go there.
    """
    shutil.rmtree(release.upload_dir, ignore_errors=True)
    release.upload_dir.mkdir(parents=True)
    staged = []
    for path in paths:
        target = release.upload_dir / path.name
        shutil.copyfile(path, target)
        staged.append(target)
    return staged


def new_pypi_projects(release: Release) -> list[str]:
    """Return release-set projects PyPI has never seen, which need a pending publisher."""
    return sorted(
        {
            str(artifact["name"])
            for artifact in release.distributions
            if not pypi_project_exists(str(artifact["name"]))
        }
    )


def sign_distributions(runner: Runner, uploads: list[Path], identity: str) -> None:
    """Write a PEP 740 attestation beside each upload, then check it names ``identity``."""
    paths = list(map(str, uploads))
    runner([*PYPI_ATTESTATIONS, "sign", *paths])
    runner([*PYPI_ATTESTATIONS, "verify", "attestation", "--identity", identity, *paths])


def upload_to_pypi(
    release: Release,
    runner: Runner,
    files: PypiFiles,
    missing: list[Path],
    *,
    project: str | None = None,
) -> None:
    """Upload files attested and through trusted publishing, then verify what is public."""
    refuse_token_credentials()
    if missing and not _dry(runner) and not os.environ.get("ACTIONS_ID_TOKEN_REQUEST_URL"):
        # Without it, signing would fall back to an interactive browser sign-in.
        raise PublishError("PyPI publication needs the workflow's OIDC token (id-token: write)")
    if missing:
        uploads = stage_uploads(release, missing)
        sign_distributions(runner, uploads, SIGNING_IDENTITY)
        runner(
            [
                "uv",
                "publish",
                "--trusted-publishing",
                "always",
                "--check-url",
                PYPI_SIMPLE,
                *map(str, uploads),
                *(f"{upload}.publish.attestation" for upload in uploads),
            ]
        )
    else:
        print("every distribution is already on PyPI with the tested digest")
    if _dry(runner):
        return
    verify_pypi(release, files, project=project)
    for path in missing:
        command = [
            *PYPI_ATTESTATIONS,
            "verify",
            "pypi",
            "--repository",
            REPOSITORY_URL,
            f"pypi:{path.name}",
        ]
        eventually(lambda command=command: runner(command), f"PyPI provenance for {path.name}")


def refuse_unlisted_new_projects(release: Release) -> None:
    """Stop before any upload when a new project has no environment of its own."""
    unlisted = sorted(set(new_pypi_projects(release)) - set(own_environment_projects()))
    if unlisted:
        raise PublishError(
            f"new to PyPI but not in {OWN_ENVIRONMENTS.name} (see RELEASING.md): "
            f"{', '.join(unlisted)}"
        )


def publish_project(release: Release, project: str, runner: Runner, files: PypiFiles) -> None:
    """Upload one project from its own environment, skipping files already public."""
    if project not in own_environment_projects():
        raise PublishError(f"{project} is not in {OWN_ENVIRONMENTS.name}")
    if not any(item["name"] == project for item in release.distributions):
        raise PublishError(f"{project} is in {OWN_ENVIRONMENTS.name} but not in the release set")
    refuse_unlisted_new_projects(release)
    missing = of_project(release, missing_pypi_files(release, files), project)
    upload_to_pypi(release, runner, files, missing, project=project)


def refuse_token_credentials() -> None:
    """Stop when the environment holds a PyPI token: uploads use trusted publishing."""
    if any(os.environ.get(name) for name in TOKEN_VARIABLES):
        raise PublishError("PyPI publication uses trusted publishing, not token credentials")


def selected_projects(names: list[str]) -> list[str]:
    """Return ``names``, or every project with its own environment when there are none."""
    own = own_environment_projects()
    unlisted = sorted(set(names) - set(own))
    if unlisted:
        raise PublishError(f"not in {OWN_ENVIRONMENTS.name}: {', '.join(unlisted)}")
    return names or own


def write_empty_package(project: str, directory: Path) -> None:
    """Write a package with metadata and no code, which only holds the project's place."""
    summary = f"Holds the place of {project}, whose first release comes with the next phlo release"
    (directory / "README.md").write_text(
        f"# {project}\n\n{summary}. This version is empty.\n\n"
        f"See [phlo]({REPOSITORY_URL}) for what phlo is.\n",
        encoding="utf-8",
    )
    (directory / "pyproject.toml").write_text(
        f"""\
[build-system]
build-backend = "setuptools.build_meta"
requires = ["setuptools>=84.2.1"]

[project]
name = "{project}"
version = "0.0.0"
description = "{summary}"
readme = "README.md"
requires-python = ">=3.12"
license = "AGPL-3.0-or-later"
authors = [{{ name = "phlo Team", email = "team@phlo.dev" }}]
urls = {{ Repository = "{REPOSITORY_URL}" }}

[tool.setuptools]
py-modules = []
""",
        encoding="utf-8",
    )


def require_project(project: str) -> None:
    """Stop when PyPI does not show the project."""
    if not pypi_project_exists(project):
        raise PublishError(f"PyPI has no {project}")


def create_project(project: str, runner: Runner) -> None:
    """Create one project on PyPI with an empty 0.0.0, unless PyPI already has it.

    Its pending publisher becomes the project's publisher, so a release can then upload it.
    """
    selected_projects([project])
    refuse_token_credentials()
    if pypi_project_exists(project):
        print(f"PyPI already has {project}")
        return
    with tempfile.TemporaryDirectory() as temporary:
        source, dist = Path(temporary) / "source", Path(temporary) / "dist"
        source.mkdir()
        write_empty_package(project, source)
        runner(["uv", "build", "--wheel", "--out-dir", str(dist), str(source)])
        wheel = dist / f"{project.replace('-', '_')}-0.0.0-py3-none-any.whl"
        runner(["uv", "publish", "--trusted-publishing", "always", str(wheel)])
    # Wait until PyPI shows it, so that a second run skips it.
    eventually(lambda: require_project(project), f"PyPI project {project}")


def publish_pypi(release: Release, runner: Runner, files: PypiFiles) -> None:
    """Upload every file PyPI lacks, once projects with their own environment are public."""
    missing = missing_pypi_files(release, files)
    own = own_environment_projects()
    waiting = [project for project in own if of_project(release, missing, project)]
    if _dry(runner):
        new = new_pypi_projects(release)
        if new:
            print(
                "first upload to PyPI, so each needs a pending publisher "
                f"(see RELEASING.md) before release: {', '.join(new)}",
                flush=True,
            )
        for project in waiting:
            print(f"from environment pypi-{project}:", flush=True)
            upload_to_pypi(release, runner, files, of_project(release, missing, project))
    elif waiting:
        raise PublishError(f"not on PyPI from their own environments: {', '.join(waiting)}")
    if not _dry(runner):
        refuse_unlisted_new_projects(release)
    separate = {path for project in own for path in of_project(release, missing, project)}
    upload_to_pypi(release, runner, files, [path for path in missing if path not in separate])


def _remote_digest(reference: str) -> str | None:
    try:
        return bom_module.resolve_image_digest(reference)
    except bom_module.BomError as exc:
        if any(text in str(exc).lower() for text in ("manifest unknown", "not found")):
            return None
        raise


def publish_images(
    release: Release,
    runner: Runner,
    resolve: Callable[[str], str | None] = _remote_digest,
) -> None:
    """Tag each tested image digest with the version, then sign and verify it."""
    for image in release.images:
        name, digest = str(image["name"]), str(image["digest"])
        target = f"{name}:{release.version}"
        existing = resolve(target)
        if existing is None:
            runner(
                [
                    "docker",
                    "buildx",
                    "imagetools",
                    "create",
                    "--prefer-index=false",
                    "-t",
                    target,
                    f"{name}@{digest}",
                ]
            )
            if _dry(runner):
                runner(["cosign", "sign", "--yes", f"{name}@{digest}"])
                continue
            existing = resolve(target)
        if existing != digest:
            raise PublishError(f"{target} resolves to {existing}, not the tested {digest}")
        sign_image(runner, f"{name}@{digest}", SIGNING_IDENTITY)


def sign_image(runner: Runner, reference: str, identity: str) -> None:
    """Keyless-sign one image digest unless ``identity`` already signed it, then verify."""
    verify = [
        "cosign",
        "verify",
        "--certificate-identity",
        identity,
        "--certificate-oidc-issuer",
        SIGNING_ISSUER,
        reference,
    ]
    try:
        runner(verify)
        print(f"{reference} is already signed by this workflow")
    except PublishError:
        runner(["cosign", "sign", "--yes", reference])
        runner(verify)


def rehearse_signing(candidate: Path, identity: str, runner: Runner = run) -> None:
    """Sign and verify a rehearsal set exactly as publishing does, under the rehearsal identity.

    Nothing is uploaded to PyPI and no image is tagged; the signatures name the
    rehearsal workflow, which release verification never accepts.
    """
    if not identity.startswith(f"{REPOSITORY_URL}/.github/workflows/release-rehearsal.yml@"):
        raise PublishError(f"signing rehearsal must run as release-rehearsal.yml, not {identity}")
    if not os.environ.get("ACTIONS_ID_TOKEN_REQUEST_URL"):
        raise PublishError("signing rehearsal needs the workflow's OIDC token (id-token: write)")
    release = Release(candidate, rehearsal=True)
    sign_distributions(runner, stage_uploads(release, list(release.files.values())), identity)
    for image in release.images:
        sign_image(runner, f"{image['name']}@{image['digest']}", identity)
    print(
        f"Rehearsed signing {len(release.files)} distributions and "
        f"{len(release.images)} images as {identity}",
        flush=True,
    )


def _github_release(release: Release, runner: Runner) -> dict[str, object] | None:
    pages = json.loads(
        runner(
            [
                "gh",
                "api",
                "--paginate",
                "--slurp",
                f"repos/{github.REPOSITORY}/releases?per_page=100",
            ]
        )
    )
    return next((item for page in pages for item in page if item["tag_name"] == release.tag), None)


def _visible_release(release: Release, runner: Runner) -> dict[str, object]:
    current = _github_release(release, runner)
    if current is None:
        raise PublishError(f"created release {release.tag} is not visible")
    return current


def _release_with_assets(
    release: Release, runner: Runner, assets: dict[str, tuple[Path, str]]
) -> dict[str, object]:
    current = _visible_release(release, runner)
    uploaded = {asset["name"]: asset.get("digest") for asset in current.get("assets", [])}
    for name, (_, digest) in assets.items():
        if uploaded.get(name) != f"sha256:{digest}":
            raise PublishError(f"release asset {name} is missing or has the wrong digest")
    return current


def publish_github_release(release: Release, runner: Runner, notes: Path) -> None:
    """Create the GitHub release with the BOM and distributions, then publish it."""
    assets = {release.bom_path.name: (release.bom_path, bom_module.file_sha256(release.bom_path))}
    for digest, path in release.files.items():
        assets[path.name] = (path, digest)
    current = _github_release(release, runner)
    if current is None:
        runner(
            [
                "gh",
                "release",
                "create",
                release.tag,
                "--repo",
                github.REPOSITORY,
                "--verify-tag",
                "--draft",
                "--title",
                release.tag,
                "--notes-file",
                str(notes),
            ]
        )
        if _dry(runner):
            return
        current = eventually(lambda: _visible_release(release, runner), f"release {release.tag}")
    existing = {asset["name"]: asset.get("digest") for asset in current["assets"]}
    for name, (path, digest) in sorted(assets.items()):
        if name not in existing:
            runner(["gh", "release", "upload", release.tag, str(path), "--repo", github.REPOSITORY])
        elif existing[name] != f"sha256:{digest}":
            raise PublishError(f"release asset {name} differs from the tested bytes")
    if _dry(runner):
        return
    current = eventually(
        lambda: _release_with_assets(release, runner, assets), f"release {release.tag} assets"
    )
    if current and current.get("draft"):
        runner(["gh", "release", "edit", release.tag, "--repo", github.REPOSITORY, "--draft=false"])


def release_notes(release: Release, changelog: Path, output: Path) -> Path:
    """Write the changelog section for this version, failing when there is none."""
    text = changelog.read_text(encoding="utf-8")
    heading = re.compile(rf"^## \[phlo {re.escape(release.version)}(?=[\s\]]).*$", re.MULTILINE)
    match = heading.search(text)
    if match is None:
        raise PublishError(f"{changelog} has no section for {release.version}")
    following = re.search(r"^## ", text[match.end() :], re.MULTILINE)
    end = match.end() + following.start() if following else len(text)
    output.write_text(text[match.end() : end].strip() + "\n", encoding="utf-8")
    return output


def publish(candidate: Path, changelog: Path, *, dry_run: bool = False) -> None:
    """Run every publish step in order; each one is safe to repeat."""
    # A dry run changes nothing, so it may plan a rehearsal set as if it were the release.
    release = Release(candidate, rehearsal=None if dry_run else False)
    notes = release_notes(release, changelog, candidate.parent / "release-notes.md")
    runner: Runner = DryRun() if dry_run else run
    print(
        f"{'Planning' if dry_run else 'Publishing'} {release.tag} from {release.commit}", flush=True
    )
    publish_tag(release, runner)
    publish_pypi(release, runner, pypi_files)
    publish_images(release, runner)
    publish_github_release(release, runner, notes)
    if dry_run:
        return
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with Path(summary).open("a", encoding="utf-8") as handle:
            handle.write(
                f"Published {release.tag}: {len(release.distributions)} distributions, "
                f"{len(release.images)} signed images.\n"
            )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    select = commands.add_parser("select", help="Print release=true when SHA is a release merge.")
    select.add_argument("--sha", required=True)
    select.add_argument(
        "--require",
        action="store_true",
        help="Fail instead of printing release=false (manual dispatch).",
    )
    own = commands.add_parser(
        "own-environments", help="Print the projects that upload from their own environment."
    )
    own.add_argument("projects", nargs="*", help="Print only these, and refuse any other.")
    create = commands.add_parser(
        "create-project", help="Create a project on PyPI with an empty 0.0.0."
    )
    create.add_argument("--project", required=True)
    tag_command = commands.add_parser(
        "tag", help="Create the release tag, or stop if it names another commit."
    )
    tag_command.add_argument("--candidate", type=Path, required=True)
    tag_command.add_argument("--changelog", type=Path, default=Path("CHANGELOG.md"))
    project_command = commands.add_parser(
        "publish-project", help="Upload one project from its own environment."
    )
    project_command.add_argument("--candidate", type=Path, required=True)
    project_command.add_argument("--project", required=True)
    publish_command = commands.add_parser("publish", help="Publish a pinned release BOM.")
    publish_command.add_argument("--candidate", type=Path, required=True)
    publish_command.add_argument("--changelog", type=Path, default=Path("CHANGELOG.md"))
    publish_command.add_argument(
        "--dry-run",
        action="store_true",
        help="Read public state and print what a (re)run would publish; change nothing.",
    )
    rehearse = commands.add_parser(
        "rehearse-signing",
        help="Sign and verify a rehearsal BOM under the rehearsal workflow identity.",
    )
    rehearse.add_argument("--candidate", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "rehearse-signing":
            workflow_ref = os.environ.get("GITHUB_WORKFLOW_REF", "")
            rehearse_signing(args.candidate, f"https://github.com/{workflow_ref}")
        elif args.command == "select":
            selected = is_release_merge(args.sha)
            if args.require and not selected:
                raise PublishError(f"{args.sha} is not the merge commit of a ReleaseX release PR")
            print(f"release={'true' if selected else 'false'}")
        elif args.command == "own-environments":
            print(f"projects={json.dumps(selected_projects(args.projects))}")
        elif args.command == "create-project":
            create_project(args.project, run)
        elif args.command == "tag":
            release = Release(args.candidate)
            # A changelog without this version stops the release here, before anything is public.
            release_notes(release, args.changelog, args.candidate.parent / "release-notes.md")
            publish_tag(release, run)
        elif args.command == "publish-project":
            publish_project(Release(args.candidate), args.project, run, pypi_files)
        else:
            publish(args.candidate, args.changelog, dry_run=args.dry_run)
    except (PublishError, bom_module.BomError) as exc:
        print(f"release publish: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
