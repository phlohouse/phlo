"""Background recorder of what the project's containers do.

A container runtime keeps only its most recent events, and a busy stack pushes
a memory kill out of that list within a few minutes. So while a project's
services are up, one small process on the host follows the runtime's event
stream and appends each exit, kill, memory kill, restart and health change to
the run journal as a ``service.event`` line. The same process reads each
service's new output every half minute to learn what is normal for it (see
:mod:`phlo.runs.normal`).

There is one recorder per project. Any phlo command that works with the
running stack makes sure it is there; it stops by itself once the project has
no containers left. It keeps a state file, ``.phlo/runs/recorder.json``, with
the periods it was watching, so a run can say whether its whole time window
was recorded, and how each service is, for readers that cannot ask the
runtime themselves (the API in its container).

Run as ``python -m phlo.runs.recorder <project root>``.
"""

from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from phlo.infrastructure.container_activity import (
    ContainerActivity,
    ContainerDetail,
    ContainerEvent,
    parse_event,
)
from phlo.infrastructure.service_states import ServiceState, service_states
from phlo.runs import journal, normal

HEARTBEAT_SECONDS = 10.0
# A recorder that has not written for this long is gone.
STALE_SECONDS = 45.0
_EMPTY_CHECKS_BEFORE_EXIT = 3
_CHECK_SECONDS = 60.0
_FIRST_READS = 5
_FIRST_READ_WAIT_SECONDS = 2.0
_PERIODS_KEPT_DAYS = journal.DEFAULT_RETENTION_DAYS
SESSION = "services"
# How often each service's new output is read to learn what is normal for it.
LEARN_SECONDS = 30.0
_LEARN_LOOK_BACK = timedelta(days=3)
_LEARN_LINES = 5000


def state_path(root: Path) -> Path:
    """The recorder's state file for a journal directory."""
    return root.parent / "recorder.json"


def _now() -> datetime:
    return datetime.now(UTC)


def _stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _parse(moment: str) -> datetime | None:
    try:
        return datetime.fromisoformat(moment.replace("Z", "+00:00"))
    except ValueError:
        return None


def read_state(root: Path) -> dict[str, Any]:
    """The recorder's state, or an empty one when there is none to read."""
    try:
        state = json.loads(state_path(root).read_text())
    except (OSError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


def _write_state(root: Path, state: Mapping[str, Any]) -> None:
    path = state_path(root)
    temporary = path.with_suffix(f".{os.getpid()}.tmp")
    temporary.write_text(json.dumps(state))
    temporary.replace(path)


def is_running(root: Path, *, now: datetime | None = None) -> bool:
    """Whether a recorder has written its heartbeat recently."""
    alive = _parse(str(read_state(root).get("alive_at") or ""))
    return alive is not None and ((now or _now()) - alive).total_seconds() < STALE_SECONDS


def recorded_services(root: Path) -> tuple[str, datetime, list[ServiceState]] | None:
    """The project the recorder watches, when it last looked, and how each service was."""
    state = read_state(root)
    seen = _parse(str(state.get("services_at") or ""))
    entries = state.get("services")
    if seen is None or not isinstance(entries, list):
        return None
    try:
        found = [ServiceState(**entry) for entry in entries]
    except TypeError:
        return None
    return str(state.get("project") or ""), seen, found


def periods(root: Path) -> list[tuple[datetime, datetime]]:
    """The periods a recorder was watching, oldest first."""
    found = []
    for entry in read_state(root).get("periods") or []:
        if not isinstance(entry, list | tuple) or len(entry) != 2:
            continue
        start, end = _parse(str(entry[0])), _parse(str(entry[1]))
        if start is not None and end is not None:
            found.append((start, end))
    return sorted(found)


def covered(root: Path, start: datetime, end: datetime) -> bool:
    """Whether one watching period spans the whole of ``start`` to ``end``."""
    slack = timedelta(seconds=HEARTBEAT_SECONDS + 2)
    return any(begin <= start and finish + slack >= end for begin, finish in periods(root))


def event_record(event: ContainerEvent, detail: ContainerDetail | None) -> bytes:
    """The journal line for one container event."""
    attributes = {
        "service": event.service,
        "action": event.action,
        "at": event.at,
        "exit_code": event.exit_code,
        "signal": event.signal,
        "container_id": event.container_id,
        "hostname": detail.hostname if detail else event.container_id[:12],
        "memory_limit": detail.memory_limit if detail else None,
    }
    down = event.action in {"out_of_memory", "killed", "died"}
    return json.dumps(
        {
            "schema_version": "2.0",
            "event_id": uuid.uuid4().hex,
            "event": "service.event",
            "category": "infrastructure",
            "outcome": "failure" if down else "success",
            "severity": "error" if down else "info",
            "observed_at": event.at,
            "correlation": {},
            "attributes": attributes,
        },
        separators=(",", ":"),
    ).encode()


class Recorder:
    """Follow a project's container events until its containers are gone."""

    def __init__(self, root: Path, backend: ContainerActivity, project_name: str) -> None:
        self.root = root
        self.backend = backend
        self.project_name = project_name
        self.token = uuid.uuid4().hex
        self._stop = threading.Event()
        self._started = _now()
        self._process: subprocess.Popen[str] | None = None
        self._details: dict[str, ContainerDetail] = {}
        self._services: dict[str, Any] = {}
        self._changed = threading.Event()
        self._drain = journal.RunJournalDrain(root, session=SESSION)

    def _beat(self) -> bool:
        """Write the heartbeat; False when another recorder has taken over or the project is gone."""
        if not self.root.is_dir():
            return False
        state = read_state(self.root)
        mine = state.get("token") == self.token
        if not mine and is_running(self.root):
            return False
        now = _now()
        cutoff = now - timedelta(days=_PERIODS_KEPT_DAYS)
        kept = [
            list(entry)
            for entry in state.get("periods") or []
            if isinstance(entry, list)
            and len(entry) == 2
            and (_parse(str(entry[1])) or cutoff) >= cutoff
        ]
        if mine and kept:
            kept[-1] = [_stamp(self._started), _stamp(now)]
        else:
            kept.append([_stamp(self._started), _stamp(now)])
        with contextlib.suppress(OSError):
            _write_state(
                self.root,
                {
                    "token": self.token,
                    "pid": os.getpid(),
                    "project": self.project_name,
                    "alive_at": _stamp(now),
                    "periods": kept,
                    **self._services,
                },
            )
        return True

    def _refresh(self) -> int:
        details = self.backend.project_container_details(self.project_name)
        self._details = {detail.container_id: detail for detail in details}
        # A runtime that does not answer lists nothing: what was last seen stays, with its time.
        if details:
            self._services = {
                "services_at": _stamp(_now()),
                "services": [state.to_dict() for state in service_states(details)],
            }
        return len(details)

    def _find_containers(self) -> bool:
        """Read the containers, trying again while the command that began this replaces some."""
        for _ in range(_FIRST_READS):
            if self._refresh():
                return True
            if self._stop.wait(_FIRST_READ_WAIT_SECONDS):
                break
        return False

    def _note_running(self) -> None:
        """Record the containers already up, whose starts happened before the watch began."""
        records = []
        for detail in self._details.values():
            started = _parse(detail.started_at[:23].rstrip("Z") + "+00:00")
            if detail.status != "running" or started is None:
                continue
            event = ContainerEvent(
                service=detail.service,
                container=detail.name,
                container_id=detail.container_id,
                action="started",
                at=_stamp(started),
            )
            records.append(event_record(event, detail))
        self._drain.emit_raw(records)

    def _keep_alive(self) -> None:
        """Heartbeat, and stop once the project has had no containers for a while."""
        empty = 0
        last_check = 0.0
        while not self._stop.is_set():
            if time.monotonic() - last_check >= _CHECK_SECONDS:
                last_check = time.monotonic()
                empty = 0 if self._refresh() else empty + 1
            elif self._changed.is_set():
                self._changed.clear()
                self._refresh()
            if not self._beat() or empty >= _EMPTY_CHECKS_BEFORE_EXIT:
                break
            self._stop.wait(HEARTBEAT_SECONDS)
        self.stop()

    def learn_once(self, now: datetime | None = None) -> int:
        """Read each service's new output into its record of what is normal.

        One that keeps restarting is seldom running at the moment of a look, and one that
        broke never is, so both are read too: what they wrote says why.
        """
        now = now or _now()
        taken = 0
        by_service: dict[str, list[ContainerDetail]] = {}
        for detail in list(self._details.values()):
            if detail.status in {"running", "restarting"} or detail.exit_code:
                by_service.setdefault(detail.service, []).append(detail)
        for service, details in by_service.items():
            known = normal.load(self.root, service)
            read = 0
            for detail in details:
                cursor = _parse(known.read_to.get(detail.name, ""))
                lines = self.backend.container_output(
                    detail.name,
                    since=cursor or now - _LEARN_LOOK_BACK,
                    until=now,
                    limit=_LEARN_LINES,
                )
                read += known.learn(
                    detail.name,
                    ((line.at, line.text) for line in lines),
                    up_since=detail.started_at,
                )
            # Saving would bring back the folder of a project deleted meanwhile.
            if read and self.root.is_dir():
                normal.save(self.root, known)
            taken += read
        return taken

    def _learn(self) -> None:
        while not self._stop.is_set():
            with contextlib.suppress(Exception):
                self.learn_once()
            self._stop.wait(LEARN_SECONDS)

    def stop(self) -> None:
        """End the recorder and the event stream it follows."""
        self._stop.set()
        process = self._process
        if process is not None and process.poll() is None:
            with contextlib.suppress(OSError):
                process.terminate()

    def _record(self, line: str) -> None:
        try:
            raw = json.loads(line)
        except ValueError:
            return
        # Some changes, like a health check that passes again, are not recorded as events.
        self._changed.set()
        event = parse_event(raw) if isinstance(raw, dict) else None
        if event is None or event.project != self.project_name:
            return
        detail = self._details.get(event.container_id)
        if detail is None:
            self._refresh()
            detail = self._details.get(event.container_id)
        self._drain.emit_raw([event_record(event, detail)])

    def run(self) -> None:
        """Record until stopped, restarting the stream if the runtime drops it."""
        if not self._beat() or not self._find_containers():
            return
        self._note_running()
        threading.Thread(target=self._keep_alive, daemon=True).start()
        threading.Thread(target=self._learn, daemon=True).start()
        failures = 0
        while not self._stop.is_set() and failures < 5:
            began = time.monotonic()
            try:
                self._process = subprocess.Popen(
                    self.backend.watch_events_command(),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    text=True,
                    errors="replace",
                )
            except OSError:
                break
            if self._stop.is_set():  # asked to stop while the stream was starting
                self.stop()
            with self._process as process:
                assert process.stdout is not None
                for line in process.stdout:
                    self._record(line)
            # A stream that ended at once means the runtime is not answering.
            failures = failures + 1 if time.monotonic() - began < 30 else 0
            self._stop.wait(5.0)
        self.stop()
        self._beat()
        self._drain.close()


ASKED_EVENT = "service.asked"


class Asked:
    """Note in the journal that a command is stopping or restarting services.

    A service that goes down because someone asked for it is not unusual, and
    only the command that asked can know. Used as a context manager around
    the runtime call; never raises. A class, not a generator: an exception
    passing through a generator context manager gets its traceback set, which
    frozen exception types refuse.
    """

    def __init__(self, action: str, service_names: list[str] | tuple[str, ...] = ()) -> None:
        self.action = action
        self.service_names = list(service_names)
        self._began = _now()

    def __enter__(self) -> Asked:
        self._began = _now()
        return self

    def __exit__(self, *raised: object) -> None:
        with contextlib.suppress(Exception):
            root = journal.journal_root()
            if root is None or not (root.parent / "recorder.json").exists():
                return
            ended = _now()
            record = {
                "schema_version": "2.0",
                "event_id": uuid.uuid4().hex,
                "event": ASKED_EVENT,
                "category": "infrastructure",
                "outcome": "success",
                "severity": "info",
                "observed_at": _stamp(ended),
                "correlation": {},
                "attributes": {
                    "action": self.action,
                    "services": self.service_names,
                    "from": _stamp(self._began),
                    "to": _stamp(ended),
                },
            }
            drain = journal.RunJournalDrain(root, session=SESSION)
            drain.emit_raw([json.dumps(record, separators=(",", ":")).encode()])
            drain.close()


def asked(root: Path, since: datetime, until: datetime) -> list[tuple[str, str, list[str]]]:
    """The times a command stopped or restarted services, as ``(from, to, services)``.

    An empty list of services means all of them.
    """
    found = []
    for event in journal.iter_events(root, since=since, session=SESSION, contains=ASKED_EVENT):
        attributes = event.get("attributes") or {}
        if event.get("event") != ASKED_EVENT:
            continue
        begin, end = str(attributes.get("from") or ""), str(attributes.get("to") or "")
        if begin and end and end >= _stamp(since) and begin <= _stamp(until):
            names = attributes.get("services")
            found.append((begin, end, [str(n) for n in names] if isinstance(names, list) else []))
    return found


def enabled(project_config: Mapping[str, Any] | None) -> bool:
    """Whether phlo.yaml leaves the recorder on (it is on unless turned off)."""
    infrastructure = (project_config or {}).get("infrastructure")
    if not isinstance(infrastructure, Mapping):
        return True
    return infrastructure.get("record_service_events") is not False


def ensure_running(
    project_root: Path | None = None,
    *,
    backend: object | None = None,
    project_name: str | None = None,
) -> bool:
    """Start the project's recorder unless one is already watching.

    Returns whether a recorder is, or was just, started. Never raises: a
    command must not fail because its services could not be watched.
    """
    try:
        from phlo.infrastructure.utils import get_project_config, get_project_name

        root = journal.journal_root(project_root)
        if root is None or not enabled(get_project_config()):
            return False
        if is_running(root):
            return True
        if backend is None:
            from phlo.infrastructure.container_backend import select_project_container_backend

            backend = select_project_container_backend()
        if not isinstance(backend, ContainerActivity):
            return False
        if not backend.project_container_details(project_name or get_project_name()):
            return False
        root.mkdir(parents=True, exist_ok=True)
        with (root.parent / "recorder.log").open("ab") as log:
            options: dict[str, Any] = (
                {"creationflags": 0x00000008 | 0x00000200}  # detached, own process group
                if os.name == "nt"
                else {"start_new_session": True}
            )
            subprocess.Popen(
                [sys.executable, "-m", "phlo.runs.recorder", str(root.parent.parent.parent)],
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                cwd=str(root.parent.parent.parent),
                **options,
            )
        return True
    except Exception:  # noqa: BLE001  # reason: watching services must never fail the command
        return False


def main(argv: list[str] | None = None) -> int:
    """Entry point of the recorder process."""
    arguments = sys.argv[1:] if argv is None else argv
    project_root = Path(arguments[0]) if arguments else Path.cwd()
    os.chdir(project_root)
    from phlo.infrastructure.container_backend import select_project_container_backend
    from phlo.infrastructure.utils import get_project_name

    root = journal.journal_root(project_root)
    backend = select_project_container_backend()
    if root is None or not isinstance(backend, ContainerActivity):
        return 1
    Recorder(root, backend, get_project_name()).run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
