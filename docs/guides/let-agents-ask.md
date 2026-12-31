# Let an agent work, and approve what it changes

An agent that uses phlo over [MCP](../getting-started/coding-agents.md#connect-the-mcp-server) can do what you can do in Observatory and with the `phlo` command. It looks things up by itself. When it wants to change something, it asks, and a person approves or rejects it in Observatory. You can let some actions run without that.

[Flo](ask-flo.md#let-the-chat-do-things), the AI helper in Observatory, asks in the same way. You can decide about its requests in the chat or in the list in Observatory. A program that calls the [HTTP API](../reference/http-api.md) can also ask in this way.

## Decide about a request

Open **Agent requests** in Observatory. It is under **Home**, and the number beside it shows how many requests are waiting.

Each request shows:

- who asked, through which program, and why
- every step, and what each step acts on
- what changes, before and after, where phlo can work that out. Otherwise you see everything that is passed to the action

The button that approves the request says what happens, such as **Merge a branch**. phlo then does it as you, with your permissions, and the audit log has your name. What you see is what happens, because the agent cannot change a request after it has asked.

When you choose **Reject**, you can give a reason. The agent can read it.

If nobody approves or rejects a request, it ends after a week.

### Several steps in one request

An agent can ask for up to 12 steps together, such as a load, then a change to a model. You approve them once, and they run in order:

- A step that fails ends the request. phlo does not run the later steps.
- Before a later step that deletes, stops or replaces something, phlo stops and asks you again. Tick **Do not stop to ask** if you have read the steps and want all of them to run.
- Before a step that needs your signature or a password, phlo always stops.

### Signatures and passwords

Merging a branch, for example, needs a signature. The agent suggests the words, you can change them, and you sign when you approve. If phlo would ask you for a recent or second sign-in to do this yourself, it asks for it here too.

The agent never sees a password. If an action needs one, or something else that only you can give, the request names each thing and says what it is. You type it when you approve. For example, alerts in a Slack channel need the address of the channel's webhook, and alerts in Observatory need nothing. phlo passes it on and keeps it out of the request. When an action makes a password or a token, only you see it, for ten minutes.

### Undo

After a request is done, you see **Undo it** if phlo can take back every step. Before it undoes anything, it lists what it would do. For example, it can put a file of the project back as it was, or delete a branch that the request made.

## Choose what an agent may do without you

Under **Agent requests**, open **What agents may do**. Each action has one of these:

| Choice | What happens when an agent asks |
| --- | --- |
| **A person approves** | It waits in Observatory. Every action starts like this |
| **Runs at once** | It runs with the permissions of the agent's own sign-in |
| **Never** | phlo refuses it |

Some actions always wait for a person, so you cannot choose **Runs at once** for them. These are the actions that change access, passwords, settings or the project's files, run a command, or need a signature.

Only an administrator can change this. phlo keeps the choices in `phlo.yaml`. You can also make them in a terminal:

```bash
uv run phlo agents set asset_run=auto branch_delete=never
uv run phlo agents list
```

To give an agent only the tools that read, install it with `--read-only`:

```bash
uv run phlo mcp install claude-code --read-only
```

## Who may approve

- **You need the permission yourself**, for every step. The agent needs it too: phlo refuses a request for something that the agent's sign-in may not do.
- **With sign-in on, only a person can approve.** A service account or an API token cannot, even when it has the permission.
- **Steps that run a command or change the project's files** work only when you open Observatory on the lakehouse's own computer, as everywhere else in Observatory.
- You see your own requests. Anyone who may run things in the lakehouse, or change files in the project, sees everyone's requests.

**Without sign-in, phlo cannot tell you and the agent apart.** The MCP tools cannot approve anything, but an agent that can also run commands on your computer could call the API itself, or use the `phlo` command directly. If that matters, [turn on sign-in](secure-the-stack.md) and give the agent an API token of its own.

## Ask from your own program

`GET /api/v1/actions?q=merge+branch` finds an action, and `GET /api/v1/actions/{name}` says what information it needs. Then send your request:

```bash
curl -X POST http://localhost:4000/api/v1/action-requests \
  -H 'Content-Type: application/json' \
  -d '{
    "through": "nightly-check",
    "why": "The load of yesterday is missing.",
    "steps": [{"action": "asset_run", "arguments": {"asset_id": "dlt_orders"}}]
  }'
```

The reply includes an `id`. `GET /api/v1/action-requests/{id}` says whether someone approved it, and what happened next. If you send several steps, give a `title` too.

## See also

- [Use phlo with a coding agent](../getting-started/coding-agents.md)
- [Flo](ask-flo.md), the AI helper in Observatory
- [Sign-in and permissions](../reference/auth-and-access.md)
