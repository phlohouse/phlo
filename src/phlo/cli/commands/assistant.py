"""``phlo assistant``: set up the language models of Flo, or turn it off.

Nothing in ``phlo.yaml`` changes before the model has answered a question, so a set-up that
fails leaves the project as it was. What was downloaded until then stays, for the next try.
"""

from __future__ import annotations

import asyncio
import os
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import click

from phlo import assistant_choice as choices
from phlo.assistant import (
    AssistantNotReady,
    assistant_settings,
    configured_assistant,
    installed_providers,
)
from phlo.capabilities.model_providers import (
    ModelEndpoint,
    ModelProvider,
    ModelQuestion,
    ModelTool,
    ModelTurn,
    ModelUnavailable,
    is_hosted,
)
from phlo.capabilities.model_servers import LocalModel, ModelServerError
from phlo.capabilities.specs import ModelProviderSpec
from phlo.cli import show
from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.commands import assistant_server as servers
from phlo.cli.contract import PhloCommand, PhloGroup
from phlo.cli.output import (
    confirm_action,
    echo_json,
    is_interactive,
    json_option,
    progress_on_stderr,
    prompt_value,
    report,
    user_error,
)
from phlo.config.project_secrets import read_project_secrets

# Enough for the names, columns and descriptions of a project with a lot of tables.
READS = 16_384
# Whoever serves OpenAI's chat completions does so here.
_API = "/v1"

_LOOK_UP = ModelTool(
    "tables", "Lists the tables.", {"type": "object", "properties": {}, "required": []}
)

_model = click.option("--model", help="Another model than the one phlo suggests.")
_stdin = click.option(
    "--stdin", "from_stdin", is_flag=True, help="Read the key from standard input."
)
_yes = click.option("--yes", is_flag=True, help="Go ahead without asking.")
_change = require_mutation_authorization("assistant.configure")


@click.group("assistant", cls=PhloGroup)
def assistant_group() -> None:
    """Choose the language model behind Flo, the AI helper in Observatory, or turn it off.

    It is off until you set it up. One model writes SQL and drafts: it can run on this
    computer. The chat needs a company's model.

    Examples:
        phlo assistant use here
        phlo assistant chat openai
        phlo assistant off
    """


@assistant_group.command("show", cls=PhloCommand)
@json_option
def who_answers(output_json: bool) -> None:
    """Show who answers now, and what else you can choose.

    Examples:
        phlo assistant show
        phlo assistant show --json
    """
    root = _project()
    secrets = read_project_secrets(root / ".phlo")
    now = _now(root, secrets)
    data = {
        **_who_answers(root),
        "here": servers.look(root),
        "companies": [
            {
                "name": spec.name,
                "title": spec.provider.title,
                "key_page": spec.key_page,
                "suggests": spec.suggests,
                "has_key": now.key_for(spec.name) is not None,
            }
            for spec in _companies().values()
        ],
    }
    if output_json:
        echo_json(data)
        return
    _describe(data)


def _who_answers(root: Path) -> dict[str, Any]:
    nobody = {"enabled": False, "writer": None, "chat": None}
    try:
        settings = assistant_settings(root)
        nobody["enabled"] = settings.enabled
        found = configured_assistant(root, settings)
    except AssistantNotReady as exc:
        return {**nobody, "why": str(exc)}

    def one(who: Any) -> dict[str, Any] | None:
        if who is None:
            return None
        return {"provider": who.name, "model": who.model, "where": who.where}

    return {
        "enabled": settings.enabled,
        "writer": one(found.writer),
        "chat": one(found.chat),
        "why": found.chat_lacks,
    }


def _describe(data: Mapping[str, Any]) -> None:
    here = data["here"]
    if not data["enabled"]:
        commands = [
            (f"phlo assistant use {company['name']}", f"with a key from {company['title']}")
            for company in data["companies"]
        ]
        if here:
            wanted = sum(here[key] for key in ("model_bytes", "program_bytes"))
            first = f"{_size(wanted)} to download" if wanted else "nothing left to download"
            commands.insert(0, ("phlo assistant use here", f"on this computer, {first}"))
        show.heading("Flo is off")
        show.what_next(commands)
        return
    writer, chat = data["writer"], data["chat"]
    if not writer:
        show.answer("✗", "Flo is on, but cannot answer", [("Because", data["why"])])
        return
    show.answer(
        "✓",
        "Flo is on",
        [
            ("SQL and drafts", f"{writer['model']}, from {writer['where']}"),
            (
                "Chat",
                f"{chat['model']}, from {chat['where']}"
                if chat
                else data["why"] or "nobody, because it needs a company’s model",
            ),
        ],
        next=[]
        if chat
        else [
            (f"phlo assistant chat {company['name']}", "let it answer in the chat")
            for company in data["companies"]
        ],
    )


@assistant_group.command("use", cls=PhloCommand)
@click.argument("who")
@_model
@_stdin
@_yes
@json_option
@_change
@show.while_working(lambda **_: "Setting up Flo")
def use(who: str, model: str | None, from_stdin: bool, yes: bool, output_json: bool) -> None:
    """Turn on Flo, the AI helper. WHO writes SQL and drafts: here, openai or anthropic.

    With "here" it is a model on this computer, and questions stay there. phlo uses the model
    server that runs here or gets one, and downloads the model that suits the project's query
    engine.

    A company needs a key from its website, and answers in the chat too. What people ask goes
    there, with the names of tables and columns. The key is kept with the project's secrets.

    Examples:
        phlo assistant use here
        phlo assistant use here --model qwen3.5:9b
        phlo assistant use openai
        phlo assistant use anthropic --stdin < key.txt
    """
    root = _project()
    with progress_on_stderr(output_json):
        if who == "here":
            said, facts = _use_here(root, model, yes=yes)
        else:
            said, facts = _use_company(root, _company(who, "here"), model, from_stdin)
    report(said, output_json=output_json, **facts)


def _use_here(root: Path, model: str | None, *, yes: bool) -> tuple[str, dict[str, Any]]:
    server = servers.installed()
    chosen = servers.model_named(server, model) if model else servers.suggested(root, server)
    _explain_here(root, server, chosen)
    confirm_action("Set it up?", yes=yes, abort=True)
    try:
        place, answers = _set_up_here(root, server, chosen)
    except (ModelServerError, ModelUnavailable) as exc:
        raise user_error(
            f"{exc}\nThe settings did not change.", reason_code="model_not_set_up"
        ) from exc
    own = next(spec.name for spec in installed_providers() if not is_hosted(spec.provider))
    choice = choices.with_own_server(_now(root), own, place.written + _API, answers)
    try:
        restarted = _save(root, choice)
    except click.ClickException:
        servers.undo(place)
        raise
    show.fact("SQL and drafts", f"{chosen.title}, on this computer")
    if choice.chat:
        show.fact("Chat", f"still {_title(choice.chat.provider)}")
    else:
        show.fact("Chat", "nobody, because it needs a company's model")
        show.then("phlo assistant chat openai", "or anthropic, to answer in the chat")
    return "Flo is on", {"model": answers, "restarted": restarted}


def _use_company(
    root: Path, spec: ModelProviderSpec, model: str | None, from_stdin: bool
) -> tuple[str, dict[str, Any]]:
    now = _now(root)
    who = _ask_company(spec, now.key_for(spec.name), model, from_stdin)
    choice = choices.with_company(now, who)
    restarted = _save(root, choice)
    servers.retire(root)
    show.fact("SQL and drafts", f"{who.model}, from {spec.provider.title}")
    if choice.chat:
        show.fact("Chat", f"{choice.chat.model}, from {_title(choice.chat.provider)}")
    return "Flo is on", {"model": who.model, "restarted": restarted}


def _explain_here(root: Path, server: Any, chosen: LocalModel) -> None:
    look = servers.takes(root, server, chosen)
    parts = []
    if look["program_bytes"]:
        parts.append(f"{server.title} ({_size(look['program_bytes'])})")
    if look["model_bytes"]:
        parts.append(f"{chosen.title} ({_size(look['model_bytes'])})")
    elif not look["model_here"]:
        parts.append(chosen.title)
    if parts:
        show.line(f"This downloads {show.names(parts)}. You can stop and go on later.")
    needs, there = chosen.memory_bytes, look["memory_bytes"]
    if needs and there and there < needs + servers.SPARE_MEMORY:
        show.warning(
            f"{chosen.title} takes {_size(needs)} of memory while it answers, and this computer "
            f"has {_size(there)}. It will be slow, or not start."
        )
    wanted = look["program_bytes"] + look["model_bytes"]
    if look["free_bytes"] is not None and look["free_bytes"] < wanted * 1.1:
        raise user_error(
            f"this needs {_size(int(wanted * 1.1))} of disk space, and {_size(look['free_bytes'])} "
            "is free",
            reason_code="disk_full",
        )


def _set_up_here(root: Path, server: Any, chosen: LocalModel) -> tuple[servers.Place, str]:
    """Get the model to answer. Returns where, and what to ask for."""
    from phlo.capabilities.model_servers import ServerTooOldError

    place = servers.find(root, server) or servers.add(root, server)
    try:
        try:
            answers = _get(server, place, chosen)
        except ServerTooOldError as exc:
            if place.ours:
                raise
            show.warning(f"{exc} phlo runs its own beside it.")
            place = servers.add(root, server)
            answers = _get(server, place, chosen)
        show.meanwhile("Asking it something")
        _try(_own_provider(), ModelEndpoint(place.address + _API), answers)
    except BaseException:
        servers.undo(place)
        raise
    return place, answers


def _on_the_way(message: str) -> None:
    show.progress(message, step=False)


def _get(server: Any, place: servers.Place, chosen: LocalModel) -> str:
    if not server.has(place.address, chosen.name):
        show.meanwhile(f"Getting {chosen.title}")
        server.get(place.address, chosen.name, _on_the_way)
    return server.reads(place.address, chosen.name, READS, _on_the_way)


def _own_provider() -> ModelProvider:
    return next(spec.provider for spec in installed_providers() if not is_hosted(spec.provider))


def _ask_company(
    spec: ModelProviderSpec, saved: str | None, model: str | None, from_stdin: bool
) -> choices.Who:
    """Try a key and a model, asking for what was not given."""
    title = spec.provider.title
    if from_stdin:
        key = sys.stdin.read().strip()
    elif saved and not is_interactive():
        show.note(f"Using the key for {title} that the project has.", err=True)
        key = saved
    elif saved:
        with show.paused():
            show.line("The project has a key. Press Enter to use it, or paste another one.")
            key = click.prompt(
                f"Key for {title}", default=saved, show_default=False, hide_input=True
            ).strip()
    else:
        if spec.key_page:
            show.note(f"Make a key at {spec.key_page}", err=True)
        key = prompt_value(
            f"Key for {title}", how="--stdin", action=f"use {title}", hide_input=True
        ).strip()
    if not key and spec.provider.needs_key:
        raise user_error("there is no key, so nothing changed")
    endpoint = ModelEndpoint(spec.provider.address or "", key)
    if not model:
        show.meanwhile("Trying the key")
        there = _models(spec, endpoint)
        model = _suggested(spec, there)
        if not model or is_interactive():
            with show.paused():
                for name in there:
                    show.line(f"  {name}")
                model = prompt_value(
                    "Model", how="--model", action=f"use {title}", default=model or None
                )
    show.meanwhile(f"Asking {model} something")
    try:
        _try(spec.provider, endpoint, model)
    except ModelUnavailable as exc:
        raise user_error(f"{exc}\nNothing changed.", reason_code="model_not_set_up") from exc
    return choices.Who(spec.name, model, key)


def _models(spec: ModelProviderSpec, endpoint: ModelEndpoint) -> list[str]:
    try:
        return asyncio.run(spec.provider.models(endpoint))
    except ModelUnavailable as exc:
        raise user_error(f"{exc}\nNothing changed.", reason_code="model_not_set_up") from exc


def _suggested(spec: ModelProviderSpec, there: list[str]) -> str:
    """The provider's own suggestion, which it can list with a date behind the name."""
    named = [name for name in there if spec.suggests and name.startswith(spec.suggests)]
    return spec.suggests if spec.suggests in named else max(named, default="")


def _try(provider: ModelProvider, endpoint: ModelEndpoint, model: str) -> None:
    """Have it answer once. Raises :class:`ModelUnavailable`."""

    async def heard(_words: str) -> None:
        """Whatever it says is fine."""

    question = ModelQuestion(
        model=model,
        task="You are being tried out. Answer with one word.",
        turns=[ModelTurn("person", "Are you there?")],
        # Not every model takes something to look things up with, and the chat needs one that does.
        tools=[_LOOK_UP] if is_hosted(provider) else [],
        # Also for a model that thinks first.
        longest=2000,
    )
    asyncio.run(provider.ask(endpoint, question, heard))


@assistant_group.command("models", cls=PhloCommand)
@click.argument("provider")
@_stdin
@json_option
def models(provider: str, from_stdin: bool, output_json: bool) -> None:
    """Try a key, and list the models it gives. Nothing is saved.

    Examples:
        phlo assistant models openai
        phlo assistant models anthropic --stdin < key.txt
    """
    root = _project()
    spec = _company(provider)
    saved = None if from_stdin else _now(root).key_for(provider)
    key = (
        sys.stdin.read().strip()
        if from_stdin
        else saved
        or prompt_value(
            f"Key for {spec.provider.title}",
            how="--stdin",
            action="list the models",
            hide_input=True,
        )
    )
    found = _models(spec, ModelEndpoint(spec.provider.address or "", key))
    if output_json:
        echo_json({"models": found, "suggests": _suggested(spec, found)})
        return
    for name in found:
        show.line(name)


@assistant_group.command("chat", cls=PhloCommand)
@click.argument("who")
@_model
@_stdin
@json_option
@_change
@show.while_working(lambda who, **_: "Changing who answers in the chat")
def chat(who: str, model: str | None, from_stdin: bool, output_json: bool) -> None:
    """Choose WHO answers in the chat: openai, anthropic or none.

    Only a company's model does, because small ones often answer without looking anything up.
    What people type there goes to that company, with what the model looks up. "none" has no
    chat, and forgets its key.

    Examples:
        phlo assistant chat openai
        phlo assistant chat anthropic --stdin < key.txt
        phlo assistant chat none
    """
    root = _project()
    now = _now(root)
    if who == "none":
        if now.writer.provider in _companies():
            raise user_error(
                f"{_title(now.writer.provider)} writes SQL and drafts, so it answers in the "
                "chat too",
                details=["Have a model on this computer write SQL to have no chat."],
                run="phlo assistant use here",
            )
        with progress_on_stderr(output_json):
            restarted = _save(root, choices.with_chat(now, None), on=None)
        report("There is no chat now", output_json=output_json, restarted=restarted)
        return
    spec = _company(who, "none")
    if not now.writer.model:
        raise user_error(
            "choose who writes SQL and drafts first",
            details=[f"{spec.provider.title} can do both: phlo assistant use {spec.name}"],
            run="phlo assistant use here",
        )
    with progress_on_stderr(output_json):
        found = _ask_company(spec, now.key_for(spec.name), model, from_stdin)
        restarted = _save(root, choices.with_chat(now, found))
    report(
        f"{found.model} from {spec.provider.title} answers in the chat.",
        output_json=output_json,
        model=found.model,
        restarted=restarted,
    )


@assistant_group.command("off", cls=PhloCommand)
@click.option("--delete-model", is_flag=True, help="Delete the model on this computer too.")
@json_option
@_change
@show.while_working(lambda **_: "Turning Flo off")
def off(delete_model: bool, output_json: bool) -> None:
    """Turn off Flo, the AI helper. Its keys, chats and settings stay for when you turn it on again.

    Examples:
        phlo assistant off
        phlo assistant off --delete-model
    """
    root = _project()
    with progress_on_stderr(output_json):
        deleted = delete_model and servers.delete(root, assistant_settings(root))
        restarted = _save(root, None, on=False)
        servers.retire(root)
    if delete_model:
        show.fact("Model", "deleted" if deleted else "there was none on this computer to delete")
    report("Flo is off", output_json=output_json, deleted=bool(deleted), restarted=restarted)


def _project() -> Path:
    root = Path.cwd()
    if not (root / "phlo.yaml").is_file():
        raise user_error("there is no phlo project here", missing="phlo.yaml", run="phlo init")
    return root


def _companies() -> dict[str, ModelProviderSpec]:
    return {spec.name: spec for spec in installed_providers() if is_hosted(spec.provider)}


def _company(name: str, *others: str) -> ModelProviderSpec:
    companies = _companies()
    if name not in companies:
        raise user_error(
            f"{name!r} is not one of the choices",
            details=[f"Choose {', '.join([*others, *sorted(companies)])}."],
            reason_code="unknown_provider",
        )
    return companies[name]


def _title(provider: str) -> str:
    return next(
        (spec.provider.title for spec in installed_providers() if spec.name == provider), provider
    )


def _now(root: Path, secrets: Mapping[str, str] | None = None) -> choices.Choice:
    try:
        settings = assistant_settings(root)
    except AssistantNotReady as exc:
        raise user_error(str(exc)) from exc
    if secrets is None:
        secrets = read_project_secrets(root / ".phlo")
    return choices.chosen_now(settings, secrets, _companies().keys())


def _save(root: Path, choice: choices.Choice | None, *, on: bool | None = True) -> list[str]:
    """Write who answers, and restart what reads a key that changed. Returns those."""
    from phlo.cli.commands.secret_change import reached_by
    from phlo.cli.commands.services import processes, setting_change
    from phlo.cli.commands.services.utils import project_settings
    from phlo.config.project import runs_without_containers

    config = project_settings(root)
    block = dict(config.get("assistant") or {})
    if on is not None:
        block["enabled"] = on
    secrets: dict[str, str | None] = {}
    if choice is not None:
        for name, value in choice.settings().items():
            block.pop(name, None)
            if value:
                block[name] = value
        saved = read_project_secrets(root / ".phlo")
        secrets = {
            name: value
            for name, value in choice.secrets().items()
            if (saved.get(name) or None) != value
        }
    change = setting_change.plan(root, {**config, "assistant": block}, ())
    if secrets:
        _refuse_set_elsewhere(secrets)
        change.secrets = secrets
        _, reached, _, _ = reached_by(root, secrets)
        # It gets no key, and starting it again would only make it load the model again.
        again = {*change.restarts, *reached} - servers.service_names()
        change.restarts = sorted(again)
        if not runs_without_containers(root):
            change.processes = sorted(again.intersection(processes.running(root)))
    if change.files or change.secrets:
        setting_change.apply(root, change, report=show.progress)
    return change.restarts


def _refuse_set_elsewhere(secrets: Mapping[str, str | None]) -> None:
    for name, value in secrets.items():
        if (there := os.environ.get(name)) and there != value:
            raise user_error(
                f"{name} is set in this terminal, and it would win over the project's",
                run=f"unset {name}",
                reason_code="setting_from_environment",
            )


def _size(size: int) -> str:
    from phlo.storage.places import size_text

    return size_text(size)


__all__ = ["assistant_group"]
