"""A project's machine at Fly.io, and the small one that wakes it.

Both are in one app with a private network of its own and no public address. The project's
machine has the disk. It stops when phlo ends on it, and costs only its storage then. The
small one is started by Fly.io every hour, because Fly.io starts machines "hourly" or "daily"
but not at a time of day. Before the project sleeps it writes down when to wake it, and the
small one reads that.
"""

from __future__ import annotations

import base64
import os
import re
import shutil
import subprocess
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from importlib.resources import files
from pathlib import Path
from typing import TYPE_CHECKING, Any

from phlo.capabilities.hosts import (
    BootFiles,
    HostChoice,
    HostError,
    HostPlan,
    HostState,
    Progress,
)

from phlo_core.fly.api import (
    PROJECT_MACHINE,
    TOKEN_VARIABLE,
    WAKE_AT,
    App,
    FlyError,
    wake_time,
)
from phlo_core.fly.waker import SOON

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

# Has uv and git, and a Python that every version of phlo runs on.
_IMAGE = "ghcr.io/astral-sh/uv:python3.13-bookworm"
_WAKER_IMAGE = "docker.io/library/python:3.14-alpine"
_WAKER = "waker"
# Wakes the project once, when that is sooner than the hourly start can be counted on for.
_WAKER_ONCE = "waker-once"
_VOLUME = "data"
# For the moments when a load needs more than the machine has.
_SWAP_MB = 1024
# The most that Fly.io gives a machine to stop.
_STOP_MINUTES = 5

# What prices are multiplied by, from https://fly.io/pricing in December 2026.
_REGIONS = {
    "lhr": ("London", 1.135),
    "fra": ("Frankfurt", 1.154),
    "iad": ("Ashburn, Virginia", 1.0),
    "sjc": ("San Jose, California", 1.192),
    "sin": ("Singapore", 1.269),
    "nrt": ("Tokyo", 1.308),
}
_GB_HOUR = 6.00 / 720
_STORAGE_GB_MONTH = 0.15
# Dollars an hour in Ashburn with the least memory, and that memory in MB.
_SIZES = {
    "shared-cpu-8x": (0.0244, 2048, "8 shared processors, fast in bursts"),
    "shared-cpu-4x": (0.0122, 1024, "4 shared processors, slower in a long load"),
    "performance-1x": (0.0458, 2048, "1 processor of its own"),
    "performance-2x": (0.0917, 4096, "2 processors of its own"),
    "performance-4x": (0.1833, 8192, "4 processors of its own"),
}
# The two images as they are unpacked, about.
_IMAGES_GB = 1.6
_WAKER_MONTH = 0.25
_HOURS_AWAKE = 2

_INSTALL = "install flyctl, Fly.io's own program: https://fly.io/docs/flyctl/install/"


def _guest(plan: HostPlan) -> dict[str, Any]:
    kind, _, count = plan.size.rpartition("-")
    return {
        "cpu_kind": kind.removesuffix("-cpu"),
        "cpus": int(count.removesuffix("x")),
        "memory_mb": plan.memory_mb,
    }


def _encoded(contents: Mapping[str, str]) -> list[dict[str, str]]:
    return [
        {"guest_path": path, "raw_value": base64.b64encode(text.encode()).decode()}
        for path, text in contents.items()
    ]


def _waker_settings() -> dict[str, Any]:
    """The small machine: this package's two files that need nothing but Python."""
    here = files("phlo_core.fly")
    return {
        "image": _WAKER_IMAGE,
        "guest": {"cpu_kind": "shared", "cpus": 1, "memory_mb": 256},
        "init": {"exec": ["python", "-m", "phlo_core.fly.waker"]},
        "env": {"PYTHONPATH": "/phlo"},
        "restart": {"policy": "on-failure", "max_retries": 3},
        "files": _encoded(
            {
                f"/phlo/phlo_core/fly/{name}": (here / name).read_text("utf-8")
                for name in ("api.py", "waker.py")
            }
        ),
    }


def _failed(exc: FlyError) -> HostError:
    said = str(exc)
    if exc.status in {401, 403}:
        hint: str | None = "sign in with an account that may use it: flyctl auth login"
    elif any(word in said.lower() for word in ("payment", "credit", "billing", "card")):
        hint = "sort it out in Fly.io's dashboard, under Billing: https://fly.io/dashboard"
    else:
        hint = None
    return HostError(f"Fly.io refused: {said}" if exc.status else f"There is {said}", hint=hint)


def _program() -> str:
    """Where flyctl is. Its installer puts it where few shells look."""
    for name in ("flyctl", "fly"):
        if found := shutil.which(name):
            return found
    usual = Path(os.environ.get("FLYCTL_INSTALL", Path.home() / ".fly")) / "bin" / "flyctl"
    if usual.is_file():
        return str(usual)
    raise HostError("The program flyctl is not on this computer", hint=_INSTALL)


def _flyctl(*arguments: str) -> str:
    done = subprocess.run(
        [_program(), *arguments],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        raise HostError(f"flyctl said: {done.stderr.strip()[-500:] or 'nothing'}")
    return done.stdout.strip()


class FlyHost:
    """Fly.io, as this computer's flyctl is signed in to it."""

    title = "Fly.io"
    private_variables = (TOKEN_VARIABLE,)

    def __init__(self) -> None:
        self._token: str | None = None
        self._ids: dict[str, str] = {}

    @property
    def regions(self) -> Sequence[HostChoice]:
        """Where Fly.io publishes prices for."""
        return [HostChoice(name, about) for name, (about, _) in _REGIONS.items()]

    @property
    def sizes(self) -> Sequence[HostChoice]:
        """Those that make sense for a project whose services are on one machine."""
        return [HostChoice(name, about) for name, (_, _, about) in _SIZES.items()]

    # -- before there is a machine

    def check(self, plan: HostPlan) -> None:
        """Refuse what Fly.io would refuse, before anything is made."""
        if not re.fullmatch(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?", plan.name):
            raise HostError(
                f"Fly.io cannot call an app {plan.name}",
                hint="use lower-case letters, digits and dashes",
            )
        if plan.region not in _REGIONS:
            raise HostError(
                f"Fly.io has no region {plan.region} that phlo knows",
                hint=f"use one of these: {', '.join(_REGIONS)}",
            )
        if plan.size not in _SIZES:
            raise HostError(
                f"Fly.io has no size {plan.size} that phlo knows",
                hint=f"use one of these: {', '.join(_SIZES)}",
            )
        guest = _guest(plan)
        shared = guest["cpu_kind"] == "shared"
        least = _SIZES[plan.size][1]
        most = guest["cpus"] * (2048 if shared else 8192)
        step = 256 if shared else 1024
        if not least <= plan.memory_mb <= most or plan.memory_mb % step:
            raise HostError(
                f"{plan.size} cannot have {plan.memory_mb} MB of memory",
                hint=f"choose {least} to {most} MB, in steps of {step}",
            )

    def price(self, plan: HostPlan) -> Sequence[str]:
        """From Fly.io's price list; the bill is theirs."""
        dollars, included, _ = _SIZES[plan.size]
        extra = (plan.memory_mb - included) / 1024 * _GB_HOUR
        hour = (dollars + extra) * _REGIONS[plan.region][1]
        stays = (plan.disk_gb + _IMAGES_GB) * _STORAGE_GB_MONTH + _WAKER_MONTH
        total = stays + hour * _HOURS_AWAKE * 30
        lines = [
            f"Fly.io costs about ${hour:.3f} for each hour the machine is awake, plus "
            f"${stays:.2f} a month for storage and for waking it.",
            f"If it is awake {_HOURS_AWAKE} hours a day, that comes to about ${total:.2f} a month, "
            "at December 2026 prices: https://fly.io/pricing",
        ]
        if plan.disk_gb <= 5 and plan.size.startswith("shared"):
            lines.append("Fly.io's Free plan covers the first $5 of each month.")
        return lines

    def ready(self) -> None:
        """Whether flyctl is here and signed in."""
        self._signed_in()

    # -- the machine

    def create(self, plan: HostPlan, boot: BootFiles, progress: Progress) -> None:
        """Make what is missing. The project's machine comes last, so without it this goes on."""
        app = self._app(plan)
        try:
            if not app.exists():
                progress(f"Making the app {plan.name}")
                app.make(os.environ.get("FLY_ORG") or "personal")
            version = None
            if TOKEN_VARIABLE not in app.secret_names():
                progress("Making a token that can only change this app")
                token = _flyctl(
                    *("tokens", "create", "deploy", "--app", plan.name, "--name", "phlo wakes it")
                )
                version = app.set_secrets({TOKEN_VARIABLE: token.splitlines()[-1]})
            secrets = {} if version is None else {"min_secrets_version": version}
            machines = {item["name"]: item for item in app.machines()}
            if _WAKER not in machines:
                progress("Making the small machine that wakes the project")
                app.make_machine(
                    {
                        "name": _WAKER,
                        "region": plan.region,
                        "config": {**_waker_settings(), "schedule": "hourly"},
                        **secrets,
                    }
                )
            volume = next((item for item in app.volumes() if item["name"] == _VOLUME), None)
            if volume is None:
                progress(f"Making a disk of {plan.disk_gb} GB")
                volume = app.make_volume(
                    {
                        "name": _VOLUME,
                        "region": plan.region,
                        "size_gb": plan.disk_gb,
                        "compute": _guest(plan),
                    }
                )
            if PROJECT_MACHINE not in machines:
                progress("Making the project's machine")
                machine = app.make_machine(
                    {
                        "name": PROJECT_MACHINE,
                        "region": volume["region"],
                        "config": self._project_settings(plan, boot, volume["id"]),
                        **secrets,
                    }
                )
                app.wait(machine["id"], "started")
        except FlyError as exc:
            raise _failed(exc) from exc

    def _project_settings(self, plan: HostPlan, boot: BootFiles, volume: str) -> dict[str, Any]:
        # No services: nothing on the internet leads here.
        return {
            "image": _IMAGE,
            "guest": _guest(plan),
            "init": {"exec": list(boot.command), "swap_size_mb": _SWAP_MB},
            # A clean end is a machine that sleeps.
            "restart": {"policy": "on-failure", "max_retries": 5},
            "stop_config": {"signal": "SIGTERM", "timeout": f"{_STOP_MINUTES * 60}s"},
            "mounts": [{"volume": volume, "path": boot.disk}],
            "files": _encoded(boot.files),
        }

    def resize(self, plan: HostPlan, progress: Progress) -> None:
        """Give the machine the plan's processors, memory and disk. It starts again."""
        app = self._app(plan)
        try:
            machine = self._machine(app)
            volume = next((item for item in app.volumes() if item["name"] == _VOLUME), None)
            if volume is not None and volume["size_gb"] > plan.disk_gb:
                raise HostError(
                    f"The disk has {volume['size_gb']} GB, and Fly.io cannot make a disk smaller"
                )
            if volume is not None and volume["size_gb"] < plan.disk_gb:
                progress(f"Growing the disk to {plan.disk_gb} GB")
                app.extend_volume(volume["id"], plan.disk_gb)
            progress(f"Giving the machine {plan.size} and {plan.memory_mb / 1024:g} GB of memory")
            app.change_machine(machine["id"], {**machine["config"], "guest": _guest(plan)})
            app.wait(machine["id"], "started", minutes=_STOP_MINUTES + 1)
        except FlyError as exc:
            raise _failed(exc) from exc

    def remove(self, plan: HostPlan, progress: Progress) -> None:
        """Delete the app, with everything in it."""
        app = self._app(plan)
        try:
            if app.exists():
                progress(f"Deleting {plan.name} at Fly.io")
                app.delete()
        except FlyError as exc:
            raise _failed(exc) from exc

    def taken(self, plan: HostPlan) -> bool:
        """Whether there is an app of that name. One of somebody else's is refused with a 403."""
        try:
            return self._app(plan).exists()
        except FlyError as exc:
            if exc.status == HTTPStatus.FORBIDDEN:
                return True
            raise _failed(exc) from exc

    def state(self, plan: HostPlan) -> HostState:
        """As Fly.io sees it."""
        try:
            machines = self._app(plan).machines()
        except FlyError as exc:
            raise _failed(exc) from exc
        machine = next((item for item in machines if item["name"] == PROJECT_MACHINE), None)
        if machine is None:
            return HostState("missing")
        wakes_at = wake_time(machine)
        problem = _last_end(machine, plan.name)
        if wakes_at and all(item["name"] != _WAKER for item in machines):
            problem = "The small machine that wakes this one is gone, so it will not wake by itself"
        elif wakes_at and machine["state"] == "stopped" and wakes_at < _now() - SOON:
            problem = f"It should have woken at {wakes_at:%Y-%m-%d %H:%M} UTC"
        match machine["state"]:
            case "started":
                return HostState("awake", None, problem)
            case "stopped" | "suspended" | "failed":
                return HostState("asleep", wakes_at, problem)
            case "stopping" | "suspending":
                return HostState("leaving", wakes_at, problem)
            case _:
                return HostState("waking", None, problem)

    def wake(self, plan: HostPlan) -> None:
        """Start it, and return when it has started. A command may still come too early."""
        app = self._app(plan)
        try:
            machine = self._machine(app)
            if machine["state"] == "started":
                return
            if machine["state"] in {"stopping", "suspending"}:
                app.wait(machine["id"], "stopped", minutes=_STOP_MINUTES)
            if machine["state"] in {"stopped", "stopping", "suspended", "suspending", "failed"}:
                app.start(machine["id"])
            app.wait(machine["id"], "started")
        except FlyError as exc:
            raise _failed(exc) from exc

    def command(self, plan: HostPlan, command: str, *, terminal: bool) -> Sequence[str]:
        """Through flyctl's own tunnel to the app's private network."""
        if plan.name not in self._ids:
            try:
                self._ids[plan.name] = self._machine(self._app(plan))["id"]
            except FlyError as exc:
                raise _failed(exc) from exc
        return [
            *(_program(), "ssh", "console", "--quiet", "--app", plan.name),
            *("--machine", self._ids[plan.name], *(["--pty"] if terminal else [])),
            *("--command", command),
        ]

    # -- on the machine

    def before_sleep(self, plan: HostPlan, wake_at: datetime | None) -> None:
        """Write down when to wake it, for the small machine."""
        token, machine_id = os.environ.get(TOKEN_VARIABLE), os.environ.get("FLY_MACHINE_ID")
        if not token or not machine_id:
            raise HostError(f"The machine has no {TOKEN_VARIABLE}")
        app = App(plan.name, token)
        try:
            app.set_note(
                machine_id, WAKE_AT, wake_at.astimezone(UTC).isoformat() if wake_at else None
            )
            if wake_at is None or wake_at - _now() > SOON:
                return
            # The hourly start may come too late for this one.
            machines = app.machines()
            if any(item["name"] == _WAKER_ONCE for item in machines):
                return
            app.make_machine(
                {
                    "name": _WAKER_ONCE,
                    "region": next(m["region"] for m in machines if m["id"] == machine_id),
                    "config": {**_waker_settings(), "auto_destroy": True},
                }
            )
        except FlyError as exc:
            raise _failed(exc) from exc

    # -- helpers

    def _signed_in(self) -> str:
        if self._token is None:
            program = _program()
            given = os.environ.get("FLY_ACCESS_TOKEN") or os.environ.get("FLY_API_TOKEN")
            if not given:
                done = subprocess.run(
                    [program, "auth", "token", "--quiet"],
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                given = done.stdout.strip() if done.returncode == 0 else ""
            if not given:
                raise HostError(
                    "flyctl is not signed in to Fly.io",
                    hint="sign in, or make an account: flyctl auth login",
                )
            self._token = given
        return self._token

    def _app(self, plan: HostPlan) -> App:
        return App(plan.name, self._signed_in())

    def _machine(self, app: App) -> dict[str, Any]:
        machine = app.project_machine()
        if machine is None:
            raise HostError(f"Fly.io has no machine for {app.name}", hint="phlo host add fly")
        return machine


def _now() -> datetime:
    return datetime.now(UTC)


def _last_end(machine: Mapping[str, Any], app: str) -> str | None:
    """What went wrong the last time that it ended, if something did."""
    ends = [
        ((event.get("request") or {}).get("exit_event") or {}, event.get("timestamp") or 0)
        for event in machine.get("events") or []
        if event.get("type") == "exit"
    ]
    if not ends:
        return None
    end, at = max(ends, key=lambda item: item[1])
    when = datetime.fromtimestamp(at / 1000, UTC)
    if _now() - when > timedelta(days=7):
        return None
    if end.get("oom_killed"):
        return (
            f"It ran out of memory at {when:%Y-%m-%d %H:%M} UTC. Give it more: "
            "phlo host resize --memory-mb 4096"
        )
    if end.get("exit_code") and not end.get("requested_stop"):
        return (
            f"It stopped with an error at {when:%Y-%m-%d %H:%M} UTC. "
            f"See why: flyctl logs --app {app}"
        )
    return None
