#!/usr/bin/env python3
"""Lived-in project lane: a phlo project that has been used, edited and regenerated.

Every other lane proves a fresh project from a checkout. Real projects are
different: phlo and every package come from wheels, the stack runs hardened
(``--secure``), people edit ``phlo.yaml``, their dbt profile and generated
files, and they re-run ``phlo services init``, ``services add`` and ``remove``
and ``phlo upgrade plan`` over months. The field report behind issues
#1534-#1542 was all bugs of that kind, and fresh-checkout lanes missed every
one of them. This lane lives that life as the host user (never root) and then
checks that:

* nothing the user wrote was lost (phlo.yaml comments and settings, a dbt
  profile they took over, a hand edit to a generated file is kept aside);
* nothing in the project became owned by another user (an exec into the
  orchestrator as root, say);
* no generated secret leaked into container configuration, the generated
  Compose file or container logs;
* the hardening asked for is really on: every Postgres client verifies TLS,
  Trino refuses anonymous queries, the security advisor agrees.

Every problem found is collected, so one run reports all of them. Run it from
the repository root: ``python3 scripts/lived_in_project.py [--keep-project]``.
It needs Docker and uv, and builds the stack's images from the local wheels.
Behind a TLS-inspecting proxy, ``PHLO_LIVE_CA_CERTS`` names a directory of
``*.crt`` files copied into the project's ``.phlo/certs`` so image builds
trust it.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import time
import tomllib
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass, field
from pathlib import Path

_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

# reason: imported after the script directory is put on sys.path above.
from golden_path_common import read_project_env, settings_env_path  # noqa: E402

# The services this lane starts: the API profile (orchestrator, query engine,
# catalog, object store, API, Observatory) plus the Postgres-facing tools that
# the field report found running without TLS or sign-in.
ADDED_SERVICES = ("pgweb", "postgrest", "hasura", "postgres-exporter")
# A service added and then removed again, to prove the round trip keeps edits.
ROUND_TRIP_SERVICE = "grafana"
USER_NOTE = "# Lived-in lane: the team's note about this project, which phlo must keep."
POLICY_NOTE = "# Lived-in lane: who may read what, agreed with the data owners."
USER_SETTING = ("LIVED_IN_TEAM_SETTING", "kept-by-phlo")
PROFILE_NOTE = "# Lived-in lane: tuned by hand, phlo must keep this profile."
# Shortest generated value treated as a secret when looking for leaks.
MIN_SECRET_LENGTH = 12
READY_TIMEOUT_SECONDS = 900


@dataclass
class Lane:
    """Paths of one run and the problems it found."""

    repo_root: Path
    root: Path
    project_name: str
    problems: list[str] = field(default_factory=list)
    evidence: dict[str, object] = field(default_factory=dict)

    @property
    def wheelhouse(self) -> Path:
        return self.root / "wheelhouse"

    @property
    def operator_env(self) -> Path:
        return self.root / "operator-env"

    @property
    def phlo(self) -> Path:
        return self.operator_env / "bin" / "phlo"

    @property
    def python(self) -> Path:
        return self.operator_env / "bin" / "python"

    @property
    def project(self) -> Path:
        return self.root / self.project_name

    @property
    def phlo_dir(self) -> Path:
        return self.project / ".phlo"

    def problem(self, message: str) -> None:
        print(f"PROBLEM: {message}", flush=True)
        self.problems.append(message)


def run(
    args: list[str],
    *,
    cwd: Path,
    check: bool = True,
    capture: bool = False,
    timeout: float | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run one command, echoing it; capture output when asked."""
    print(f"+ {' '.join(args)}", flush=True)
    return subprocess.run(
        args,
        cwd=cwd,
        check=check,
        text=True,
        capture_output=capture,
        timeout=timeout,
        env=env,
    )


def phlo(lane: Lane, *args: str, check: bool = True, capture: bool = False, timeout=None, env=None):
    """Run the operator's installed ``phlo`` in the project."""
    return run(
        [str(lane.phlo), *args],
        cwd=lane.project,
        check=check,
        capture=capture,
        timeout=timeout,
        env=env,
    )


# --- install every package from wheels ------------------------------------------------------


def workspace_packages(repo_root: Path) -> list[str]:
    """Every workspace package name: phlo and each package under packages/."""
    names = ["phlo"]
    for pyproject in sorted((repo_root / "packages").glob("*/pyproject.toml")):
        project = tomllib.loads(pyproject.read_text(encoding="utf-8")).get("project", {})
        if project.get("name"):
            names.append(str(project["name"]))
    return names


def install_everything(lane: Lane) -> None:
    """Build every wheel and install all of them, as a user installing from PyPI would."""
    lane.wheelhouse.mkdir(parents=True)
    run(
        ["uv", "build", "--all-packages", "--wheel", "--out-dir", str(lane.wheelhouse)],
        cwd=lane.repo_root,
    )
    constraints = lane.wheelhouse / "constraints.txt"
    run(
        [
            "uv",
            "export",
            "--all-packages",
            "--no-dev",
            "--locked",
            "--no-emit-workspace",
            "--no-hashes",
            "--output-file",
            str(constraints),
        ],
        cwd=lane.repo_root,
    )
    run(["uv", "venv", str(lane.operator_env), "--python", "3.12"], cwd=lane.repo_root)
    packages = workspace_packages(lane.repo_root)
    lane.evidence["packages"] = packages
    install = ["uv", "pip", "install", "--python", str(lane.python)]
    run(
        [*install, "--constraint", str(constraints), "--find-links", str(lane.wheelhouse)]
        + packages,
        cwd=lane.repo_root,
    )
    # A same-named release on PyPI must never stand in for a local wheel.
    run(
        [*install, "--no-index", "--no-deps", "--reinstall", "--find-links", str(lane.wheelhouse)]
        + packages,
        cwd=lane.repo_root,
    )


# --- live in the project ---------------------------------------------------------------------


def create_project(lane: Lane) -> None:
    """``phlo init``, then the user's own note and setting in phlo.yaml."""
    # The dbt-ready template: users of the default stack transform with dbt.
    run([str(lane.phlo), "init", lane.project_name, "--template", "basic"], cwd=lane.root)
    config = lane.project / "phlo.yaml"
    name, value = USER_SETTING
    config.write_text(
        config.read_text(encoding="utf-8").rstrip("\n")
        + f"\n\n{USER_NOTE}\nenv:\n  {name}: {value}  # set by the team\n",
        encoding="utf-8",
    )
    lane.evidence["phlo_yaml_comments_at_start"] = _comment_lines(config)


def configure_hardened_stack(lane: Lane) -> None:
    """Hardened stack from local wheels, with the Postgres-facing tools added."""
    phlo(lane, "services", "init", "--secure", "--profile", "api")
    wheelhouse = lane.phlo_dir / "wheelhouse"
    shutil.copytree(lane.wheelhouse, wheelhouse)
    env_local = settings_env_path(lane.phlo_dir)
    with env_local.open("a", encoding="utf-8") as stream:
        stream.write("\nPHLO_WHEELHOUSE=wheelhouse\n")
    for service in ADDED_SERVICES:
        phlo(lane, "services", "add", service, "--no-start")
    extra_certs = os.environ.get("PHLO_LIVE_CA_CERTS")
    if extra_certs:
        # Behind a TLS-inspecting proxy, image builds must trust its CA too.
        certs = lane.phlo_dir / "certs"
        certs.mkdir(parents=True, exist_ok=True)
        for cert in sorted(Path(extra_certs).glob("*.crt")):
            shutil.copy2(cert, certs / f"proxy-{cert.name}")


def start_stack(lane: Lane) -> None:
    phlo(
        lane,
        "services",
        "start",
        # A plain start brings up every service the project enabled, profile
        # services included; `--profile api` would start only that profile.
        "--build",
        "--ready-timeout",
        str(READY_TIMEOUT_SECONDS),
        timeout=READY_TIMEOUT_SECONDS + 1800,
    )


def take_over_dbt_profile(lane: Lane) -> Path | None:
    """Let phlo write the dbt profile, then take it over the way users do."""
    result = phlo(lane, "dbt", "compile", check=False, capture=True, timeout=1800)
    if result.returncode != 0:
        lane.problem(f"phlo dbt compile failed in a fresh project:\n{_tail(result)}")
        return None
    profiles = sorted(lane.project.glob("workflows/transforms/**/profiles/profiles.yml"))
    if not profiles:
        lane.problem("phlo dbt compile wrote no profiles.yml under workflows/transforms")
        return None
    profile = profiles[0]
    lines = profile.read_text(encoding="utf-8").splitlines()
    # Without phlo's marker the file is the user's (#1541).
    kept = [line for line in lines if "phlo" not in line.lower() or not line.startswith("#")]
    profile.write_text("\n".join([PROFILE_NOTE, *kept]) + "\n", encoding="utf-8")
    return profile


def edit_generated_file(lane: Lane) -> Path | None:
    """Hand-edit one generated service file, as users do before learning the setting."""
    baseline = lane.phlo_dir / "upgrade-baseline.json"
    try:
        files = json.loads(baseline.read_text(encoding="utf-8")).get("files", {})
    except (OSError, ValueError):
        lane.problem(".phlo/upgrade-baseline.json is missing after services init")
        return None
    # A service file `services init --force` regenerates; the authorization
    # files and the Compose file are not service files.
    skipped = ("access/", ".phlo/overrides/", ".phlo/docker-compose.yml")
    for relative in sorted(files):
        path = lane.project / relative
        if relative.startswith(skipped) or not relative.startswith(".phlo/"):
            continue
        if path.suffix in (".properties", ".conf", ".yml", ".yaml") and path.is_file():
            with path.open("a", encoding="utf-8") as stream:
                stream.write("\n# Lived-in lane: a hand edit\n")
            return path
    lane.problem("no generated service file to hand-edit was recorded in the baseline")
    return None


def edit_policies(lane: Lane) -> Path | None:
    """Write a note into the authorization policies, which are the user's to edit."""
    path = lane.project / "access" / "policies.yaml"
    if not path.is_file():
        return None
    path.write_text(f"{POLICY_NOTE}\n{path.read_text(encoding='utf-8')}", encoding="utf-8")
    return path


def regenerate(lane: Lane, edited: Path | None, policies: Path | None) -> None:
    """Re-run the commands people re-run, and check nothing they wrote was lost."""
    config = lane.project / "phlo.yaml"
    steps: list[tuple[str, ...]] = [
        ("services", "init"),
        ("services", "add", ROUND_TRIP_SERVICE, "--no-start"),
        ("services", "remove", ROUND_TRIP_SERVICE, "--keep-running", "--yes"),
        ("services", "init", "--force", "--secure", "--profile", "api"),
        ("upgrade", "plan"),
    ]
    for step in steps:
        lock = lane.project / "uv.lock"
        env = None
        if step[0] == "upgrade":
            # When a package from outside this repository has a newer release, the
            # plan installs phlo again with uv. That must find the local wheels,
            # not the release on PyPI with the same version.
            env = {**os.environ, "UV_FIND_LINKS": str(lane.wheelhouse)}
            # `phlo upgrade` needs the lock users keep. This lane's packages are
            # local wheels, which image builds cannot read from a lock, so the
            # lock exists only while the plan runs.
            run(["uv", "lock"], cwd=lane.project, env=env)
        result = phlo(lane, *step, check=False, capture=True, timeout=900, env=env)
        lock.unlink(missing_ok=True)
        # On the latest phlo already, `upgrade plan` reports there is nothing to do.
        if result.returncode != 0 and "nothing to upgrade" not in result.stdout + result.stderr:
            lane.problem(f"`phlo {' '.join(step)}` failed:\n{_tail(result)}")
        _check_phlo_yaml(lane, config, after=" ".join(step))
        if policies is not None and POLICY_NOTE not in policies.read_text(encoding="utf-8"):
            lane.problem(f"`phlo {' '.join(step)}` deleted the user's note from {policies.name}")
    kept = lane.phlo_dir / "replaced-edits"
    if edited is not None and not any(kept.rglob(edited.name)):
        lane.problem(
            f"`services init --force` replaced the hand edit to {edited.relative_to(lane.project)} "
            "without keeping a copy under .phlo/replaced-edits"
        )


def _check_phlo_yaml(lane: Lane, config: Path, *, after: str) -> None:
    text = config.read_text(encoding="utf-8")
    if USER_NOTE not in text:
        lane.problem(f"`phlo {after}` deleted the user's comment from phlo.yaml")
    name, value = USER_SETTING
    if f"{name}: {value}" not in text:
        lane.problem(f"`phlo {after}` lost the user's env setting {name} from phlo.yaml")
    start = lane.evidence.get("phlo_yaml_comments_at_start")
    missing = [line for line in start if line not in text] if isinstance(start, list) else []
    if missing:
        lane.problem(
            f"`phlo {after}` dropped {len(missing)} comment line(s) from phlo.yaml, "
            f"first: {missing[0]!r}"
        )


def check_profile_kept(lane: Lane, profile: Path | None) -> None:
    if profile is None:
        return
    result = phlo(lane, "dbt", "compile", check=False, capture=True, timeout=1800)
    if result.returncode != 0:
        lane.problem(f"phlo dbt compile failed with the user's own profile:\n{_tail(result)}")
    if PROFILE_NOTE not in profile.read_text(encoding="utf-8"):
        lane.problem(f"phlo dbt compile overwrote the user's {profile.relative_to(lane.project)}")


# --- checks on the running stack ------------------------------------------------------------


def check_ownership(lane: Lane, *, when: str) -> None:
    """Every file in the project belongs to the user running phlo."""
    uid = os.getuid()
    foreign: list[str] = []
    for path in [lane.project, *lane.project.rglob("*")]:
        try:
            owner = path.lstat().st_uid
        except OSError:
            continue
        if owner != uid:
            foreign.append(f"{path.relative_to(lane.project)} (uid {owner})")
    lane.evidence[f"foreign_owned_{when}"] = foreign[:50]
    if foreign:
        lane.problem(
            f"{len(foreign)} project path(s) are not owned by the host user {when}, "
            f"first: {', '.join(foreign[:5])}"
        )


def _secrets(lane: Lane) -> dict[str, str]:
    values = read_project_env(lane.phlo_dir, [str(lane.phlo)])
    return {
        name: value
        for name, value in values.items()
        if len(value) >= MIN_SECRET_LENGTH
        # A *_FILE(S) setting names where a secret is mounted, not the secret.
        and not name.endswith(("_FILE", "_FILES"))
        and any(word in name for word in ("PASSWORD", "SECRET", "TOKEN", "KEY"))
    }


def check_no_secret_leaks(lane: Lane) -> None:
    """Generated secrets reach services through files only: never env, Compose or logs."""
    secrets = _secrets(lane)
    lane.evidence["secrets_checked"] = len(secrets)
    if not secrets:
        lane.problem("found no generated secrets to check; .phlo/secrets is empty or unreadable")
        return
    containers = run(
        [
            "docker",
            "ps",
            "-aq",
            "--filter",
            f"label=com.docker.compose.project={lane.project_name}",
        ],
        cwd=lane.project,
        capture=True,
    ).stdout.split()
    places: dict[str, str] = {
        ".phlo/docker-compose.yml": (lane.phlo_dir / "docker-compose.yml").read_text("utf-8")
    }
    for container in containers:
        inspected = json.loads(
            run(["docker", "inspect", container], cwd=lane.project, capture=True).stdout
        )[0]
        name = inspected["Name"].lstrip("/")
        places[f"{name} environment"] = "\n".join(inspected["Config"].get("Env") or [])
        places[f"{name} command"] = json.dumps(
            [inspected["Config"].get("Cmd"), inspected["Config"].get("Entrypoint")]
        )
        logs = run(["docker", "logs", container], cwd=lane.project, capture=True, check=False)
        places[f"{name} logs"] = logs.stdout + logs.stderr
    for place, text in places.items():
        leaked = sorted(name for name, value in secrets.items() if value in text)
        if leaked:
            lane.problem(f"secret value(s) {', '.join(leaked)} appear in {place}")


def check_postgres_clients_use_tls(lane: Lane) -> None:
    """Every connection from another container is TLS (the stack verifies the CA)."""
    query = (
        "SELECT a.application_name || '@' || host(a.client_addr) FROM pg_stat_ssl s "
        "JOIN pg_stat_activity a USING (pid) WHERE a.backend_type = 'client backend' "
        "AND a.client_addr IS NOT NULL AND NOT s.ssl"
    )
    result = phlo(
        lane,
        "services",
        "exec",
        "postgres",
        "--",
        "sh",
        "-c",
        f'psql -U "$POSTGRES_USER" -d postgres -Atc "{query}"',
        check=False,
        capture=True,
    )
    if result.returncode != 0:
        lane.problem(f"could not list Postgres connections:\n{_tail(result)}")
        return
    plain = [line for line in result.stdout.splitlines() if line.strip()]
    lane.evidence["postgres_plaintext_clients"] = plain
    if plain:
        lane.problem(f"Postgres clients connected without TLS: {', '.join(plain)}")


def check_trino_refuses_anonymous(lane: Lane) -> None:
    port = _published_port(lane, "trino", 8080)
    if port is None:
        lane.problem("Trino publishes no host port")
        return
    context = ssl.create_default_context(cafile=str(lane.phlo_dir / "certs" / "ca.crt"))
    request = urllib.request.Request(
        f"https://localhost:{port}/v1/statement",
        data=b"SELECT 1",
        headers={"X-Trino-User": "anonymous-lived-in"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, context=context, timeout=30) as response:
            lane.problem(f"Trino answered an anonymous query with HTTP {response.status}")
    except urllib.error.HTTPError as error:
        error.close()
        lane.evidence["trino_anonymous_status"] = error.code
        if error.code != 401:
            lane.problem(f"Trino answered an anonymous query with HTTP {error.code}, not 401")
    except (urllib.error.URLError, ssl.SSLError) as error:
        lane.problem(f"could not reach Trino over HTTPS with the stack's CA: {error}")


def check_security_advisor(lane: Lane) -> None:
    result = phlo(lane, "doctor", "--security", "--json", check=False, capture=True)
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        lane.problem(f"phlo doctor --security --json printed no JSON:\n{_tail(result)}")
        return
    checks = _advisor_checks(payload)
    lane.evidence["security_advisor"] = {check["id"]: check["state"] for check in checks}
    expected_ok = ("postgres.tls", "trino.https", "trino.authentication")
    for check in checks:
        if check["id"] in expected_ok and check["state"] != "ok":
            lane.problem(
                f"security advisor {check['id']} is {check['state']} on a --secure stack: "
                f"{check.get('message')}"
            )
        if check["state"] in ("warn", "error"):
            lane.problem(
                f"security advisor {check['state']}: {check['id']}: {check.get('message')}"
            )


def _advisor_checks(payload: object) -> list[dict]:
    if isinstance(payload, dict):
        for key in ("checks", "results", "data"):
            if key in payload:
                return _advisor_checks(payload[key])
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict) and "id" in item]
    return []


def _published_port(lane: Lane, service: str, target: int) -> int | None:
    result = run(
        ["docker", "compose", "-p", lane.project_name, "port", service, str(target)],
        cwd=lane.phlo_dir,
        check=False,
        capture=True,
    )
    match = re.search(r":(\d+)\s*$", result.stdout.strip())
    return int(match.group(1)) if match else None


# --- helpers ---------------------------------------------------------------------------------


def _comment_lines(path: Path) -> list[str]:
    return [line for line in path.read_text(encoding="utf-8").splitlines() if "#" in line]


def _tail(result: subprocess.CompletedProcess[str], lines: int = 30) -> str:
    text = (result.stdout or "") + (result.stderr or "")
    return "\n".join(text.splitlines()[-lines:])


def diagnostics(lane: Lane) -> None:
    run(
        ["docker", "ps", "-a", "--filter", f"label=com.docker.compose.project={lane.project_name}"],
        cwd=lane.root,
        check=False,
    )
    names = run(
        [
            "docker",
            "ps",
            "-a",
            "--format",
            "{{.Names}}",
            "--filter",
            f"label=com.docker.compose.project={lane.project_name}",
        ],
        cwd=lane.root,
        check=False,
        capture=True,
    ).stdout.split()
    for name in names:
        print(f"::group::{name}")
        run(["docker", "logs", "--tail", "100", name], cwd=lane.root, check=False)
        print("::endgroup::")


def teardown(lane: Lane) -> None:
    if lane.phlo_dir.is_dir():
        phlo(lane, "services", "stop", check=False)
        run(
            ["docker", "compose", "-p", lane.project_name, "down", "--volumes", "--remove-orphans"],
            cwd=lane.phlo_dir,
            check=False,
        )


def live(lane: Lane) -> None:
    install_everything(lane)
    create_project(lane)
    configure_hardened_stack(lane)
    start_stack(lane)
    profile = take_over_dbt_profile(lane)
    edited = edit_generated_file(lane)
    policies = edit_policies(lane)
    check_postgres_clients_use_tls(lane)
    check_trino_refuses_anonymous(lane)
    check_security_advisor(lane)
    check_no_secret_leaks(lane)
    check_ownership(lane, when="after the first start and dbt compile")
    regenerate(lane, edited, policies)
    check_profile_kept(lane, profile)
    # The regenerated stack must still come up and stay hardened.
    phlo(lane, "services", "stop")
    start_stack(lane)
    check_postgres_clients_use_tls(lane)
    check_security_advisor(lane)
    check_no_secret_leaks(lane)
    check_ownership(lane, when="after regenerating and restarting")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--keep-project", action="store_true", help="Leave the project running.")
    parser.add_argument("--evidence", type=Path, help="Write the run's evidence JSON here.")
    args = parser.parse_args(argv)
    if os.getuid() == 0:
        print("run the lived-in lane as an ordinary user, not root", file=sys.stderr)
        return 2
    repo_root = Path(__file__).resolve().parent.parent
    root = Path(tempfile.mkdtemp(prefix="phlo-lived-in-"))
    lane = Lane(repo_root, root, f"lived-in-{uuid.uuid4().hex[:8]}")
    started = time.monotonic()
    try:
        live(lane)
    except subprocess.CalledProcessError as error:
        lane.problem(f"`{' '.join(map(str, error.cmd))}` failed with exit code {error.returncode}")
    # reason: any failure is reported with the evidence gathered so far.
    except Exception as error:  # noqa: BLE001
        lane.problem(f"{type(error).__name__}: {error}")
    finally:
        if lane.problems:
            diagnostics(lane)
        lane.evidence["problems"] = lane.problems
        lane.evidence["seconds"] = round(time.monotonic() - started)
        if args.evidence:
            args.evidence.parent.mkdir(parents=True, exist_ok=True)
            args.evidence.write_text(json.dumps(lane.evidence, indent=2), encoding="utf-8")
        if args.keep_project:
            print(f"kept the project at {lane.project}")
        else:
            teardown(lane)
            shutil.rmtree(root, ignore_errors=True)
    if lane.problems:
        print(f"\nlived-in lane found {len(lane.problems)} problem(s):", file=sys.stderr)
        for problem in lane.problems:
            print(f"- {problem}", file=sys.stderr)
        return 1
    print("lived-in lane passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
