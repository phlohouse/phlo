# ADR 0186: Run the commands that pages show

## Status

Accepted (2026-12-25). Amends [ADR 0146](0146-a-helper-on-the-host.md), decision 2, and [ADR 0153](0153-a-terminal-in-a-page.md). Amended by [ADR 0187](0187-hand-out-a-shell-or-a-password-only-at-the-computer.md): a page may do it while nobody at another computer can open it.

- Decision owner: Phlo project maintainers
- Applies to `phlo.hostjobs.kinds`, `POST /api/v1/host-helper`, `phlo.hostjobs.terminal_shell`, and Observatory's shared command line.

## Context

Observatory showed a command wherever a page could not do something itself, or could be done without it. A person had to copy it, connect to the computer, find the project's folder and run it. A terminal in a page (ADR 0153) is off in most projects, and began without the project's Python environment, so `phlo` was not found there.

## Decision

1. **A shown command has a button that runs it.** The shared command line asks one function in `lib/commands.ts` what runs the command. A page that already has a button for the same work passes that on, so its checks and warnings stay in one place. A command that nothing runs has no button.
2. **The helper's list grows, and stays a list.** Each command is an entry in `phlo.hostjobs.kinds` with checked details. The page sends the name of the entry and its details, never the text of the command. ADR 0146's rule holds: someone who controls a page cannot run a command of their own.
3. **An entry can print for people.** `prints=True` keeps what the command writes as the answer, for commands made to be read. The others still answer in JSON.
4. **What changes something asks first.** An entry that only reads runs at once. The others say what happens before they run.
5. **An answer leads to the next command.** Commands that Phlo knows and that stand in an answer or an error are shown below it, each with its own button.
6. **The API starts the helper only where it runs on the computer itself.** In a project without containers it runs `phlo helper start`, without its own service settings and the project's secrets in the environment. Those would give every command the API's development rights, and would win over a password that was changed later. An API in a container says where to run the command.
7. **Nothing that hands out a password or a shell runs this way.** `phlo secrets get`, `phlo connect --show-secrets` and turning on terminals have a copy button only.
8. **A terminal opens in the project's environment.** Phlo starts the person's shell with their own startup files, and then activates the environment: `.venv` in the project, or else the one that Phlo runs in. It writes no file outside the project.

## Consequences

- Everything on the list needs the same administrator's grant as before, and is in the audit log.
- `phlo storage clear` and `phlo upgrade packages` are new, because pages showed steps of `docker` and `uv` that no single command did.
- A new command on a page needs an entry in both lists. A test checks that each entry is a command that Phlo has.

## Alternatives considered

- **Send the text of the command to the helper.** Rejected: that is a shell without the switch of ADR 0153.
- **Type it into the terminal in the page.** It stays as a second button where terminals are on. It cannot be the only way, because terminals are off by default.
- **Set `PATH` before the shell starts.** Rejected: many startup files put their own folders first, and then the wrong `python` wins.
