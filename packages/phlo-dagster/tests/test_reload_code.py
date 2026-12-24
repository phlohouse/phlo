"""Dagster loads the project's files again before it runs them, and only when they changed."""

from __future__ import annotations

import click
import pytest

from phlo_dagster import reload_code


@pytest.fixture
def servers(tmp_path, monkeypatch):
    """A project, a workspace with one code server, and the reloads it was asked for."""
    asked: list[tuple[str, int]] = []
    broken: list[str] = []

    class Client:
        def __init__(self, host, port):
            self.address = (host, port)

        def reload_code(self, timeout):
            asked.append(self.address)

        def list_repositories(self):
            if broken:
                raise RuntimeError(broken[0])

    workspace = tmp_path / "workspace.yaml"
    workspace.write_text("load_from: [{grpc_server: {host: dagster-code, port: 4266}}]\n", "utf-8")
    monkeypatch.setenv("DAGSTER_WORKSPACE", str(workspace))
    monkeypatch.setattr("dagster._grpc.client.DagsterGrpcClient", Client)
    (tmp_path / "workflows").mkdir()
    (tmp_path / "workflows" / "orders.py").write_text("x = 1", encoding="utf-8")
    return tmp_path, asked, broken


def test_only_changed_files_are_loaded_again(servers):
    root, asked, _ = servers
    assert reload_code.load_changed_code(root)
    assert not reload_code.load_changed_code(root)
    (root / "workflows" / "orders.py").write_text("x = 22", encoding="utf-8")
    assert reload_code.load_changed_code(root)
    assert asked == [("dagster-code", 4266)] * 2


def test_files_that_do_not_load_stop_the_run_until_they_do(servers):
    root, asked, broken = servers
    broken.append("invalid syntax in orders.py")
    for _ in range(2):
        with pytest.raises(click.ClickException, match="invalid syntax in orders.py"):
            reload_code.load_changed_code(root)
    assert len(asked) == 2


def test_nothing_happens_outside_the_stack(servers, monkeypatch):
    root, asked, _ = servers
    monkeypatch.setenv("DAGSTER_WORKSPACE", str(root / "missing.yaml"))
    assert not reload_code.load_changed_code(root)
    assert asked == []
