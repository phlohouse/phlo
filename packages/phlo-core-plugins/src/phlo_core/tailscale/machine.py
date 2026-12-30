"""Bring Tailscale to a machine of ``phlo host add``, and run it there.

Such a machine is a bare Linux whose disk alone stays, so phlo puts Tailscale's own build in
the home folder on that disk and runs ``tailscaled`` beside the project's services.

It runs with a network interface of its own, and never with ``--tun=userspace-networking``.
That mode passes whatever arrives from the network on to the same port of 127.0.0.1, where
the project's database and other services listen that ask nobody who they are.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import platform
import re
import signal
import subprocess
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import TYPE_CHECKING

from phlo.capabilities.private_networks import PrivateNetworkError

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Sequence

VERSION = "1.106.6"
_DOWNLOADS = {
    "x86_64": ("amd64", "c5913f5e0ffe507759df6bdc318c6668b808dd798dd48ccdb085403c3b702eb7"),
    "aarch64": ("arm64", "76acc25127c51ea02241030e996e986144d8b9e1097140bba84bd37853ed0c28"),
}
_PROGRAMS = ("tailscale", "tailscaled")
_INTERFACE = Path("/dev/net/tun")
_PROCESSES = Path("/proc")
_LINK = re.compile(r"https://\S+")
_START_SECONDS = 30.0
_STOP_SECONDS = 10.0
# How long somebody has to open the link and agree.
_AGREE_SECONDS = 900.0
_LAST_CHARACTERS = 600


def programs() -> Path:
    """Where they go: on the PATH of everything on the machine, and on its disk."""
    return Path.home() / ".local" / "bin"


def start(folder: Path, socket: Path, progress: Callable[[str], None]) -> None:
    """Have ``tailscaled`` listening at ``socket``. Several may ask for it at once."""
    if not _INTERFACE.exists():
        raise PrivateNetworkError(
            f"Tailscale cannot run on this machine, because it has no {_INTERFACE}."
        )
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with _one_at_a_time(folder):
        if _running(folder) is not None and _answers(socket, folder, None):
            return
        # The disk keeps them, also when a later phlo comes with another version.
        installed = folder / "version"
        if not all((programs() / name).is_file() for name in _PROGRAMS) or (
            not installed.is_file() or installed.read_text("ascii") != VERSION
        ):
            progress(f"Installing Tailscale {VERSION} on the machine")
            _install(programs())
            installed.write_text(VERSION, "ascii")
        socket.parent.mkdir(parents=True, exist_ok=True)
        socket.unlink(missing_ok=True)
        with (folder / "tailscaled.log").open("wb") as log:
            started = subprocess.Popen(
                [
                    str(programs() / "tailscaled"),
                    f"--statedir={folder}",
                    f"--socket={socket}",
                ],
                cwd=folder,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                # It goes on when the command that started it ends, or is interrupted.
                start_new_session=True,
            )
        _pid_file(folder).write_text(str(started.pid), "ascii")
        # Whoever started it hears when it ends, so that nothing is left of it.
        threading.Thread(target=started.wait, daemon=True).start()
        if not _answers(socket, folder, started):
            _end(folder)
            said = (folder / "tailscaled.log").read_text("utf-8", "replace").strip()
            raise PrivateNetworkError(
                f"Tailscale will not start on this machine: {said[-_LAST_CHARACTERS:]}"
            )


def stop(folder: Path) -> None:
    """Stop it, if it runs."""
    if folder.is_dir():
        with _one_at_a_time(folder):
            _end(folder)


def sign_in(
    program: Sequence[str], name: str, server: str | None, show: Callable[[str], None]
) -> None:
    """Add this computer to somebody's network, by a link that they open."""
    command = [
        *program,
        "up",
        "--reset",
        f"--hostname={name}",
        # The machine's own names and firewall stay as they are.
        "--accept-dns=false",
        "--netfilter-mode=off",
        f"--timeout={_AGREE_SECONDS:g}s",
        *([f"--login-server={server}"] if server else []),
    ]
    joining = subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    assert joining.stdout is not None
    said, shown = "", set()
    try:
        for line in joining.stdout:
            said += line
            if (link := _LINK.search(line)) and link[0] not in shown:
                shown.add(link[0])
                show(link[0])
        ended = joining.wait()
    except BaseException:
        joining.terminate()
        joining.wait()
        raise
    finally:
        joining.stdout.close()
    if ended:
        raise PrivateNetworkError(
            "The machine did not join the Tailscale network: "
            + (said.strip()[-_LAST_CHARACTERS:].rstrip(".") or "it did not say why")
            + "."
        )


@contextlib.contextmanager
def _one_at_a_time(folder: Path) -> Generator[None]:
    import fcntl  # Only Linux gets here.

    with (folder / "lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _pid_file(folder: Path) -> Path:
    return folder / "tailscaled.pid"


def _running(folder: Path) -> int | None:
    """Its process. After a sleep the number may be that of another program."""
    try:
        number = int(_pid_file(folder).read_text("ascii"))
        command = (_PROCESSES / str(number) / "cmdline").read_bytes()
    except (OSError, ValueError):
        return None
    return number if f"--statedir={folder}".encode() in command.split(b"\0") else None


def _end(folder: Path) -> None:
    number = _running(folder)
    for sent in (signal.SIGTERM, signal.SIGKILL):
        if number is None:
            break
        with contextlib.suppress(ProcessLookupError):
            os.kill(number, sent)
        deadline = time.monotonic() + _STOP_SECONDS
        while (number := _running(folder)) is not None and time.monotonic() < deadline:
            time.sleep(0.1)
    _pid_file(folder).unlink(missing_ok=True)


def _answers(socket: Path, folder: Path, started: subprocess.Popen[bytes] | None) -> bool:
    """Wait until it takes questions. False when it ended, or never does."""
    import socket as sockets

    deadline = time.monotonic() + _START_SECONDS
    while time.monotonic() < deadline:
        with sockets.socket(sockets.AF_UNIX) as line, contextlib.suppress(OSError):
            line.connect(str(socket))
            return True
        # One that was only just started has no command line yet, by which it is known later.
        ended = _running(folder) is None if started is None else started.poll() is not None
        if ended:
            return False
        time.sleep(0.1)
    return False


def _install(where: Path) -> None:
    """Put Tailscale's own build there, once it is what phlo was made with."""
    if platform.machine() not in _DOWNLOADS:
        raise PrivateNetworkError(f"phlo has no Tailscale download for {platform.machine()}.")
    kind, wanted = _DOWNLOADS[platform.machine()]
    address = f"https://pkgs.tailscale.com/stable/tailscale_{VERSION}_{kind}.tgz"
    where.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=where) as half:
        archive = Path(half) / "tailscale.tgz"
        try:
            _download(address, archive)
        except (OSError, urllib.error.URLError) as exc:
            raise PrivateNetworkError(f"{address} could not be downloaded: {exc}") from exc
        with archive.open("rb") as content:
            found = hashlib.file_digest(content, "sha256").hexdigest()
        if found != wanted:
            raise PrivateNetworkError(
                f"{address} is not the file that phlo expects, so it was not installed."
            )
        with tarfile.open(archive) as packed:
            for name in _PROGRAMS:
                member = packed.extractfile(f"tailscale_{VERSION}_{kind}/{name}")
                assert member is not None
                program = Path(half) / name
                with member, program.open("wb") as copy:
                    while part := member.read(1024 * 1024):
                        copy.write(part)
                program.chmod(0o755)
                program.replace(where / name)


def _download(address: str, to: Path) -> None:
    with urllib.request.urlopen(address, timeout=60) as answer, to.open("wb") as copy:
        while part := answer.read(1024 * 1024):
            copy.write(part)
