"""MCP server management CLI plugin.

Provides `phlo mcp` for serving the MCP server, inspecting its resolved
configuration (secrets redacted) and registered tools/prompts, and writing
client config snippets. Server imports are deferred to invocation so the
plugin stays importable without the MCP dependency installed.
Loaded through the phlo plugin entry-point mechanism at startup rather than imported directly.
Exposes the phlo_mcp MCP server through phlo.plugins.base CLI plugin registration.
"""

from __future__ import annotations

import json
import os
import shutil
import tomllib
from pathlib import Path
from typing import Any

import click
from phlo.cli import show
from phlo.cli.contract import refuses_json
from phlo.cli.output import json_envelope
from phlo.plugins.base import cli_command_plugin_class


@click.group(name="mcp")
def mcp_group() -> None:
    """Run and inspect the phlo MCP server."""


def _config_payload(config: Any) -> dict[str, Any]:
    return {
        "api_base_url": config.api_base_url,
        "api_token": "***" if config.api_token else None,
        "read_only": config.read_only,
        "transport": config.transport,
        "host": config.host,
        "port": config.port,
        "streamable_http_path": config.streamable_http_path,
    }


def _mcp_runtime() -> tuple[Any, Any, Any]:
    try:
        from phlo_mcp.config import McpConfig, config_from_env
        from phlo_mcp.server import create_server
    except ImportError as exc:
        raise click.ClickException(
            'MCP support is not installed. Install it with: uv pip install "phlo-mcp"'
        ) from exc
    return McpConfig, config_from_env, create_server


@refuses_json("it speaks the MCP protocol on its own streams")
@mcp_group.command("serve")
@click.option("--transport", type=click.Choice(["stdio", "streamable-http"]))
@click.option("--api-base-url")
@click.option("--api-token")
@click.option("--read-only", is_flag=True, help="Leave out the tools that ask for changes.")
@click.option("--host")
@click.option("--port", type=int)
@click.option("--path", "streamable_http_path")
def serve_cmd(
    transport: str | None,
    api_base_url: str | None,
    api_token: str | None,
    read_only: bool,
    host: str | None,
    port: int | None,
    streamable_http_path: str | None,
) -> None:
    """Serve the phlo MCP server."""
    McpConfig, config_from_env, create_server = _mcp_runtime()
    env = config_from_env()
    config = McpConfig(
        api_base_url=(api_base_url or env.api_base_url).rstrip("/"),
        api_token=api_token if api_token is not None else env.api_token,
        read_only=read_only or env.read_only,
        transport=transport or env.transport,
        host=host or env.host,
        port=port if port is not None else env.port,
        streamable_http_path=streamable_http_path or env.streamable_http_path,
    )
    try:
        server = create_server(config)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    from phlo_mcp.server import run_server

    run_server(server, config)


@mcp_group.command("config")
@click.option("--json", "output_json", is_flag=True, help="Emit machine-readable JSON.")
def config_cmd(output_json: bool) -> None:
    """Print resolved MCP configuration with secrets redacted."""
    _, config_from_env, _ = _mcp_runtime()
    payload = _config_payload(config_from_env())
    if output_json:
        show.raw(json_envelope(data=payload))
        return
    show.facts([(key.replace("_", " ").capitalize(), str(value)) for key, value in payload.items()])


def _named(item: dict[str, Any]) -> tuple[str, str]:
    """Its name, and the first sentence about it."""
    about = " ".join((item["description"] or "").split())
    return str(item["name"]), about.split(". ")[0].removesuffix(".")


@mcp_group.command("tools")
@click.option("--json", "output_json", is_flag=True, help="Emit machine-readable JSON.")
def tools_cmd(output_json: bool) -> None:
    """List tools registered by the local MCP server."""
    _, config_from_env, create_server = _mcp_runtime()
    server = create_server(config_from_env())
    payload = [
        {"name": tool.name, "description": tool.description}
        for tool in server._tool_manager.list_tools()
    ]
    if output_json:
        show.raw(json_envelope(data=payload))
        return
    show.table(("Tool", "About"), [_named(tool) for tool in payload])


@mcp_group.command("prompts")
@click.option("--json", "output_json", is_flag=True, help="Emit machine-readable JSON.")
def prompts_cmd(output_json: bool) -> None:
    """List prompts registered by the local MCP server."""
    _, config_from_env, create_server = _mcp_runtime()
    server = create_server(config_from_env())
    payload = [
        {"name": prompt.name, "description": prompt.description}
        for prompt in server._prompt_manager.list_prompts()
    ]
    if output_json:
        show.raw(json_envelope(data=payload))
        return
    show.table(("Prompt", "About"), [_named(prompt) for prompt in payload])


@mcp_group.command("install")
@click.argument("client", type=click.Choice(["claude-code", "amp", "cursor", "vscode"]))
@click.option(
    "--read-only",
    is_flag=True,
    help="Leave out the tools that ask for changes.",
)
@click.option("--dry-run", is_flag=True, help="Print the config that would be written.")
@click.option("--json", "output_json", is_flag=True, help="Emit machine-readable JSON.")
def install_cmd(client: str, read_only: bool, dry_run: bool, output_json: bool) -> None:
    """Print or write an MCP client configuration snippet."""
    launch = _server_launch(Path.cwd(), read_only=read_only)
    target, key, entry = _client_config(client, launch)
    if not dry_run:
        _write_client_config(target, key, entry)
    payload = {
        "client": client,
        "target": str(target),
        "dry_run": dry_run,
        "written": not dry_run,
        "config": {key: {"phlo": entry}},
    }
    if output_json:
        show.raw(json_envelope(data=payload))
        return
    if dry_run:
        show.raw(json_envelope(data=payload))
        return
    show.done(f"{client} can use phlo now", [("File", target)])


def _uv_project(start: Path) -> Path | None:
    """The closest folder at or above ``start`` that uv manages.

    A ``pyproject.toml`` alone is not enough: Poetry and pip projects have one
    too, and ``uv run`` would build them a second environment.
    """
    for folder in (start, *start.parents):
        if (folder / "uv.lock").is_file():
            return folder
        try:
            pyproject = tomllib.loads((folder / "pyproject.toml").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if "uv" in pyproject.get("tool", {}):
            return folder
    return None


def _server_launch(start: Path, *, read_only: bool = False) -> dict[str, Any]:
    """How an MCP client, started outside any virtual environment, runs the server.

    A uv project's ``phlo`` is only on PATH through ``uv run``, and the client
    may start the server from another directory, so name the project.
    """
    serve = ["mcp", "serve", "--transport", "stdio"]
    if read_only:
        serve.append("--read-only")
    project = _uv_project(start) if shutil.which("uv") else None
    if project is not None:
        return {"command": "uv", "args": ["run", "--directory", str(project), "phlo", *serve]}
    return {"command": shutil.which("phlo") or "phlo", "args": serve}


def _write_client_config(target: Path, key: str, entry: dict[str, Any]) -> None:
    """Add phlo to the servers in the client's file, and leave its other settings alone."""
    target.parent.mkdir(parents=True, exist_ok=True)
    existing: dict[str, Any] = {}
    text = target.read_text(encoding="utf-8") if target.exists() else ""
    if text.strip():
        try:
            loaded = json.loads(text)
        except json.JSONDecodeError as exc:
            raise click.ClickException(
                f"Cannot update {target}, because it isn't plain JSON (it may have comments). "
                f'Add this to it yourself: "{key}": {json.dumps({"phlo": entry})}'
            ) from exc
        if isinstance(loaded, dict):
            existing = loaded
        else:
            raise click.ClickException(f"Cannot update non-object JSON config: {target}")
    servers = existing.setdefault(key, {})
    if not isinstance(servers, dict):
        raise click.ClickException(f"Cannot update config with non-object {key}: {target}")
    servers["phlo"] = entry
    target.write_text(json.dumps(existing, indent=2) + "\n", encoding="utf-8")


def _client_config(client: str, launch: dict[str, Any]) -> tuple[Path, str, dict[str, Any]]:
    """The file that a client reads its servers from, the setting they are under, and phlo's entry."""
    home = Path.home()
    if client == "amp":
        # Amp reads its servers from its settings, which may be a file with comments.
        folder = home / ".config" / "amp"
        with_comments = folder / "settings.jsonc"
        target = with_comments if with_comments.exists() else folder / "settings.json"
        return target, "amp.mcpServers", launch
    if client == "vscode":
        # VS Code's agents share one file, which COPILOT_HOME can move.
        folder = Path(os.environ.get("COPILOT_HOME") or home / ".copilot")
        return folder / "mcp-config.json", "mcpServers", {"type": "stdio", **launch, "tools": ["*"]}
    target = home / (".claude.json" if client == "claude-code" else ".cursor/mcp.json")
    return target, "mcpServers", launch


McpCliPlugin = cli_command_plugin_class(
    "McpCliPlugin",
    name="mcp",
    version="0.4.0",
    plugin_api=">=1.0,<2",
    description="MCP server management commands",
    commands=[mcp_group],
)

__all__ = ["McpCliPlugin"]
