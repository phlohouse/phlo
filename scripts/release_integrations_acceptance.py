"""Golden-path demonstrations for the opt-in integrations a fresh project ships with.

``phlo-openbao`` and ``phlo-alerting`` are in the default extras, so the release
proves them on the running candidate stack rather than with focused tests alone:

* **Alert delivery.** One ``alerts:`` setting whose URL is a project secret.
  ``phlo alerts test`` reaches a webhook receiver owned by this run, and a
  deliberately rejected WAP run reaches it from the always-on Dagster daemon as
  a ``check_failed`` alert naming that run.
* **Secrets from OpenBao.** A real OpenBao server (dev mode, a least-privilege
  token for one KV entry) takes the project's generated credentials through
  ``phlo secrets use openbao``. The project keeps no secrets file, the whole
  stack is recreated from what OpenBao hands back and must still answer
  queries, and ``phlo alerts test`` reads the alert URL back from OpenBao.

Everything started here belongs to the run and is removed by :func:`cleanup`.
"""

from __future__ import annotations

import json
import os
import secrets
import subprocess
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import release_golden_path as golden
from golden_path_common import ENCRYPTED_SECRETS_FILE, env_destination, parse_dotenv

#: OpenBao's own image, pinned by digest (multi-arch index); only the run's
#: secret store, never part of the candidate.
OPENBAO_IMAGE = (
    "quay.io/openbao/openbao:2.4.4"
    "@sha256:595c83b42614a4d2b044608e4593c05b019c5db25bc9c185d8fff3ac96c03ddd"
)
OPENBAO_READY_TIMEOUT_SECONDS = 60
STACK_READY_TIMEOUT_SECONDS = 300
SENSOR_TICK_TIMEOUT_SECONDS = 240
ALERT_TIMEOUT_SECONDS = 300
ALERT_EVENTS = ("check_failed", "run_failed")
# The setting the alerts line reads; its value only ever lives in OpenBao.
ALERTS_SECRET = "ALERTS_URL"
# Containers this process started, so cleanup removes only what it owns.
_STARTED: set[str] = set()
# The alert receiver of each run, kept until cleanup.
_RECEIVERS: dict[str, AlertReceiver] = {}


def openbao_container(config: golden.RunConfig) -> str:
    """The OpenBao container this run owns."""
    return f"{config.project_name}-openbao"


def _http_json(
    url: str, *, token: str, method: str = "GET", payload: dict | None = None
) -> dict[str, object]:
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={"X-Vault-Token": token, "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        body = response.read()
    return json.loads(body) if body else {}


class OpenBaoServer:
    """A dev-mode OpenBao server on a loopback port, owned by one run."""

    def __init__(self, config: golden.RunConfig) -> None:
        self.config = config
        self.name = openbao_container(config)
        self.root_token = secrets.token_hex(16)
        self.address = ""
        self.kv_path = f"phlo/{config.project_name}"

    def start(self) -> None:
        _STARTED.add(self.name)
        golden.run(
            golden.command(
                "docker",
                "run",
                "--detach",
                "--name",
                self.name,
                "--publish",
                "127.0.0.1::8200",
                "--env",
                "BAO_DEV_ROOT_TOKEN_ID",
                "--env",
                "BAO_DEV_LISTEN_ADDRESS=0.0.0.0:8200",
                OPENBAO_IMAGE,
                "server",
                "-dev",
            ),
            cwd=self.config.project_dir,
            env={**os.environ, "BAO_DEV_ROOT_TOKEN_ID": self.root_token},
            capture_output=True,
        )
        port = (
            golden.run(
                golden.command("docker", "port", self.name, "8200/tcp"),
                cwd=self.config.project_dir,
                capture_output=True,
            )
            .stdout.split()[0]
            .rsplit(":", 1)[1]
        )
        self.address = f"http://127.0.0.1:{port}"
        deadline = time.monotonic() + OPENBAO_READY_TIMEOUT_SECONDS
        while True:
            try:
                health = _http_json(f"{self.address}/v1/sys/health", token=self.root_token)
                if health.get("initialized") and not health.get("sealed"):
                    return
            except (OSError, ValueError):
                pass
            if time.monotonic() > deadline:
                raise golden.CandidateError("OpenBao did not become ready")
            time.sleep(1)

    def least_privilege_token(self) -> str:
        """A token that can read and write this project's entry and nothing else."""
        policy = (
            f'path "secret/data/{self.kv_path}" {{ capabilities = ["create", "read", "update"] }}\n'
            f'path "secret/metadata/{self.kv_path}" {{ capabilities = ["read"] }}\n'
        )
        _http_json(
            f"{self.address}/v1/sys/policies/acl/phlo-golden-path",
            token=self.root_token,
            method="PUT",
            payload={"policy": policy},
        )
        created = _http_json(
            f"{self.address}/v1/auth/token/create",
            token=self.root_token,
            method="POST",
            payload={"policies": ["phlo-golden-path"], "no_default_policy": True, "ttl": "2h"},
        )
        auth = created.get("auth")
        token = auth.get("client_token") if isinstance(auth, dict) else None
        if not isinstance(token, str) or not token:
            raise golden.CandidateError("OpenBao issued no token for the project policy")
        return token

    def entry(self) -> tuple[dict[str, str], int]:
        """The project's KV entry, read with the root token, and its version."""
        payload = _http_json(f"{self.address}/v1/secret/data/{self.kv_path}", token=self.root_token)
        data = payload.get("data")
        if not isinstance(data, dict):
            raise golden.CandidateError("OpenBao holds no entry for the project")
        values = data.get("data") or {}
        metadata = data.get("metadata") or {}
        return {str(k): str(v) for k, v in values.items()}, int(metadata.get("version", 0))


class AlertReceiver:
    """An HTTP endpoint that records every ``phlo.alert.v1`` event posted to it."""

    def __init__(self, host: str) -> None:
        received: list[dict[str, object]] = []
        lock = threading.Lock()

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                try:
                    event = json.loads(self.rfile.read(length) or b"{}")
                except json.JSONDecodeError:
                    event = {}
                with lock:
                    received.append(event if isinstance(event, dict) else {})
                self.send_response(204)
                self.end_headers()

            def log_message(self, format: str, *args: object) -> None:
                return

        self._received = received
        self._lock = lock
        self._server = ThreadingHTTPServer((host, 0), Handler)
        self.url = f"http://{host}:{self._server.server_address[1]}/phlo-alerts"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self) -> AlertReceiver:
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._server.shutdown()
        self._server.server_close()

    def events(self) -> list[dict[str, object]]:
        with self._lock:
            return list(self._received)

    def wait_for(self, predicate, timeout: float, what: str) -> dict[str, object]:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for event in self.events():
                if predicate(event):
                    return event
            time.sleep(2)
        kinds = [event.get("kind") for event in self.events()]
        raise golden.CandidateError(f"no {what} alert arrived in {timeout:.0f}s (got {kinds!r})")


def stack_gateway(config: golden.RunConfig) -> str:
    """The host's address on the stack's shared network, reachable from its containers."""
    network = golden.shared_compose_network(golden.compose_config_json(config))
    result = golden.run(
        golden.command(
            "docker",
            "network",
            "inspect",
            network,
            "--format",
            "{{range .IPAM.Config}}{{.Gateway}} {{end}}",
        ),
        cwd=config.project_dir,
        capture_output=True,
    )
    for address in result.stdout.split():
        if address.count(".") == 3:
            return address
    raise golden.CandidateError(f"the stack network {network} has no IPv4 gateway")


def project_secrets(config: golden.RunConfig) -> dict[str, str]:
    """The project's secrets, read through phlo from wherever the project keeps them."""
    result = golden.run(
        golden.command(str(config.operator_bin), "secrets", "export"),
        cwd=config.project_dir,
        capture_output=True,
    )
    values = parse_dotenv(result.stdout)
    if not values:
        raise golden.CandidateError("phlo secrets export returned no secrets")
    return values


def running_services(config: golden.RunConfig) -> list[str]:
    services = golden.run(
        golden.compose_command(config, "--profile", "*", "ps", "--services", "--status", "running"),
        cwd=config.project_dir,
        capture_output=True,
    ).stdout.split()
    if not services:
        raise golden.CandidateError("no services are running")
    return sorted(services)


def recreate(config: golden.RunConfig, services: list[str]) -> None:
    """Recreate services so they start from the secrets phlo hands Compose now."""
    try:
        golden.run(
            golden.compose_command(
                config,
                "--profile",
                "*",
                "up",
                "--detach",
                "--no-build",
                "--force-recreate",
                "--wait",
                "--wait-timeout",
                str(STACK_READY_TIMEOUT_SECONDS),
                *services,
            ),
            cwd=config.project_dir,
            capture_output=True,
        )
    except subprocess.CalledProcessError as exc:
        golden.emit_runtime_diagnostics(config)
        detail = (exc.stderr or "").strip()[-2000:]
        raise golden.CandidateError(
            f"the recreated services did not become ready:\n{detail}"
        ) from exc


def secrets_from_openbao(config: golden.RunConfig) -> dict[str, object]:
    """Move the generated credentials into OpenBao and run the stack from them."""
    phlo_dir = config.project_dir / ".phlo"
    before = project_secrets(config)
    server = OpenBaoServer(config)
    server.start()
    # The operator signs in as a person would; the token reaches phlo through
    # the environment only, never phlo.yaml or a container.
    os.environ.pop("VAULT_TOKEN", None)
    os.environ["BAO_TOKEN"] = server.least_privilege_token()
    golden.run(
        golden.command(
            str(config.operator_bin),
            "secrets",
            "use",
            "openbao",
            "--set",
            f"address={server.address}",
            "--set",
            f"path={server.kv_path}",
        ),
        cwd=config.project_dir,
    )
    left_behind = [
        str(path.relative_to(config.project_dir))
        for path in (
            env_destination(phlo_dir, "secrets", ".env.local"),
            phlo_dir / "secrets" / ".env",
            phlo_dir / ENCRYPTED_SECRETS_FILE,
        )
        if path.is_file()
    ]
    if left_behind:
        raise golden.CandidateError(f"secrets files remain after the move: {left_behind!r}")
    stored, version = server.entry()
    if stored != before:
        missing = sorted(set(before) - set(stored))
        changed = sorted(key for key in set(before) & set(stored) if before[key] != stored[key])
        raise golden.CandidateError(
            f"OpenBao does not hold the project's secrets (missing {missing!r}, "
            f"changed {changed!r})"
        )
    if project_secrets(config) != before:
        raise golden.CandidateError("phlo does not read back the secrets it moved to OpenBao")
    services = running_services(config)
    recreate(config, services)
    golden.verify_rows(config, table="raw_marts.events_mart")
    receiver = _RECEIVERS.get(config.project_name)
    alert_from_openbao = False
    if receiver is not None and ALERTS_SECRET in stored:
        # The alerts URL is now one of the secrets OpenBao holds.
        send_test_alert(config, receiver)
        alert_from_openbao = True
    return {
        "provider": "openbao",
        "image": OPENBAO_IMAGE,
        "access": "least-privilege policy on the project entry",
        "values_moved": len(stored),
        "kv_version": version,
        "plaintext_files_left": 0,
        "services_recreated": services,
        "row_query": "raw_marts.events_mart",
        "alert_url_read_from_openbao": alert_from_openbao,
    }


def _sensor_ticks(
    config: golden.RunConfig, token: str, location: str, repository: str, since: float
) -> int:
    payload = golden.graphql(
        golden.service_url(config, "dagster", 3000, "/graphql"),
        """query Sensor($selector: SensorSelector!) {
  sensorOrError(sensorSelector: $selector) {
    __typename
    ... on Sensor { sensorState { status ticks(limit: 5) { status timestamp } } }
  }
}""",
        {
            "selector": {
                "repositoryLocationName": location,
                "repositoryName": repository,
                "sensorName": "phlo_alerts",
            }
        },
        token,
    )
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    sensor = data.get("sensorOrError") if isinstance(data, dict) else None
    if not isinstance(sensor, dict) or sensor.get("__typename") != "Sensor":
        return -1
    ticks = (sensor.get("sensorState") or {}).get("ticks") or []
    # A tick that requests no runs (all this sensor ever does) is SKIPPED.
    return sum(
        1
        for tick in ticks
        if isinstance(tick, dict)
        and tick.get("status") in {"SUCCESS", "SKIPPED"}
        and float(tick.get("timestamp") or 0) >= since
    )


def wait_for_alerts_sensor(config: golden.RunConfig, since: float) -> None:
    """Wait until the daemon's alerts sensor has evaluated once after ``since``.

    Its first tick with alerts on marks what already happened as seen, so a
    failure before it would never be sent. The sensor ticks with alerts off too,
    and such a tick says nothing about them.
    """
    token = golden.service_token("phlo-api", golden.wap_service_secret(config))
    deadline = time.monotonic() + SENSOR_TICK_TIMEOUT_SECONDS
    ticks = -1
    while time.monotonic() < deadline:
        try:
            location, repository = golden.discover_dagster_selector(config, token)
            ticks = _sensor_ticks(config, token, location, repository, since)
        except (OSError, RuntimeError, ValueError):
            ticks = -1
        if ticks > 0:
            return
        time.sleep(5)
    state = "not loaded" if ticks < 0 else "loaded but never ticked"
    raise golden.CandidateError(f"the phlo_alerts sensor is {state}")


def enable_alerts(config: golden.RunConfig) -> None:
    """Turn alerting on with the documented one-setting form."""
    events = ", ".join(ALERT_EVENTS)
    with (config.project_dir / "phlo.yaml").open("a", encoding="utf-8") as stream:
        stream.write(f"alerts:\n  to: ${{{ALERTS_SECRET}}}\n  events: [{events}]\n")


def alert_delivery(config: golden.RunConfig) -> dict[str, object]:
    """Deliver a test alert and a real failed-check alert to a webhook.

    Runs while the stack's containers can still write the lakehouse (before the
    maintenance step points Nessie's S3 endpoint at the host). The receiver
    stays up for the rest of the run, so the OpenBao step can prove the same
    URL is read back from OpenBao.
    """
    receiver = AlertReceiver(stack_gateway(config)).__enter__()
    _RECEIVERS[config.project_name] = receiver
    golden.run(
        golden.command(str(config.operator_bin), "secrets", "set", ALERTS_SECRET, receiver.url),
        cwd=config.project_dir,
        capture_output=True,
    )
    enable_alerts(config)
    dagster_services = [
        service for service in running_services(config) if service.startswith("dagster")
    ]
    if not dagster_services:
        raise golden.CandidateError("no Dagster service is running to load the alerts sensor")
    recreate(config, dagster_services)
    alerts_on = time.time()

    test_event = send_test_alert(config, receiver)

    wait_for_alerts_sensor(config, alerts_on)
    directive = config.project_dir / ".phlo" / "quality_gate.json"
    directive.write_text('{"reject_next_run": true}\n', encoding="utf-8")
    # The check reads the directive when the run executes, after the launch
    # returns: keep it until the alert for that run has arrived.
    try:
        wap_run = golden.materialize_wap(config)
        failed = receiver.wait_for(
            lambda event: (
                event.get("kind") == "check_failed"
                and event.get("run_id") == wap_run.dagster_run_id
            ),
            ALERT_TIMEOUT_SECONDS,
            "check_failed",
        )
    finally:
        directive.unlink(missing_ok=True)
    return {
        "setting": f"alerts: {{to: ${{{ALERTS_SECRET}}}, events: [{', '.join(ALERT_EVENTS)}]}}",
        "destination": "webhook",
        "test_alert": {"kind": test_event.get("kind"), "project": test_event.get("project")},
        "check_failed_alert": {
            "dagster_run_id": wap_run.dagster_run_id,
            "subject": failed.get("subject"),
            "severity": failed.get("severity"),
            "title": failed.get("title"),
            "sent_by": "phlo_alerts sensor in the Dagster daemon",
        },
        "received_kinds": sorted({str(event.get("kind")) for event in receiver.events()}),
    }


def send_test_alert(config: golden.RunConfig, receiver: AlertReceiver) -> dict[str, object]:
    """Run ``phlo alerts test`` and wait for the event it sends."""
    seen = sum(1 for event in receiver.events() if event.get("kind") == "test")
    golden.run(
        golden.command(str(config.operator_bin), "alerts", "test"),
        cwd=config.project_dir,
    )
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        tests = [event for event in receiver.events() if event.get("kind") == "test"]
        if len(tests) > seen:
            return tests[-1]
        time.sleep(1)
    raise golden.CandidateError("phlo alerts test reported success but nothing arrived")


def cleanup(config: golden.RunConfig) -> None:
    """Stop the run's alert receiver and OpenBao server, after the stack is down."""
    receiver = _RECEIVERS.pop(config.project_name, None)
    if receiver is not None:
        receiver.__exit__(None, None, None)
    name = openbao_container(config)
    if name in _STARTED:
        subprocess.run(
            ["docker", "rm", "--force", "--volumes", name], capture_output=True, check=False
        )
        _STARTED.discard(name)
