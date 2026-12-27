# ADR 0204: Agents can ask for everything, and people approve it

## Status

Accepted (2026-12-27).

- Decision owner: Phlo project maintainers
- Applies to `/actions`, `/action-requests` and `/agents/levels` in phlo-api, the tools of phlo-mcp, **Agent requests** in Observatory, `phlo agents`, and `agents` in `phlo.yaml`.
- Builds on [ADR 0203](0203-the-chat-offers-and-a-person-does.md). The offers of the chat are requests on this list too, except changes to models and descriptions, which a person can edit or try first.
- Replaces `--enable-write-tools` of phlo-mcp.

## Context

phlo-mcp had a tool for some changes and none for others. Descriptions, settings, backups, uploads, notebooks and most of what Observatory gained since were missing, and each new page widened the gap. Some were left out on purpose, such as merging a branch, because a person has to sign them.

The changes that it had ran at once. One option turned all of them on, and the safety was an argument, `confirmed=true`, which the agent gives itself.

## Decision

1. **One list, made from what is there.** Every route of the API and every job of the host helper is an action, with its arguments from the route's own schema. Words are added by hand. What an agent cannot have is on a second list with the reason. A test fails when a route or job is on neither, so a new page reaches agents or says why not.
2. **Few tools for many actions.** MCP finds an action, reads what it takes, and asks for it. Hundreds of tools would fill the agent's memory before it started.
3. **A person approves, in Observatory.** An action that only reads runs at once. Any other becomes a request that a person sees whole, with what changes. A project can let an action run at once, or never.
4. **It is done as the person who approves.** The request goes through the same route as a click on the page, with that person's sign-in. Roles, scopes, second factors, rate limits, signatures and the audit log count as they always do. The agent needs the right as well, so it cannot borrow one by asking.
5. **What was shown is what happens.** A request does not change after it was asked. A file is written only if it still says what it said then.
6. **Some always wait.** Access, passwords, settings, files, commands and what is signed cannot be set to run at once. phlo checks this again when it runs, so a line in `phlo.yaml` does not get past it.
7. **Secrets come from the person.** A password that an action needs is typed at the approval and is not kept in the request. A token that an action makes is shown to the approver, for ten minutes, from memory.
8. **A plan is approved once, and stops before an end.** Steps run in order, and a later one can use an earlier result. phlo stops before a later step that deletes or replaces something, unless the person said not to.
9. **Undo is another request.** Where phlo has an action that takes a step back, the person can run it. There is no undo of its own to keep right.
10. **A person can approve all actions of one chat ahead.** It is a choice in the chat of Ask phlo, for that chat only, and a program cannot make it. Each action is still a request, marked as approved ahead, so there is a record and an undo. All means all: only signatures, passwords, recent sign-ins and reviews still wait, because nobody else can give them. Reading a web page does not end it, though a page can mislead a model; the page says so where the choice is made. A command or a file can still change most things, so this is a choice of trust and not a safe mode.

## Consequences

- Tools such as `materialize_asset` are gone. An agent needs two or three calls where it needed one.
- Requests are in one SQLite file in `.phlo/state/agents`, so they survive a restart of the API. A request that was running then is marked as cut off, and not as done.
- With sign-in on, only a person can approve. Without it, phlo cannot tell a person from a program on the same computer. MCP has no tool that approves, but an agent with a shell could call the API, and could use the `phlo` command just as well.
- An answer over 200 kB is cut.

## Alternatives considered

- **A tool for each action.** Rejected: too many to choose from, and each to be kept in step by hand.
- **Let MCP's own question to the person decide.** Rejected: not every client asks, and the answer has no name, permission or signature that phlo can check.
- **Run it with the agent's permissions after a yes.** Rejected: the agent's token would need every right, and the audit log would name the agent.
- **Leave signed actions out, as before.** Rejected: the person signs at the approval, so the signature keeps its meaning.
