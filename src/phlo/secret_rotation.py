"""Rotate the project's generated credentials (``phlo secrets rotate``).

Each service declares, per generated secret, how it takes a new value (see
:class:`phlo.plugins.discovery._service_definition.SecretRotation`): read at
start (recreate the services that receive it), kept in the service's own state
(``apply`` changes it in the running service first), or not rotatable.

A rotation runs in this order, and undoes itself when any step fails:

1. Record the run in ``.phlo/state/secret-rotation.json`` (names only) and
   write the new values to the project's secrets, keeping each old value under
   ``PHLO_ROTATION_PREVIOUS__<NAME>`` in the same store, so an interrupted run
   can always be rolled back, encrypted or not.
2. ``apply`` each credential a service keeps, in service dependency order,
   while the stack still runs with the old values.
3. Recreate the running services so every client gets the new values, wait
   until they are healthy, then run each ``verify``.
4. Drop the old values and the record.

Rolling back calls ``apply`` with the values swapped, in reverse order, puts the
old values back in the store and recreates the services again.
"""

from __future__ import annotations

import importlib
import json
import os
import subprocess
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from phlo.config import project_secrets as store
from phlo.config.project_file import read_project_document
from phlo.config.secret_ages import secret_ages, set_secret_ages
from phlo.runs.recorder import Asked
from phlo.secret_readers import readers_of_containers
from phlo.upgrade.engine import CommandResult, ComposeStack, subprocess_runner
from phlo.yaml_reader import load_yaml

if TYPE_CHECKING:
    from phlo.plugins.discovery._service_definition import SecretRotation

PREVIOUS_PREFIX = store.ROTATION_PREVIOUS_PREFIX
JOURNAL = Path(".phlo") / "state" / "secret-rotation.json"
HEALTH_TIMEOUT_SECONDS = 600.0
COMMAND_TIMEOUT_SECONDS = 600.0


class RotationError(RuntimeError):
    """A rotation could not be planned or did not complete."""


# --------------------------------------------------------------------------- plan


@dataclass(frozen=True)
class SecretPlan:
    """What rotating one secret involves."""

    name: str
    services: tuple[str, ...]
    # rotate (restart only), apply (changed in a running service first) or refuse
    action: str
    reason: str | None = None
    impacts: tuple[str, ...] = ()
    appliers: tuple[tuple[str, str], ...] = ()  # (service, module:function)
    verifiers: tuple[tuple[str, str], ...] = ()
    # Services that have to run, and work, before this secret can be rotated.
    waits_for: tuple[str, ...] = ()
    # The variable's declaration, so a new value keeps its declared shape.
    config: Mapping[str, Any] | None = field(default=None, compare=False, hash=False)

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "services": list(self.services),
            "action": self.action,
            "reason": self.reason,
            "impacts": list(self.impacts),
            "applied_in": sorted({service for service, _ in self.appliers}),
        }


@dataclass(frozen=True)
class RotationPlan:
    secrets: tuple[SecretPlan, ...]
    running: tuple[str, ...]
    blockers: tuple[str, ...] = ()
    # They did not work before either, so nobody waits for them afterwards.
    broken: tuple[str, ...] = ()

    @property
    def rotating(self) -> tuple[SecretPlan, ...]:
        return tuple(item for item in self.secrets if item.action != "refuse")

    @property
    def refused(self) -> tuple[SecretPlan, ...]:
        return tuple(item for item in self.secrets if item.action == "refuse")

    def as_dict(self) -> dict[str, Any]:
        return {
            "rotate": [item.as_dict() for item in self.rotating],
            "refused": [item.as_dict() for item in self.refused],
            "running_services": list(self.running),
            "blockers": list(self.blockers),
        }


def installed_services(root: Path) -> list[Any]:
    """The project's services, in dependency order: discovered and in its Compose file."""
    from phlo.plugins.discovery.services import ServiceDiscovery

    compose = root / ".phlo" / "docker-compose.yml"
    if not compose.is_file():
        raise RotationError("No .phlo/docker-compose.yml here. Run `phlo services init` first.")
    loaded = load_yaml(compose.read_text(encoding="utf-8")) or {}
    names = set((loaded.get("services") or {}) if isinstance(loaded, dict) else {})
    discovery = ServiceDiscovery()
    known = discovery.discover()
    services = [known[name] for name in sorted(names) if name in known]
    from phlo.plugins.compose.query_auth import declare_project_user_secrets

    config = read_project_document(root) if (root / "phlo.yaml").is_file() else {}
    try:
        # Project query users' passwords rotate with the engines that check them.
        services = declare_project_user_secrets(services, config)
    except ValueError as exc:
        raise RotationError(str(exc)) from exc
    return discovery.resolve_dependencies(services)


def plan_rotation(
    root: Path,
    names: Sequence[str] = (),
    *,
    services: Sequence[Any] | None = None,
    running: Sequence[str] | None = None,
    broken: Sequence[str] = (),
    environ: Mapping[str, str] | None = None,
) -> RotationPlan:
    """Work out what rotating ``names`` (default: every generated secret) involves.

    Without ``running``, looks at the containers. Only those that read one of the secrets
    are replaced afterwards, so a new Grafana password does not take the query engine away.
    """
    phlo_dir = root / ".phlo"
    services = list(installed_services(root) if services is None else services)
    in_containers = running is None
    if in_containers:
        stack = ComposeStack(root, subprocess_runner)
        running = stack.running_services()
        if running:
            running = tuple(sorted({*running, *stack.restarting_services()}))
            broken = stack.wait_healthy(running, 0)
    assert running is not None
    environ = os.environ if environ is None else environ
    values = _read(phlo_dir)

    declared: dict[str, list[tuple[str, SecretRotation | None]]] = {}
    configs: dict[str, Mapping[str, Any]] = {}
    for service in services:
        for name, rotation in service.rotations.items():
            declared.setdefault(name, []).append((service.name, rotation))
            config = (service.env_vars or {}).get(name)
            if isinstance(config, Mapping):
                configs.setdefault(name, config)

    unknown = [name for name in names if name not in declared]
    if unknown:
        raise RotationError(
            f"{', '.join(unknown)}: not a generated secret of this project's services. "
            "`phlo secrets list` shows the project's secrets; a credential issued "
            "elsewhere is changed with `phlo secrets set`."
        )
    # Services' dependency order, whatever order the names were given in.
    selected = [name for name in declared if not names or name in names]

    plans: list[SecretPlan] = []
    for name in selected:
        owners = declared[name]
        service_names = tuple(service for service, _ in owners)
        reason = _refusal(name, owners, values, environ)
        if reason is not None:
            plans.append(SecretPlan(name, service_names, "refuse", reason))
            continue
        rotations = [(service, rotation) for service, rotation in owners if rotation]
        appliers = tuple((s, r.apply) for s, r in rotations if r.apply)
        verifiers = tuple((s, r.verify) for s, r in rotations if r.verify)
        stopped = sorted({service for service, _ in appliers if service not in running})
        if stopped:
            plans.append(
                SecretPlan(
                    name,
                    service_names,
                    "refuse",
                    f"{', '.join(stopped)} keeps it in its own data and is not running; "
                    "start it with `phlo services start`, then rotate",
                    waits_for=tuple(stopped),
                )
            )
            continue
        if silent := sorted({service for service, _ in verifiers if service not in running}):
            plans.append(
                SecretPlan(
                    name,
                    service_names,
                    "refuse",
                    f"{', '.join(silent)} is not running, so nobody can check the new value there; "
                    "start it with `phlo services start`, then rotate",
                    waits_for=tuple(silent),
                )
            )
            continue
        failing = sorted({service for service, _ in (*appliers, *verifiers)} & set(broken))
        if failing:
            plans.append(
                SecretPlan(
                    name,
                    service_names,
                    "refuse",
                    f"{', '.join(failing)} does not work now, so nobody can check the new value "
                    "there; see `phlo services status`",
                    waits_for=tuple(failing),
                )
            )
            continue
        impacts = tuple(dict.fromkeys(r.impact for _, r in rotations if r.impact))
        plans.append(
            SecretPlan(
                name,
                service_names,
                "apply" if appliers else "restart",
                impacts=impacts,
                appliers=appliers,
                verifiers=verifiers,
                config=configs.get(name),
            )
        )

    blockers: list[str] = []
    if (root / JOURNAL).is_file():
        blockers.append(
            "An earlier rotation did not finish. Run `phlo secrets rotate --rollback` "
            "to put its old values back first."
        )
    if in_containers:
        rotating = [item.name for item in plans if item.action != "refuse"]
        reached = readers_of_containers(root, services).of_any(rotating)
        running = [service for service in running if service in reached]
    return RotationPlan(
        tuple(plans),
        tuple(running),
        tuple(blockers),
        tuple(service for service in broken if service in running),
    )


def _refusal(
    name: str,
    owners: Sequence[tuple[str, SecretRotation | None]],
    values: Mapping[str, str],
    environ: Mapping[str, str],
) -> str | None:
    for service, rotation in owners:
        if rotation is None:
            return f"{service} does not declare how to rotate it"
        if rotation.refuse:
            return rotation.refuse
    if environ.get(name):
        return "it is set in your shell, which overrides the project's secrets"
    if not values.get(name):
        return "it has no value yet; `phlo services start` generates it"
    return None


# --------------------------------------------------------------------------- run


class RunningServices(Protocol):
    """What a rotation needs of whatever runs the project's services."""

    def exec_input(
        self, service: str, argv: Sequence[str], *, input: str | None, user: str | None = None
    ) -> CommandResult: ...

    def run_input(
        self, service: str, argv: Sequence[str], *, input: str | None
    ) -> CommandResult: ...

    def recreate(self, services: Sequence[str]) -> None: ...

    def wait_healthy(self, services: Sequence[str], timeout: float) -> list[str]: ...


@dataclass
class RotationContext:
    """What a service's ``apply`` and ``verify`` functions get.

    ``old`` and ``new`` are the values to change from and to (swapped when a
    rotation is undone). Pass credentials to commands on standard input, never
    as arguments: ``exec`` and ``run`` take ``input`` for that.
    """

    name: str
    old: str
    new: str
    service: str
    root: Path
    stack: RunningServices
    values: Mapping[str, str] = field(default_factory=dict)

    def exec(
        self,
        argv: Sequence[str],
        *,
        input: str | None = None,
        service: str | None = None,
        secret_env: bool = False,
        user: str | None = None,
    ) -> CommandResult:
        """Run ``argv`` in the service's running container.

        ``secret_env`` runs it with the credentials the container's main
        process gets (its secret_env file), which are still the old values
        until the services are recreated.
        """
        if secret_env:
            from phlo.plugins.compose.secret_env import with_secret_env

            argv = with_secret_env(list(argv))
        return self.stack.exec_input(service or self.service, argv, input=input, user=user)

    def run(
        self, argv: Sequence[str], *, input: str | None = None, service: str | None = None
    ) -> CommandResult:
        """Run ``argv`` in a one-off container of the service (``compose run --rm``)."""
        return self.stack.run_input(service or self.service, argv, input=input)

    def check(self, result: CommandResult, what: str) -> CommandResult:
        """Raise :class:`RotationError` unless ``result`` succeeded."""
        if result.returncode != 0:
            raise RotationError(f"{what} failed (exit {result.returncode}):\n{result.tail()}")
        return result


class RotationStack(ComposeStack):
    """The project's Compose stack, with commands that take standard input."""

    def _run_input(self, argv: Sequence[str], input: str | None) -> CommandResult:
        environment = dict(os.environ)
        environment.pop("VIRTUAL_ENV", None)
        try:
            completed = subprocess.run(
                list(argv),
                cwd=self.root,
                env=environment,
                input=input,
                capture_output=True,
                text=True,
                timeout=COMMAND_TIMEOUT_SECONDS,
                check=False,
            )
        except FileNotFoundError as exc:
            return CommandResult(127, "", f"{argv[0]}: not found ({exc})")
        except subprocess.TimeoutExpired:
            return CommandResult(124, "", f"timed out after {COMMAND_TIMEOUT_SECONDS:.0f}s")
        return CommandResult(completed.returncode, completed.stdout, completed.stderr)

    def exec_input(
        self, service: str, argv: Sequence[str], *, input: str | None, user: str | None = None
    ) -> CommandResult:
        backend = self._backend()
        container = next(
            (
                item.name
                for item in backend.list_project_containers(self._project_name())
                if item.service == service and item.state == "running"
            ),
            None,
        )
        if container is None:
            return CommandResult(125, "", f"service {service} is not running")
        command = backend.container_exec_cmd(
            container_name=container, command=list(argv), user=user
        )
        command.insert(2, "-i")
        return self._run_input(command, input)

    def run_input(self, service: str, argv: Sequence[str], *, input: str | None) -> CommandResult:
        profiles = self.profiles_for([service])
        command = self._compose(profiles, "run", "--rm", "--no-deps", "-T", service, *argv)
        return self._run_input(command, input)

    def recreate(self, services: Sequence[str]) -> None:
        """Bring ``services`` up again so the changed values reach them.

        Recreated even when Compose sees no change: a value that reaches a
        service only through a Compose config's content (query identities, an
        object-store credentials file) does not make Compose recreate it.
        """
        if not services:
            return
        with Asked("restart", list(services)):
            result = self._run_input(
                self._compose(
                    self.profiles_for(services),
                    "up",
                    "-d",
                    "--no-build",
                    "--no-deps",
                    "--force-recreate",
                    *services,
                ),
                None,
            )
        if result.returncode != 0:
            raise RotationError(f"could not restart {', '.join(services)}:\n{result.tail()}")

    def start(self, services: Sequence[str]) -> None:
        """Bring ``services`` up with what they depend on (certificates, setup jobs)."""
        if not services:
            return
        with Asked("restart", list(services)):
            result = self._run_input(
                self._compose(self.profiles_for(services), "up", "-d", "--no-build", *services),
                None,
            )
        if result.returncode != 0:
            raise RotationError(f"could not start {', '.join(services)}:\n{result.tail()}")

    def join_networks(self, services: Sequence[str], networks: Sequence[str]) -> None:
        """Let running ``services`` reach ``networks`` of the stack without a restart."""
        engine, project = self._backend().name, self._project_name()
        containers = [
            item.name
            for item in self._backend().list_project_containers(project)
            if item.service in services and item.state == "running"
        ]
        for network in networks:
            for container in containers:
                result = self.run(
                    [engine, "network", "connect", f"{project}_{network}", container],
                    cwd=self.root,
                )
                if result.returncode != 0 and "already" not in result.stderr:
                    raise RotationError(
                        f"could not join {container} to {network}:\n{result.tail()}"
                    )

    def remove_orphans(self, running: str) -> None:
        """Remove the containers of services the stack no longer has.

        Compose removes orphans only on ``up``, which needs a service to name:
        ``running`` is one that is already up and stays as it is.
        """
        result = self._run_input(
            self._compose(
                self.profiles_for([running]),
                "up",
                "-d",
                "--no-build",
                "--no-deps",
                "--remove-orphans",
                running,
            ),
            None,
        )
        if result.returncode != 0:
            raise RotationError(f"could not remove stopped services:\n{result.tail()}")


def _read(phlo_dir: Path) -> dict[str, str]:
    try:
        return store.read_project_secrets(phlo_dir)
    except store.ProjectSecretsError as exc:
        raise RotationError(str(exc)) from exc


def _write(phlo_dir: Path, changes: Mapping[str, str | None]) -> None:
    try:
        # A new data key too, so whoever kept the old encrypted file learns nothing new.
        store.update_project_secrets(phlo_dir, changes, rotate_key=True)
    except store.ProjectSecretsError as exc:
        raise RotationError(str(exc)) from exc


def _call(target: str, context: RotationContext) -> None:
    module_name, _, function_name = target.partition(":")
    try:
        function = getattr(importlib.import_module(module_name), function_name)
    except (ImportError, AttributeError) as exc:
        raise RotationError(f"{context.service}: cannot load {target}: {exc}") from exc
    try:
        function(context)
    except RotationError:
        raise
    except Exception as exc:  # a provider's failure is reported, then undone
        raise RotationError(f"{context.service}: {target} failed: {exc}") from exc


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _save_journal(root: Path, journal: Mapping[str, Any]) -> None:
    path = root / JOURNAL
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(journal, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def _load_journal(root: Path) -> dict[str, Any] | None:
    path = root / JOURNAL
    if not path.is_file():
        return None
    try:
        journal = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        journal = None
    if not isinstance(journal, dict):
        raise RotationError(
            f"{JOURNAL.as_posix()}, the record of an unfinished rotation, cannot be read. "
            f"The secrets still hold each old value under {PREVIOUS_PREFIX}<name>. Compare "
            "them with what the services accept, then delete that file."
        )
    return journal


@dataclass
class RotationResult:
    rotated: list[str]
    restarted: list[str]
    steps: list[str]


Reporter = Callable[[str], None]


def rotate(
    root: Path,
    plan: RotationPlan,
    *,
    stack: RunningServices | None = None,
    generate: Callable[[str], str] | None = None,
    after_restart: Callable[[Sequence[str]], None] | None = None,
    report: Reporter = lambda _: None,
    health_timeout: float = HEALTH_TIMEOUT_SECONDS,
) -> RotationResult:
    """Carry out ``plan``; on any failure undo it and raise :class:`RotationError`."""
    if plan.blockers:
        raise RotationError("\n".join(plan.blockers))
    if not plan.rotating:
        raise RotationError("Nothing to rotate.")
    if generate is None:
        from phlo.plugins.compose.env import generate_local_secret

        configs = {item.name: item.config for item in plan.rotating}

        def generate(name: str) -> str:
            return generate_local_secret(name, configs.get(name))

    stack = stack or RotationStack(root, subprocess_runner)
    phlo_dir = root / ".phlo"
    old = _read(phlo_dir)
    new = {item.name: generate(item.name) for item in plan.rotating}
    running = list(plan.running)
    journal: dict[str, Any] = {
        "started_at": _now(),
        "names": [item.name for item in plan.rotating],
        "running_services": running,
        "broken_before": list(plan.broken),
        "applied": [],
        "applying": None,
        "ages": {name: secret_ages(phlo_dir).get(name) for name in new},
    }
    _save_journal(root, journal)
    changes: dict[str, str | None] = dict(new)
    changes.update({PREVIOUS_PREFIX + name: old[name] for name in new})
    try:
        _write(phlo_dir, changes)
    except BaseException:
        # The write is atomic, so the secrets are unchanged: nothing to undo.
        (root / JOURNAL).unlink(missing_ok=True)
        raise
    steps: list[str] = []
    report(f"Wrote new values for {', '.join(new)} to the project's secrets.")
    current = {**old, **new}
    try:
        for item in plan.rotating:
            for service, target in item.appliers:
                journal["applying"] = [item.name, service, target]
                _save_journal(root, journal)
                report(f"Changing {item.name} in {service}...")
                _call(
                    target,
                    _context(
                        item.name, old[item.name], new[item.name], service, root, stack, current
                    ),
                )
                journal["applied"].append([item.name, service, target])
                journal["applying"] = None
                _save_journal(root, journal)
                steps.append(f"changed {item.name} in {service}")
        _restart(stack, running, plan.broken, after_restart, report, health_timeout)
        for item in plan.rotating:
            for service, target in item.verifiers:
                report(f"Checking {item.name} works in {service}...")
                _call(
                    target,
                    _context(
                        item.name, old[item.name], new[item.name], service, root, stack, current
                    ),
                )
                steps.append(f"checked {item.name} in {service}")
    except BaseException as failure:
        report(f"Rotation failed: {failure}")
        report("Putting the old values back...")
        problems = _undo(root, journal, old, new, stack, after_restart, report, health_timeout)
        message = f"Rotation failed and was undone: {failure}"
        if problems:
            message = (
                f"Rotation failed: {failure}\nUndoing it did not finish:\n- "
                + "\n- ".join(problems)
                + (
                    "\nFix the cause, then run `phlo secrets rotate --rollback`."
                    if (root / JOURNAL).is_file()
                    else "\nThe old values are back in the secrets; fix the cause, then run "
                    "`phlo services start`."
                )
            )
        if isinstance(failure, KeyboardInterrupt):
            raise
        raise RotationError(message) from failure
    _write(phlo_dir, {PREVIOUS_PREFIX + name: None for name in new})
    (root / JOURNAL).unlink(missing_ok=True)
    return RotationResult(list(new), running, steps)


def _context(
    name: str,
    old: str,
    new: str,
    service: str,
    root: Path,
    stack: RunningServices,
    values: Mapping[str, str],
) -> RotationContext:
    return RotationContext(name, old, new, service, root, stack, dict(values))


def _restart(
    stack: RunningServices,
    running: Sequence[str],
    broken: Sequence[str],
    after_restart: Callable[[Sequence[str]], None] | None,
    report: Reporter,
    health_timeout: float,
) -> None:
    if not running:
        report("The stack is not running; services get the new values when they start.")
        return
    report(f"Restarting {', '.join(running)}...")
    stack.recreate(running)
    worked = [service for service in running if service not in broken]
    unhealthy = stack.wait_healthy(worked, health_timeout)
    if unhealthy:
        raise RotationError("services did not become healthy: " + ", ".join(unhealthy))
    if after_restart is not None:
        after_restart(running)


def _undo(
    root: Path,
    journal: Mapping[str, Any],
    old: Mapping[str, str],
    new: Mapping[str, str],
    stack: RunningServices,
    after_restart: Callable[[Sequence[str]], None] | None,
    report: Reporter,
    health_timeout: float,
) -> list[str]:
    """Undo a rotation; return what could not be undone."""
    problems: list[str] = []
    attempts = [*journal.get("applied", [])]
    if journal.get("applying"):
        # It may have changed the credential before failing. Each apply returns
        # early when the credential already has the value it is given, so
        # changing it back is safe either way.
        attempts.append(journal["applying"])
    values = {**old}
    for name, service, target in reversed(attempts):
        report(f"Changing {name} back in {service}...")
        try:
            _call(target, _context(name, new[name], old[name], service, root, stack, values))
        except RotationError as exc:
            problems.append(str(exc))
    if problems:
        # A service may still hold a new value, so keep both values and the
        # record: `phlo secrets rotate --rollback` tries again once it is fixed.
        return problems
    phlo_dir = root / ".phlo"
    changes: dict[str, str | None] = {name: old[name] for name in new}
    changes.update({PREVIOUS_PREFIX + name: None for name in new})
    try:
        _write(phlo_dir, changes)
    except RotationError as exc:
        return [f"could not restore the project's secrets: {exc}"]
    # They are as old as they were.
    set_secret_ages(phlo_dir, journal.get("ages") or {})
    (root / JOURNAL).unlink(missing_ok=True)
    try:
        _restart(
            stack,
            journal.get("running_services") or [],
            journal.get("broken_before") or [],
            after_restart,
            report,
            health_timeout,
        )
    except RotationError as exc:
        problems.append(f"{exc} (the old values are back in place)")
    return problems


def rollback(
    root: Path,
    *,
    stack: RunningServices | None = None,
    after_restart: Callable[[Sequence[str]], None] | None = None,
    report: Reporter = lambda _: None,
    health_timeout: float = HEALTH_TIMEOUT_SECONDS,
) -> list[str]:
    """Undo an interrupted rotation from its record; return the names restored."""
    journal = _load_journal(root)
    if journal is None:
        raise RotationError("No unfinished rotation to roll back.")
    phlo_dir = root / ".phlo"
    values = _read(phlo_dir)
    names = list(journal.get("names") or [])
    missing = [name for name in names if PREVIOUS_PREFIX + name not in values]
    if missing:
        raise RotationError(
            f"The project's secrets no longer hold the old values of {', '.join(missing)}, "
            "so they cannot be put back. Check the services, then delete "
            f"{JOURNAL.as_posix()}."
        )
    old = {name: values[PREVIOUS_PREFIX + name] for name in names}
    new = {name: values.get(name, "") for name in names}
    problems = _undo(
        root,
        journal,
        old,
        new,
        stack or RotationStack(root, subprocess_runner),
        after_restart,
        report,
        health_timeout,
    )
    if problems:
        raise RotationError("Rollback did not finish:\n- " + "\n- ".join(problems))
    return names


def describe(items: Iterable[SecretPlan]) -> list[str]:
    """One line per secret, for people."""
    lines: list[str] = []
    for item in items:
        if item.action == "refuse":
            lines.append(f"  {item.name}: not rotated: {item.reason}")
            continue
        where = (
            f"changed in {', '.join(sorted({s for s, _ in item.appliers}))}, then "
            if item.appliers
            else ""
        )
        line = f"  {item.name}: {where}services restarted with it"
        for impact in item.impacts:
            line += f"\n    {impact}"
        lines.append(line)
    return lines
