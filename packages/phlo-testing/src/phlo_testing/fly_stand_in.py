"""A Fly.io of our own for tests: its Machines API, and flyctl, as phlo uses them.

``FlyStandIn()`` alone only remembers machines, which is enough to test what phlo asks for.
Given ``Docker()``, each machine is a container with a disk, so a project really runs on it.
What only Fly.io can show is left out: accounts, prices, its private network and its tunnel.
"""

from __future__ import annotations

import base64
import json
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

TOKEN = "fm2_stand-in"

_FLYCTL = """\
#!{python}
import json, os, shlex, subprocess, sys, urllib.request
args = sys.argv[1:]
if args[:2] == ["auth", "token"]:
    print({token!r})
elif args[:3] == ["tokens", "create", "deploy"]:
    print("FlyV1 " + {token!r})
elif args[:2] == ["ssh", "console"]:
    given = dict(zip(args, args[1:]))
    url = "{base}/stand-in/" + given["--machine"]
    name = json.load(urllib.request.urlopen(url))["container"]
    tty = ["-t"] if "--pty" in args else []
    os.execvp("docker", ["docker", "exec", "-i", *tty, name, *shlex.split(given["--command"])])
else:
    sys.exit("the stand-in for flyctl does not know: " + " ".join(args))
"""


class Memory:
    """Machines that only have a state."""

    def start(self, fly: FlyStandIn, app: App, machine: dict[str, Any]) -> None:
        """Nothing runs, so nothing ends."""

    def stop(self, machine: dict[str, Any]) -> None:
        """Nothing runs."""

    def remove(self, app: App) -> None:
        """Nothing is left."""


@dataclass
class Docker:
    """Machines as containers. As at Fly.io only the disk outlives a stop."""

    # For a test environment's proxy or certificates.
    options: tuple[str, ...] = ()
    # Eight shared processors may use half of one for long, and more in bursts.
    cpus: str = "2"
    # The container that each machine is now, by the machine's id.
    now: dict[str, str] = field(default_factory=dict)

    def start(self, fly: FlyStandIn, app: App, machine: dict[str, Any]) -> None:
        config = machine["config"]
        name = f"fly-{machine['id']}"
        folder = fly.folder / machine["id"]
        command = [
            *("docker", "run", "--detach", "--init", "--name", name, *self.options),
            *("--memory", f"{config['guest']['memory_mb']}m", "--cpus", self.cpus),
            *(
                "--memory-swap",
                f"{config['guest']['memory_mb'] + config['init'].get('swap_size_mb', 0)}m",
            ),
        ]
        given = {
            **config.get("env", {}),
            **app.secrets,
            "FLY_APP_NAME": app.name,
            "FLY_MACHINE_ID": machine["id"],
            "FLY_FLAPS_BASE_URL": fly.inside,
        }
        for key, value in given.items():
            command += ["--env", f"{key}={value}"]
        for mount in config.get("mounts", []):
            command += ["--volume", f"fly-{mount['volume']}:{mount['path']}"]
        for item in config.get("files", []):
            path = folder / item["guest_path"].lstrip("/")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(base64.b64decode(item["raw_value"]))
            command += ["--volume", f"{path}:{item['guest_path']}:ro"]
        execute = config["init"]["exec"]
        subprocess.run(["docker", "rm", "--force", name], capture_output=True, check=False)
        made = subprocess.run(
            [*command, "--entrypoint", execute[0], config["image"], *execute[1:]],
            check=True,
            capture_output=True,
            text=True,
        )
        container = self.now[machine["id"]] = made.stdout.strip()
        threading.Thread(
            target=self._watch, args=(fly, app, machine, container), daemon=True
        ).start()

    def _watch(self, fly: FlyStandIn, app: App, machine: dict[str, Any], name: str) -> None:
        done = subprocess.run(["docker", "wait", name], capture_output=True, text=True, check=False)
        if self.now.get(machine["id"]) != name:
            return  # Made anew with other settings.
        with (fly.folder / f"{machine['id']}.log").open("ab") as log:
            subprocess.run(["docker", "logs", name], stdout=log, stderr=log, check=False)
        fly.ended(app, machine, int(done.stdout.strip() or 1))

    def stop(self, machine: dict[str, Any]) -> None:
        self.now.pop(machine["id"], None)
        subprocess.run(
            ["docker", "stop", "--time", "300", f"fly-{machine['id']}"],
            capture_output=True,
            check=False,
        )

    def remove(self, app: App) -> None:
        for machine in app.machines:
            self.now.pop(machine["id"], None)
            subprocess.run(
                ["docker", "rm", "--force", f"fly-{machine['id']}"],
                capture_output=True,
                check=False,
            )
        for volume in app.volumes:
            subprocess.run(
                ["docker", "volume", "rm", f"fly-{volume['id']}"], capture_output=True, check=False
            )


@dataclass
class App:
    """One app of the stand-in."""

    name: str
    settings: dict[str, Any]
    secrets: dict[str, str] = field(default_factory=dict)
    machines: list[dict[str, Any]] = field(default_factory=list)
    volumes: list[dict[str, Any]] = field(default_factory=list)


class FlyStandIn:
    """The server. ``url`` is for this computer, and ``inside`` for its machines."""

    def __init__(
        self,
        folder: Path,
        runner: Memory | Docker | None = None,
        *,
        port: int = 0,
        hour: float = 3600,
    ) -> None:
        self.folder = folder
        self.runner = runner or Memory()
        self.hour = hour
        self.apps: dict[str, App] = {}
        self.calls: list[tuple[str, str]] = []
        # The next answers to a request, by its method and the end of its path.
        self.refusals: dict[tuple[str, str], tuple[int, dict[str, Any]]] = {}
        stand_in = self

        class Handler(BaseHTTPRequestHandler):
            def _answer(self) -> None:
                size = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(size)) if size else {}
                status, said = stand_in.answer(
                    self.command, self.path, body, self.headers.get("Authorization") or ""
                )
                text = b"" if said is None else json.dumps(said).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(text)))
                self.end_headers()
                self.wfile.write(text)

            do_GET = do_POST = do_PUT = do_DELETE = _answer

            def log_message(self, format: str, *args: Any) -> None:
                """Say nothing."""

        self._server = ThreadingHTTPServer(
            ("0.0.0.0", port), Handler
        )  # reason: the machines are containers, which reach this one by its address
        self.url = f"http://127.0.0.1:{self._server.server_port}"
        self.inside = f"http://172.17.0.1:{self._server.server_port}"
        threading.Thread(target=self._server.serve_forever, args=(0.05,), daemon=True).start()
        self._closed = threading.Event()
        self._scheduler = threading.Thread(target=self._start_scheduled, daemon=True)
        self._scheduler.start()

    def close(self) -> None:
        """Stop, and leave nothing running."""
        self._closed.set()
        self._scheduler.join()
        for app in list(self.apps.values()):
            self.runner.remove(app)
        self._server.shutdown()
        self._server.server_close()

    def flyctl(self, folder: Path) -> Path:
        """Put a flyctl in ``folder`` that knows this server only."""
        folder.mkdir(parents=True, exist_ok=True)
        program = folder / "flyctl"
        program.write_text(_FLYCTL.format(python=sys.executable, token=TOKEN, base=self.url))
        program.chmod(0o755)
        return program

    # -- what happens at Fly.io

    def machine(self, app: str, name: str = "project") -> dict[str, Any]:
        """A machine by its name."""
        return next(item for item in self.apps[app].machines if item["name"] == name)

    def ended(self, app: App, machine: dict[str, Any], code: int, *, oom: bool = False) -> None:
        """The machine's program ended by itself or was stopped."""
        asked = machine["state"] == "stopping"
        machine["state"] = "stopped"
        machine.setdefault("events", []).insert(
            0,
            {
                "type": "exit",
                "timestamp": int(time.time() * 1000),
                "request": {
                    "exit_event": {"exit_code": code, "requested_stop": asked, "oom_killed": oom}
                },
            },
        )
        retries = machine["config"].get("restart", {}).get("max_retries", 0)
        machine["restarts"] = machine.get("restarts", 0) + 1 if code and not asked else 0
        if machine["config"].get("auto_destroy") and not code:
            app.machines.remove(machine)
        elif code and not asked and machine["restarts"] <= retries:
            self._start(app, machine)

    def _start(self, app: App, machine: dict[str, Any]) -> None:
        machine["state"] = "started"
        machine["started_at"] = time.monotonic()
        self.runner.start(self, app, machine)

    def _start_scheduled(self) -> None:
        while not self._closed.wait(min(1.0, self.hour)):
            for app in list(self.apps.values()):
                for machine in list(app.machines):
                    if (
                        machine["config"].get("schedule")
                        and machine["state"] == "stopped"
                        and time.monotonic() - machine["started_at"] >= self.hour
                    ):
                        self._start(app, machine)

    # -- the API

    def answer(self, method: str, path: str, body: Any, token: str) -> tuple[int, Any]:
        """One request."""
        self.calls.append((method, path))
        for (refused, end), said in list(self.refusals.items()):
            if refused == method and urlsplit(path).path.endswith(end):
                del self.refusals[refused, end]
                return said
        parts = [part for part in urlsplit(path).path.split("/") if part]
        if parts[0] == "stand-in":
            return 200, {"container": f"fly-{parts[1]}"}
        if token != f"FlyV1 {TOKEN}":
            return 401, {"error": "unauthorized"}
        rest = parts[2:]
        if not rest:
            if body["name"] in self.apps:
                return 422, {"error": "Validation failed: Name has already been taken"}
            self.apps[body["name"]] = App(body["name"], body)
            return 201, {"id": "stand-in"}
        app = self.apps.get(rest[0])
        if app is None:
            return 404, {"error": "app not found"}
        match method, rest[1:]:
            case "GET", []:
                return 200, {"name": app.name}
            case "DELETE", []:
                self.runner.remove(app)
                del self.apps[app.name]
                return 202, None
            case _, ["secrets" | "volumes", *_]:
                return self._stored(app, method, rest[1:], body)
            case "GET", ["machines"]:
                return 200, app.machines
            case "POST", ["machines"]:
                return self._make(app, body)
            case _, ["machines", machine_id, *what]:
                machine = next((m for m in app.machines if m["id"] == machine_id), None)
                if machine is None:
                    return 404, {"error": "machine not found"}
                return self._machine(app, machine, method, what, body, path)
        return 404, {"error": f"the stand-in does not know {method} {path}"}

    def _stored(self, app: App, method: str, what: list[str], body: Any) -> tuple[int, Any]:
        match method, what:
            case "GET", ["secrets"]:
                return 200, {"secrets": [{"name": name} for name in app.secrets]}
            case "POST", ["secrets"]:
                app.secrets.update(body["values"])
                return 200, {"version": 7}
            case "GET", ["volumes"]:
                return 200, app.volumes
            case "POST", ["volumes"]:
                volume = {**body, "id": f"vol_{uuid.uuid4().hex[:12]}", "state": "created"}
                app.volumes.append(volume)
                return 200, volume
            case "PUT", ["volumes", volume_id, "extend"]:
                volume = next(item for item in app.volumes if item["id"] == volume_id)
                volume["size_gb"] = body["size_gb"]
                return 200, {"needs_restart": True, "volume": volume}
        return 404, {"error": f"the stand-in does not know {method} {what}"}

    def _make(self, app: App, body: dict[str, Any]) -> tuple[int, Any]:
        if any(item["name"] == body["name"] for item in app.machines):
            return 409, {"error": f"unique name violation: {body['name']}"}
        machine = {
            "id": uuid.uuid4().hex[:14],
            "name": body["name"],
            "region": body["region"],
            "config": {"metadata": {}, **body["config"]},
            "events": [],
        }
        app.machines.append(machine)
        self._start(app, machine)
        return 200, machine

    def _machine(
        self, app: App, machine: dict[str, Any], method: str, what: list[str], body: Any, path: str
    ) -> tuple[int, Any]:
        match method, what:
            case "POST", []:
                self.runner.stop(machine)
                machine["config"] = body["config"]
                self._start(app, machine)
                return 200, machine
            case "POST", ["start"]:
                if machine["config"].get("schedule"):
                    return 412, {"error": "unable to start machine with a schedule"}
                if machine["state"] != "stopped":
                    return 412, {"error": f"machine is {machine['state']}"}
                self._start(app, machine)
                return 200, {"previous_state": "stopped"}
            case "GET", ["wait"]:
                query = parse_qs(urlsplit(path).query)
                end = time.monotonic() + float(query["timeout"][0])
                while machine["state"] != query["state"][0]:
                    if time.monotonic() > end:
                        return 408, {"error": "deadline_exceeded"}
                    time.sleep(0.05)
                return 200, {"ok": True}
            case "POST", ["metadata", name]:
                machine["config"].setdefault("metadata", {})[name] = body["value"]
                return 204, None
            case "DELETE", ["metadata", name]:
                machine["config"].get("metadata", {}).pop(name, None)
                return 204, None
        return 404, {"error": f"the stand-in does not know {method} {path}"}


def main() -> None:
    """Stay up as a Fly.io with containers: ``python -m phlo_testing.fly_stand_in FOLDER PORT [docker options]``."""
    folder, port, *options = sys.argv[1:]
    fly = FlyStandIn(Path(folder), Docker(tuple(options)), port=int(port))
    print(f"{datetime.now(UTC):%H:%M:%S} {fly.url}  {fly.flyctl(Path(folder) / 'bin')}", flush=True)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        fly.close()


if __name__ == "__main__":
    main()
