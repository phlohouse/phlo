"""Tailscale as a private network: what it is asked, and whom phlo believes."""

from __future__ import annotations

import json
import os
import socket
import sys
from pathlib import Path
from typing import Any

import pytest
from phlo.capabilities.private_networks import (
    NetworkHere,
    NotRecognisedError,
    PrivateNetwork,
    PrivateNetworkError,
    Visitor,
)

from phlo_core.tailscale import network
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
