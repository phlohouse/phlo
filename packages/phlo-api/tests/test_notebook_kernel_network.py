"""Kernel network modes of the notebook kernel host: sealed, lakehouse and open."""

from __future__ import annotations

import logging
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from phlo_api import notebook_gateway as gateway

HOST_FILES = Path(gateway.__file__).parent

# Docker bridge: default route via 172.18.0.1, own subnet 172.18.0.0/16.
ROUTES = (
    "Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\tMTU\tWindow\tIRTT\n"
    "eth0\t00000000\t010012AC\t0003\t0\t0\t0\t00000000\t0\t0\t0\n"
    "eth0\t000012AC\t00000000\t0001\t0\t0\t0\t0000FFFF\t0\t0\t0\n"
)


# The kernel host runs only inside Linux containers. Lakehouse-mode probes bind
# the container's own address, faked here as 127.0.0.2, which only Linux routes
# to loopback (macOS has 127.0.0.1 alone).
linux_loopback_range = pytest.mark.skipif(
    sys.platform != "linux", reason="binds 127.0.0.2, which only Linux routes to loopback"
)


class FakeNetwork:
    """Records probe connections and answers from a set of reachable targets."""

    def __init__(self, reachable: set[str], own: str = "127.0.0.2") -> None:
        self.reachable = reachable
        self.own = own
        self.calls: list[tuple[str, int]] = []

    def connect(self, uid: int, address: str, port: int) -> bool:
        self.calls.append((address, port))
        if address == "127.0.0.1":
            return "loopback" in self.reachable
        if address == self.own:
            return "lakehouse" in self.reachable
        return "internet" in self.reachable

    def verify(self, mode: str) -> None:
        gateway.verify_kernel_network(
            20001, mode, connect=self.connect, own_address=lambda: self.own
        )


def test_default_mode_is_sealed() -> None:
    assert gateway.parse_kernel_network(None) == "sealed"
    assert gateway.parse_kernel_network("") == "sealed"


def test_unknown_mode_refuses_to_start() -> None:
    with pytest.raises(SystemExit, match="Unknown PHLO_NOTEBOOK_KERNEL_NETWORK 'wide'"):
        gateway.parse_kernel_network("wide")


def test_sealed_passes_when_nothing_is_reachable() -> None:
    network = FakeNetwork(set())
    network.verify("sealed")
    assert network.calls == [("127.0.0.1", network.calls[0][1])]


def test_sealed_refuses_when_loopback_connects() -> None:
    with pytest.raises(SystemExit, match="can open network connections"):
        FakeNetwork({"loopback"}).verify("sealed")


@linux_loopback_range
def test_lakehouse_passes_when_only_the_lakehouse_is_reachable() -> None:
    network = FakeNetwork({"lakehouse"})
    network.verify("lakehouse")
    assert ("1.1.1.1", 443) in network.calls


@linux_loopback_range
def test_lakehouse_refuses_when_the_lakehouse_is_unreachable() -> None:
    with pytest.raises(SystemExit, match="cannot reach the lakehouse network"):
        FakeNetwork(set()).verify("lakehouse")


@linux_loopback_range
def test_lakehouse_refuses_when_the_internet_is_reachable() -> None:
    with pytest.raises(SystemExit, match="loopback or the internet"):
        FakeNetwork({"lakehouse", "internet"}).verify("lakehouse")


@linux_loopback_range
def test_lakehouse_refuses_when_loopback_is_reachable() -> None:
    with pytest.raises(SystemExit, match="loopback or the internet"):
        FakeNetwork({"lakehouse", "loopback"}).verify("lakehouse")


def test_open_skips_the_probe_and_warns(caplog: pytest.LogCaptureFixture) -> None:
    network = FakeNetwork({"lakehouse", "internet", "loopback"})
    with caplog.at_level(logging.WARNING, logger="phlo.notebook_gateway"):
        network.verify("open")
    assert network.calls == []
    assert "PHLO_NOTEBOOK_KERNEL_NETWORK=open" in caplog.text
    assert "internet" in caplog.text


def test_real_probe_sees_loopback_for_the_current_user() -> None:
    """Without firewall rules the real probe connects, so sealed would refuse."""
    import os

    if os.geteuid() != 0:
        pytest.skip("the real probe switches users and needs root")  # reason: setuid needs root
    with pytest.raises(SystemExit, match="can open network connections"):
        gateway.verify_kernel_network(65534, "sealed")


def test_lakehouse_networks_find_the_subnet_and_the_gateway() -> None:
    subnets, gateways = gateway.lakehouse_networks(ROUTES)
    assert subnets == ["172.18.0.0/16"]
    assert gateways == ["172.18.0.1"]


def test_lakehouse_networks_cover_every_attached_network() -> None:
    routes = ROUTES + "eth1\t0000FEAC\t00000000\t0001\t0\t0\t0\t0000FFFF\t0\t0\t0\n"
    subnets, _ = gateway.lakehouse_networks(routes)
    assert subnets == ["172.18.0.0/16", "172.254.0.0/16"]


def test_lakehouse_networks_without_a_network_are_empty() -> None:
    assert gateway.lakehouse_networks(ROUTES.splitlines()[0]) == ([], [])


def test_isolated_launcher_validates_its_mode(tmp_path: Path) -> None:
    assert gateway.IsolatedLauncher(tmp_path).kernel_network == "sealed"
    assert gateway.IsolatedLauncher(tmp_path, "lakehouse").kernel_network == "lakehouse"
    with pytest.raises(SystemExit):
        gateway.IsolatedLauncher(tmp_path, "everything")


def test_entrypoint_is_valid_shell_and_wires_every_mode() -> None:
    script = HOST_FILES / "notebook_host" / "entrypoint.sh"
    shell = shutil.which("sh")
    assert shell is not None
    subprocess.run([shell, "-n", str(script)], check=True)
    text = script.read_text(encoding="utf-8")
    for mode in ("sealed", "lakehouse", "open"):
        assert mode in text
    assert '--kernel-network "$MODE"' in text
    assert "127.0.0.11" in text


def test_entrypoint_rejects_an_unknown_mode() -> None:
    script = HOST_FILES / "notebook_host" / "entrypoint.sh"
    done = subprocess.run(
        ["/bin/sh", str(script)],
        env={"PATH": "/usr/bin:/bin", "PHLO_NOTEBOOK_KERNEL_NETWORK": "wide"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 1
    assert "Unknown PHLO_NOTEBOOK_KERNEL_NETWORK 'wide'" in done.stderr


def test_service_manifest_passes_the_mode_to_the_container() -> None:
    manifest = (HOST_FILES / "notebook-kernels.yaml").read_text(encoding="utf-8")
    assert "PHLO_NOTEBOOK_KERNEL_NETWORK: ${PHLO_NOTEBOOK_KERNEL_NETWORK:-sealed}" in manifest


def test_main_requires_a_token_file(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        gateway.main(["--kernel-network", "sealed"])
    assert exit_info.value.code == 2
    assert "--token-file is required" in capsys.readouterr().err


def test_main_rejects_an_unknown_mode_before_reading_the_token(tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="Unknown PHLO_NOTEBOOK_KERNEL_NETWORK 'wide'"):
        gateway.main(["--token-file", str(tmp_path / "missing"), "--kernel-network", "wide"])


def test_main_prints_lakehouse_networks_without_a_token(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        Path, "read_text", lambda self, *a, **k: ROUTES if str(self) == "/proc/net/route" else ""
    )
    gateway.main(["--print-lakehouse-networks"])
    assert capsys.readouterr().out.split("\n")[:2] == ["net 172.18.0.0/16", "gateway 172.18.0.1"]


class _SlowStartLauncher(gateway.SameUserLauncher):
    """A kernel that takes longer than jupyter_client's one-second heartbeat window to start."""

    def spawn(self, kernel, python, connection):
        folder = self.kernel_folder(kernel)
        log = (folder / "kernel.log").open("ab")
        boot = (
            "import runpy, sys, time; time.sleep(2.5); "
            f"sys.argv = ['ipykernel_launcher', '-f', {str(connection)!r}]; "
            "runpy.run_module('ipykernel_launcher', run_name='__main__')"
        )
        try:
            return subprocess.Popen(
                [python, "-c", boot],
                env=gateway._kernel_environment(folder),
                cwd=folder / "work",
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                process_group=0,
            )
        finally:
            log.close()


@pytest.mark.timeout(120)
def test_a_kernel_slower_than_the_first_heartbeat_still_starts(tmp_path_factory):
    """A busy host (macOS CI) can miss the first heartbeat; that is not a dead kernel."""
    pytest.importorskip("jupyter_client")
    pytest.importorskip("ipykernel")
    import asyncio
    import tempfile

    # IPC paths must stay short, so not under pytest's long tmp_path.
    root = Path(tempfile.mkdtemp(prefix="pk-"))
    try:
        launcher = _SlowStartLauncher(root / "host")
        launcher.prepare()

        async def scenario() -> gateway.Kernel:
            host = gateway.KernelHost(launcher)
            kernel = await host.start("a" * 16, [])
            for _ in range(600):
                if kernel.state in {"ready", "failed"}:
                    break
                await asyncio.sleep(0.1)
            await host.stop_all()
            return kernel

        kernel = asyncio.run(scenario())
        assert kernel.state == "ready", kernel.message
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_a_kernel_whose_process_exited_is_not_waited_for():
    class Exited:
        def poll(self):
            return 1

    class Running:
        def poll(self):
            return None

    kernel = gateway.Kernel(id="b" * 16, uid=1, packages=[])
    assert not gateway._still_starting(kernel)
    kernel.process = Exited()
    assert not gateway._still_starting(kernel)
    kernel.process = Running()
    assert gateway._still_starting(kernel)
