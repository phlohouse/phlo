"""Register the tools that do what a person can do in Observatory and with the phlo command.

The list of actions belongs to phlo-api, so these tools stay as they are when it grows. What
only reads is done at once. What changes something waits for a person, unless the project
lets agents do it.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Annotated, Any, Literal

from pydantic import BaseModel, Field

from phlo_mcp.tracing import trace_tool

if TYPE_CHECKING:
    from mcp.server.mcpserver import MCPServer

    from phlo_mcp.api_client import PhloApiClient

_OPEN = frozenset({"pending", "running", "paused"})
_LOOKS_EVERY = 1.0
_SAYS = {
    "pending": "This waits for a person, who approves or rejects it in Observatory under "
    "Agent requests. Nothing has changed yet. Tell them, then use get_request to see what they said.",
    "running": "This is being done now. Use get_request to see how it goes.",
    "paused": "Some of it is done. A person has to look again before the next step.",
    "done": "This is done.",
    "failed": "A step did not work, and the steps after it were left out.",
    "rejected": "A person said no. Do not ask for the same again unless they tell you to.",
    "stopped": "It ended between two steps, and the rest was left out.",
    "expired": "Nobody decided about it in a week.",
}

Name = Annotated[str, Field(description="The name of an action, from find_actions.")]
Arguments = Annotated[
    dict[str, Any], Field(description="What describe_action says that the action takes.")
]
Why = Annotated[
    str,
    Field(min_length=1, max_length=2000, description="What it is for. The person reads this."),
]


class PlanStep(BaseModel):
    """One step of a plan."""

    action: Name
    arguments: Arguments = Field(default_factory=dict)


def _in_short(request: dict[str, Any]) -> dict[str, Any]:
    """What an agent needs of a request. The rest is for the card that a person sees."""
    if "error" in request:
        return request
    steps = [
        {name: step[name] for name in ("number", "action", "title", "target", "state", "said")}
        | ({"result": step["result"]} if step["result"] is not None else {})
        | ({"would_do": step["foretold"]} if step["state"] == "waiting" else {})
        for step in request["steps"]
    ]
    return {
        "id": request["id"],
        "title": request["title"],
        "state": request["state"],
        "message": _SAYS[request["state"]],
        "decided_by": request["decided_name"],
        "reason": request["reason"],
        "steps": steps,
    }


def _register_action_tools(client: PhloApiClient, mcp: MCPServer, *, read_only: bool) -> None:
    def answer(payload: Any) -> dict[str, Any]:
        return {"api_base_url": client.api_base_url, "payload": payload}

    @mcp.tool()
    @trace_tool
    def find_actions(
        search: Annotated[str, Field(description="A few words, such as: merge branch.")] = "",
        area: Annotated[str | None, Field(description="One of the areas in an answer.")] = None,
        kind: Literal["all", "reads", "changes"] = "all",
        limit: Annotated[int, Field(ge=1, le=100)] = 15,
    ) -> dict[str, Any]:
        """Search everything that a person can do in Observatory or with the phlo command.

        Use it when no other tool fits. level says whether an action runs at once (auto),
        waits for a person (ask), or is never for an agent.
        """
        changes = {"all": None, "reads": False, "changes": True}[kind]
        return answer(
            client.find_actions(
                search, area=area, changes=False if read_only else changes, limit=limit
            )
        )

    @mcp.tool()
    @trace_tool
    def describe_action(action: Name) -> dict[str, Any]:
        """Say what an action does and which arguments it takes, as JSON Schema."""
        return answer(client.describe_action(action))

    @mcp.tool()
    @trace_tool
    def read_with_action(action: Name, arguments: Arguments | None = None) -> dict[str, Any]:
        """Do an action that only reads, and get its answer."""
        return answer(client.look(action, arguments or {}))

    if read_only:
        return

    def ask(steps: list[PlanStep], why: str, title: str | None, key: str | None) -> dict[str, Any]:
        asked = client.ask_for([step.model_dump() for step in steps], why=why, title=title, key=key)
        return answer(_in_short(asked))

    @mcp.tool()
    @trace_tool
    def do_action(
        action: Name, arguments: Arguments, why: Why, idempotency_key: str | None = None
    ) -> dict[str, Any]:
        """Ask for one action that changes something. A person approves it first.

        The person signs it and types passwords where that is needed, so leave those out.
        Asking again for the same gives the same request.
        """
        step = PlanStep(action=action, arguments=arguments)
        return ask([step], why, None, idempotency_key)

    @mcp.tool()
    @trace_tool
    def do_plan(
        title: Annotated[str, Field(min_length=1, max_length=200)],
        steps: Annotated[list[PlanStep], Field(min_length=2, max_length=12)],
        why: Why,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Ask for several changes in order, which a person approves together.

        A later step can use the result of an earlier one: {"$ref": "1.id"} in its arguments
        stands for the id in the result of step 1. It stops at the first step that fails.
        """
        return ask(steps, why, title, idempotency_key)

    @mcp.tool()
    @trace_tool
    def get_request(
        request_id: str,
        wait_seconds: Annotated[
            int, Field(ge=0, le=50, description="Wait this long for an end.")
        ] = 0,
    ) -> dict[str, Any]:
        """See whether a person approved what was asked for, and what came of it."""
        until = time.monotonic() + wait_seconds
        found = client.get_request(request_id)
        while found.get("state") in _OPEN and time.monotonic() < until:
            time.sleep(_LOOKS_EVERY)
            found = client.get_request(request_id)
        return answer(_in_short(found))

    @mcp.tool()
    @trace_tool
    def list_requests(limit: Annotated[int, Field(ge=1, le=100)] = 20) -> dict[str, Any]:
        """List what was asked for, newest first, with what became of each."""
        return answer(client.list_requests(limit=limit))
