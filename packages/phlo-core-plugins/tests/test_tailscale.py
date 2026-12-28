"""Tailscale as a private network: what it is asked, and whom phlo believes."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import sys
import tarfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from phlo.capabilities.private_networks import (
    InstallsItself,
    NetworkHere,
    NotRecognisedError,
    PrivateNetwork,
    PrivateNetworkError,
    Visitor,
)

from phlo_core.tailscale import machine, network
from phlo_core.tailscale.network import Tailscale
from phlo_core.tailscale.plugin import TailscaleResourceProvider

ANA = {"LoginName": "ana@example.com", "DisplayName": "Ana"}
NAME = "shop.example.ts.net"
STATUS = {
    "BackendState": "Running",
    "CertDomains": [NAME],
    "Self": {"DNSName": f"{NAME}.", "UserID": 7},
    "User": {"7": ANA},
}
# Answers from a file, and writes down what it was asked.
PROGRAM = f"""#!{sys.executable}
import json, pathlib, sys
here = pathlib.Path(__file__).parent
with (here / "asked").open("a") as asked:
    asked.write(json.dumps(sys.argv[1:]) + "\\n")
answers = json.loads((here / "answers").read_text())
words = [word for word in sys.argv[1:] if not word.startswith("--socket")]
said = answers.get(" ".join(words), answers.get(words[0], ""))
if isinstance(said, str) and said.startswith("!"):
    sys.exit(said[1:])
print(said if isinstance(said, str) else json.dumps(said))
"""


class Fake:
    """The ``tailscale`` program, with the answers that a test gives it."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        program = folder / "tailscale"
        program.write_text(PROGRAM, "utf-8")
        program.chmod(0o755)
        self.says({})

    def says(self, answers: dict[str, Any]) -> None:
        (self.folder / "answers").write_text(json.dumps({"status": STATUS} | answers), "utf-8")

    def asked(self) -> list[str]:
        lines = (self.folder / "asked").read_text("utf-8").splitlines()
        return [" ".join(json.loads(line)) for line in lines]


@pytest.fixture
def program(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Fake:
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(Tailscale, "_listens", lambda _self: True)
    return Fake(tmp_path)


@pytest.fixture
def from_tailscale(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Tailscale, "_comes_from_tailscale", lambda *_: True)


def _headers(login: str = "ana@example.com", address: str = "100.64.0.2") -> dict[str, str]:
    return {"tailscale-user-login": login, "x-forwarded-for": address}


def test_the_package_brings_it() -> None:
    (spec,) = TailscaleResourceProvider().get_private_networks()
    assert spec.name == "tailscale" and isinstance(spec.provider, PrivateNetwork)
    assert isinstance(spec.provider, InstallsItself)


def test_this_computer_has_a_name_and_an_owner(program: Fake) -> None:
    assert Tailscale().here() == NetworkHere(NAME, "ana@example.com")
    program.says({"status": STATUS | {"Self": {"DNSName": f"{NAME}.", "Tags": ["tag:server"]}}})
    assert Tailscale().here() == NetworkHere(NAME, None)


@pytest.mark.parametrize(
    ("status", "said"),
    [
        ({"BackendState": "NeedsLogin"}, "tailscale up"),
        (STATUS | {"CertDomains": None}, "Turn on HTTPS Certificates"),
        (STATUS | {"Self": {}}, "Turn on MagicDNS"),
        ("!failed to connect to local tailscaled", "failed to connect"),
        ("what", "cannot read"),
    ],
)
def test_a_computer_that_cannot_have_an_address_says_what_to_do(
    program: Fake, status: Any, said: str
) -> None:
    program.says({"status": status})
    with pytest.raises(PrivateNetworkError, match=said):
        Tailscale().here()


def test_a_tailscale_that_does_not_run_is_not_waited_for(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    program = Fake(tmp_path)
    program.says({"serve": {}})
    at = tmp_path / "s.sock"
    tailscale = Tailscale(at)
    with pytest.raises(PrivateNetworkError, match="not running"):
        tailscale.published()
    with socket.socket(socket.AF_UNIX) as daemon:
        daemon.bind(str(at))
        daemon.listen()
        assert tailscale.published() == {}
    # It has stopped, and left its socket behind.
    with pytest.raises(PrivateNetworkError, match="not running"):
        tailscale.published()
    assert len(program.asked()) == 1


def test_a_computer_without_tailscale_says_where_to_get_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(network, "_ON_A_MAC", tmp_path / "none")
    with pytest.raises(PrivateNetworkError, match="not installed"):
        Tailscale().published()


def test_it_serves_paths_and_stops_only_those(program: Fake) -> None:
    web = {
        f"{NAME}:443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:3001"}, "/x": {"Path": "/"}}},
        f"{NAME}:8443": {"Handlers": {"/": {"Text": "hello"}}},
    }
    program.says({"serve status --json": {"Web": web}})
    here = Tailscale().with_options({"socket": "/tmp/other.sock"})
    assert here.published() == {
        443: {"/": "http://127.0.0.1:3001", "/x": "/"},
        8443: {"/": "hello"},
    }
    here.publish(443, {"/": "http://127.0.0.1:3001"})
    here.withdraw(443, ("/", "/gone"))
    at = "--socket=/tmp/other.sock serve"
    assert program.asked() == [
        f"{at} status --json",
        f"{at} --bg --yes --https=443 --set-path=/ http://127.0.0.1:3001",
        f"{at} status --json",
        f"{at} --yes --https=443 --set-path=/ off",
    ]
    with pytest.raises(PrivateNetworkError, match="no option color"):
        Tailscale().with_options({"color": "red"})


def test_someone_who_may_not_serve_hears_how_to(program: Fake) -> None:
    program.says({"serve": "!Access denied: serve config denied"})
    with pytest.raises(PrivateNetworkError, match="--operator="):
        Tailscale().publish(443, {"/": "http://127.0.0.1:3001"})


@pytest.mark.usefixtures("from_tailscale")
def test_a_person_is_who_tailscale_says_the_device_belongs_to(program: Fake) -> None:
    program.says({"whois": {"Node": {}, "UserProfile": ANA}})
    assert Tailscale().visitor(_headers(), None) == Visitor("ana@example.com", "Ana")
    assert program.asked() == ["whois --json 100.64.0.2"]
    # Tailscale encodes a name that is not plain ASCII.
    program.says({"whois": {"Node": {}, "UserProfile": {"LoginName": "zoë@example.com"}}})
    encoded = _headers("=?utf-8?q?zo=C3=AB@example.com?=")
    assert Tailscale().visitor(encoded, None).login == "zoë@example.com"


@pytest.mark.usefixtures("from_tailscale")
@pytest.mark.parametrize(
    ("headers", "whois"),
    [
        ({}, {"UserProfile": ANA}),
        # From the internet, through Funnel: an address and no name.
        ({"x-forwarded-for": "100.64.0.2"}, {"UserProfile": ANA}),
        (_headers(address="100.64.0.2, 1.2.3.4"), {"UserProfile": ANA}),
        (_headers(address="--help"), {"UserProfile": ANA}),
        (_headers("eve@example.com"), {"UserProfile": ANA}),
        (_headers("tagged-devices"), {"Node": {"Tags": ["tag:ci"]}, "UserProfile": ANA}),
        (_headers(), {"Node": {"Tags": ["tag:ci"]}, "UserProfile": ANA}),
        (_headers(), {}),
    ],
)
def test_nobody_else_is_let_in(program: Fake, headers: dict[str, str], whois: Any) -> None:
    program.says({"whois": whois})
    with pytest.raises(NotRecognisedError):
        Tailscale().visitor(headers, None)


@pytest.mark.skipif(not Path("/proc/net/tcp").exists(), reason="only Linux tells whose it is")
def test_only_a_connection_of_tailscales_own_user_counts(
    program: Fake, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    program.says({"whois": {"Node": {}, "UserProfile": ANA}})
    daemon = tmp_path / "tailscaled.sock"
    daemon.touch()
    here = Tailscale(daemon)
    with (
        socket.create_server(("127.0.0.1", 0)) as server,
        socket.create_connection(server.getsockname()) as client,
    ):
        mine = client.getsockname()
        assert here.visitor(_headers(), mine).login == "ana@example.com"
        monkeypatch.setattr(network, "_user_of", lambda _connection: os.getuid() + 1)
        with pytest.raises(NotRecognisedError, match="did not come from Tailscale"):
            here.visitor(_headers(), mine)
        monkeypatch.undo()
        monkeypatch.setenv("PATH", str(tmp_path))
        for unknown in (None, ("127.0.0.1", 1), ("::1", mine[1])):
            with pytest.raises(NotRecognisedError, match="did not come from Tailscale"):
                here.visitor(_headers(), unknown)
        with pytest.raises(NotRecognisedError, match="did not come from Tailscale"):
            Tailscale(tmp_path / "gone").visitor(_headers(), mine)


MINE, OTHER = "0100007F:9C40", "0100007F:9C41"


def _listed(*rows: tuple[str, str, int]) -> str:
    lines = [
        f"{number}: {address} 0100007F:1F90 {state} 00000000:00000000 00:00000000 00000000 {user} 0"
        for number, (address, state, user) in enumerate(rows)
    ]
    return "\n".join(["sl local_address rem_address st", *lines])


@pytest.mark.skipif(sys.byteorder != "little", reason="the addresses are written for one order")
@pytest.mark.parametrize(
    ("looks", "user"),
    [
        # The kernel left it out at first, because others opened and closed meanwhile.
        ([_listed(), _listed((MINE, "01", 7))], 7),
        # The port was used before, for a connection that is closed.
        ([_listed((MINE, "06", 0), (MINE, "01", 7))], 7),
        # Somebody else has a connection from the same port to another place.
        ([_listed((MINE, "01", 7), (MINE, "01", 8))], None),
        ([_listed((OTHER, "01", 7))] * 3, None),
    ],
)
def test_the_kernels_list_says_whose_a_connection_is(
    looks: list[str], user: int | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    left = iter(looks)
    listing = SimpleNamespace(read_text=lambda _encoding: next(left))
    monkeypatch.setattr(network, "_CONNECTIONS", listing)
    assert network._user_of(("127.0.0.1", 40000)) == user


# -- on a machine of phlo's own

DAEMON = f"""#!{sys.executable}
import pathlib, socket, sys, time
given = dict(word.split("=", 1) for word in sys.argv[1:])
folder = pathlib.Path(given["--statedir"])
with (folder / "starts").open("a") as starts:
    starts.write("x")
if (folder / "broken").exists():
    sys.exit("no interface today")
with socket.socket(socket.AF_UNIX) as line:
    line.bind(given["--socket"])
    line.listen()
    time.sleep(600)
"""
UP = f"""#!{sys.executable}
import sys
print(*sys.argv[1:], file=sys.stderr)
print("To authenticate, visit:")
print("  https://login.example.com/a/1")
print("  https://login.example.com/a/1")
sys.exit("expired" if "late" in " ".join(sys.argv) else 0)
"""


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A machine that can run it, with a download that holds stand-ins."""
    content = tmp_path / f"tailscale_{machine.VERSION}_amd64"
    content.mkdir()
    (content / "tailscale").write_text(UP, "utf-8")
    (content / "tailscaled").write_text(DAEMON, "utf-8")
    packed = tmp_path / "tailscale.tgz"
    with tarfile.open(packed, "w:gz") as archive:
        archive.add(content, content.name)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(machine, "_INTERFACE", tmp_path)
    monkeypatch.setattr(machine.platform, "machine", lambda: "x86_64")
    digest = hashlib.sha256(packed.read_bytes()).hexdigest()
    monkeypatch.setattr(machine, "_DOWNLOADS", {"x86_64": ("amd64", digest)})
    monkeypatch.setattr(machine, "_download", lambda _address, to: shutil.copy(packed, to))
    return tmp_path


@pytest.mark.skipif(sys.platform != "linux", reason="phlo's machines run Linux")
def test_phlo_brings_it_to_a_machine_of_its_own(home: Path) -> None:
    folder, at, said = home / "state", home / "run" / "t.sock", []
    machine.start(folder, at, said.append)
    machine.start(folder, at, said.append)
    assert said == [f"Installing Tailscale {machine.VERSION} on the machine"]
    assert (folder / "starts").read_text() == "x"
    # Its state holds the machine's own key.
    assert folder.stat().st_mode & 0o077 == 0
    machine.stop(folder)
    assert not (folder / "tailscaled.pid").exists()
    # After a sleep the same number can be another program, which nobody stops.
    (folder / "tailscaled.pid").write_text(str(os.getpid()))
    machine.stop(folder)
    machine.start(folder, at, said.append)
    machine.stop(folder)
    assert len(said) == 1
    # A later phlo brings another version.
    (folder / "version").write_text("1.0.0")
    machine.start(folder, at, said.append)
    machine.stop(folder)
    assert len(said) == 2
    (folder / "broken").touch()
    with pytest.raises(PrivateNetworkError, match="no interface today"):
        machine.start(folder, at, said.append)
    assert len(said) == 2


@pytest.mark.skipif(sys.platform != "linux", reason="phlo's machines run Linux")
def test_one_that_was_only_just_started_is_waited_for(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder, at = home / "state", home / "run" / "t.sock"
    with monkeypatch.context() as early:
        # The kernel shows no command line until the program is loaded.
        early.setattr(machine, "_running", lambda _folder: None)
        machine.start(folder, at, lambda _said: None)
    machine.stop(folder)
    assert not (folder / "tailscaled.pid").exists()


def test_another_file_than_expected_is_not_installed(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(machine, "_DOWNLOADS", {"x86_64": ("amd64", "0" * 64)})
    with pytest.raises(PrivateNetworkError, match="not the file that phlo expects"):
        machine.start(home / "state", home / "t.sock", print)
    assert not any(machine.programs().iterdir())
    monkeypatch.setattr(machine, "_INTERFACE", home / "none")
    with pytest.raises(PrivateNetworkError, match="cannot run on this machine"):
        machine.start(home / "state", home / "t.sock", print)


def test_the_link_to_sign_in_is_shown_once(home: Path) -> None:
    program = home / "up"
    program.write_text(UP, "utf-8")
    program.chmod(0o755)
    shown: list[str] = []
    machine.sign_in([str(program)], "shop-1", None, shown.append)
    assert shown == ["https://login.example.com/a/1"]
    with pytest.raises(PrivateNetworkError, match="expired"):
        machine.sign_in([str(program)], "late", "https://net.example.com", shown.append)


def test_a_machine_that_is_in_the_network_is_not_asked_again(
    program: Fake, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[Any] = []
    monkeypatch.setattr(machine, "sign_in", lambda *given: asked.append(given[1:3]))
    here = Tailscale().with_options({"server": "https://net.example.com"})
    here.join("shop-1", print)
    assert asked == []
    program.says({"status": {"BackendState": "NeedsLogin"}})
    here.join("shop-1", print)
    assert asked == [("shop-1", "https://net.example.com")]
    with pytest.raises(PrivateNetworkError, match="must start with https"):
        Tailscale().with_options({"server": "http://net.example.com"})
