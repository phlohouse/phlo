"""Receive Trino query-completed events and keep one JSON line per query.

Trino's HTTP event listener posts every completed query here. Each event is
reduced to a small record (who, which SQL, when, how long, rows, bytes,
state) and appended to a daily file ``queries-YYYY-MM-DD.jsonl`` in the data
directory. Files older than ``retention_days`` (settings file) are deleted;
without the setting nothing is ever deleted. Standard library only.
"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

DATA_DIR = Path(os.environ.get("AUDIT_DATA_DIR", "/data"))
SETTINGS = Path(os.environ.get("AUDIT_SETTINGS", "/etc/trino-audit/settings.json"))
PORT = int(os.environ.get("AUDIT_PORT", "8080"))
MAX_BODY = 4 * 1024 * 1024
ENGINES = {"trino", "trino-preview"}
FILE_PATTERN = re.compile(r"^queries-(\d{4}-\d{2}-\d{2})\.jsonl$")
_DURATION = re.compile(
    r"^P(?:(\d+(?:\.\d+)?)D)?(?:T(?:(\d+(?:\.\d+)?)H)?(?:(\d+(?:\.\d+)?)M)?(?:(\d+(?:\.\d+)?)S)?)?$"
)
_lock = threading.Lock()


def millis(value: object) -> int | None:
    """Milliseconds from a Trino duration (ISO-8601 text or seconds as a number)."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return round(value * 1000)
    match = _DURATION.match(str(value))
    if not match:
        return None
    days, hours, minutes, seconds = (float(part or 0) for part in match.groups())
    return round(((days * 24 + hours) * 60 + minutes) * 60000 + seconds * 1000)


def _instant(value: object) -> datetime | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return datetime.fromtimestamp(value, UTC)
    # Trino writes nanoseconds; keep the microseconds datetime understands.
    text = re.sub(r"(\.\d{6})\d+", r"\1", str(value).replace("Z", "+00:00"))
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _tables(metadata: dict) -> list[str]:
    names = []
    for table in metadata.get("tables") or []:
        if isinstance(table, dict):
            parts = (table.get("catalog"), table.get("schema"), table.get("table"))
            names.append(".".join(str(part) for part in parts if part))
    return names[:50]


def to_record(event: dict, engine: str) -> dict:
    """The audit record for one QueryCompletedEvent (Trino 484 field names)."""
    metadata = event.get("metadata") or {}
    context = event.get("context") or {}
    statistics = event.get("statistics") or {}
    failure = event.get("failureInfo") or {}
    ended = _instant(event.get("endTime")) or datetime.now(UTC)
    created = _instant(event.get("createTime"))
    error = failure.get("errorCode") or {}
    failed = bool(failure) or str(metadata.get("queryState", "")).upper() == "FAILED"
    duration = round((ended - created).total_seconds() * 1000) if created else None
    return {
        "timestamp": ended.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "engine": engine,
        "query_id": metadata.get("queryId"),
        "user": context.get("user"),
        "principal": context.get("principal"),
        "source": context.get("source"),
        "client_address": context.get("remoteClientAddress"),
        "query_type": context.get("queryType"),
        "tables": _tables(metadata),
        "status": "error" if failed else "ok",
        "error_name": error.get("name"),
        "error_type": error.get("type"),
        "error_message": failure.get("failureMessage"),
        "sql": metadata.get("query"),
        "duration_ms": duration,
        "wall_ms": millis(statistics.get("wallTime")),
        "cpu_ms": millis(statistics.get("cpuTime")),
        "rows": statistics.get("processedInputRows"),
        "bytes": statistics.get("processedInputBytes"),
        "output_rows": statistics.get("outputRows"),
        "written_rows": statistics.get("writtenRows"),
        "peak_memory_bytes": statistics.get("peakUserMemoryBytes"),
    }


def append(record: dict) -> None:
    day = record["timestamp"][:10]
    line = json.dumps(record, separators=(",", ":"), ensure_ascii=False) + "\n"
    with _lock, (DATA_DIR / f"queries-{day}.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(line)
        handle.flush()
        os.fsync(handle.fileno())


def retention_days() -> int | None:
    try:
        value = json.loads(SETTINGS.read_text(encoding="utf-8")).get("retention_days")
    except (OSError, ValueError):
        return None
    return value if isinstance(value, int) and value > 0 else None


def prune() -> None:
    days = retention_days()
    if days is None:
        return
    cutoff = (datetime.now(UTC) - timedelta(days=days)).date().isoformat()
    for path in DATA_DIR.glob("queries-*.jsonl"):
        match = FILE_PATTERN.match(path.name)
        if match and match.group(1) < cutoff:
            path.unlink(missing_ok=True)
            print(f"trino-audit: removed {path.name} (older than {days} days)", flush=True)


def _prune_forever() -> None:
    while True:
        try:
            prune()
        except OSError as exc:
            print(f"trino-audit: retention failed: {exc}", file=sys.stderr, flush=True)
        time.sleep(3600)


class Handler(BaseHTTPRequestHandler):
    server_version = "trino-audit"

    def _reply(self, status: int, body: bytes = b"") -> None:
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        self._reply(200 if urlparse(self.path).path == "/healthz" else 404, b"ok")

    def do_POST(self) -> None:
        url = urlparse(self.path)
        engine = (parse_qs(url.query).get("engine") or ["trino"])[0]
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            self._reply(400)
            return
        if url.path != "/events" or engine not in ENGINES:
            self._reply(404)
        elif not 0 < length <= MAX_BODY:
            self._reply(413 if length else 400)
        else:
            try:
                event = json.loads(self.rfile.read(length))
                append(to_record(event, engine))
            except (ValueError, AttributeError, TypeError):
                self._reply(400)
            except OSError as exc:
                # Trino retries on a non-2xx answer, so a full disk is not silent.
                print(f"trino-audit: could not store an event: {exc}", file=sys.stderr, flush=True)
                self._reply(500)
            else:
                self._reply(204)

    def log_message(self, format, *args):
        # Per-request access lines would drown the useful log; keep it quiet.
        return


if __name__ == "__main__":
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    threading.Thread(target=_prune_forever, daemon=True).start()
    print(f"trino-audit: listening on :{PORT}, writing to {DATA_DIR}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
