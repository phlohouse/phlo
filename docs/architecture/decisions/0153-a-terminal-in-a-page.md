# ADR 0153: A terminal in a page

## Status

Accepted (2026-12-24). Amends [ADR 0146](0146-a-helper-on-the-host.md), decision 2. Amended by [ADR 0187](0187-hand-out-a-shell-or-a-password-only-at-the-computer.md): a page may do it while nobody at another computer can open it.

- Decision owner: Phlo project maintainers
- Applies to `terminal.enabled` in `phlo.yaml`, `phlo.hostjobs.terminals`, `/api/v1/host-terminals`, and Observatory's Terminal page.

## Context

Observatory is meant to be the one place to run a lakehouse from. Some work will always need a command, and then people had to leave the page, connect to the computer and find the project's folder.

A terminal is not like the other things a page can ask for. ADR 0146 lets the helper run only what is on a list, so that someone who controls a page can restart services and nothing worse. A shell has no such limit. It can read every secret of the person who started Phlo and delete their files.

## Decision

1. **It is off, and only someone at the computer turns it on.** `phlo settings set terminal.enabled=true` works in a terminal and is refused when a page asks for it. A page can turn it off, which also ends the terminals that are open. The list of ADR 0146 still has no entry for a shell.
2. **It opens no port.** The API writes what someone types to a file in `.phlo/state/host-jobs/terminals`. What the shell says comes back through `.phlo/host-jobs/terminals`, which the API's container can read and not write. The API passes it on as a stream.
3. **Each terminal is a process of its own.** It outlives a restart of the helper, so an upgrade typed in a terminal can finish. It ends with its shell, when someone closes it, when terminals are turned off, or after half an hour without anyone looking.
4. **Only administrators get one, and only their own.** It needs the same grant as the other host jobs. Nobody can read or type in the terminal of someone else. The audit log says who opened one.
5. **What was said is not kept.** At most 2 MB is on the disk while a terminal is open, in files that only the owner can read. It is deleted when the terminal ends.
6. **Another website cannot reach it.** The API refuses a request that a browser marks as coming from a website, and Observatory passes on only what its own pages send. In a project without sign-in, both must also be reached at a name that only a private network has, or at an IP address. A website could otherwise point its own name at the computer.
7. **Ghostty's terminal draws it.** The page uses `ghostty-web`, the terminal of Ghostty compiled for the browser. It is loaded only when someone opens a terminal.

## Consequences

- With terminals on and no sign-in, everyone who can open Observatory has a shell on the computer. The command, the page and the guide say so. Phlo does not refuse it, because on a laptop that is what people want.
- With terminals on, whoever takes over an administrator's account takes over the computer's user too.
- It needs a Unix terminal, so it does not work on Windows. The command says so.
- Letters travel through files that are read every 15 milliseconds while someone types. The page shows a letter after about 0.1 seconds.

## Alternatives considered

- **A socket from the browser to the host.** Rejected: it needs a port, a password and a certificate on the host, as in ADR 0146.
- **A shell inside a container.** Rejected: it cannot run `phlo` for the project, which is what the page is for. A stack without containers would have none.
- **A box that takes only phlo commands.** Rejected: `phlo` runs the project's own code, so it would look safer than it is.
- **Refuse it without sign-in.** Rejected: Phlo leaves such choices to its users, and says what they mean.
- **xterm.js.** It would work too. `ghostty-web` has the same interface, so changing between them is a small step.
