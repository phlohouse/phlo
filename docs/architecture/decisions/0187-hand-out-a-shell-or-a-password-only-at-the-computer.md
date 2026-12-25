# ADR 0187: Hand out a shell or a password only at the lakehouse's own computer

## Status

Accepted (2026-12-25). Amends [ADR 0153](0153-a-terminal-in-a-page.md), decision 1, and [ADR 0186](0186-run-the-commands-that-pages-show.md), decision 7.

- Decision owner: Phlo project maintainers
- Applies to `phlo.hostjobs.reach`, the `only_here` and `private` entries of `phlo.hostjobs.kinds`, `POST /api/v1/host-jobs`, and Observatory's shared command line.

## Context

ADR 0186 gave every shown command a button, except three: turning on terminals, `phlo secrets get` and `phlo connect --show-secrets`. Most projects have no sign-in, so everyone who can open Observatory is an administrator. A button would give each of them a shell or a password.

Many of those projects run on one laptop, and nobody else can open their pages. Whoever sits there can type the command in a terminal already. The button gives that person nothing new.

## Decision

1. **The three commands have a button while only the lakehouse's own computer can open Observatory.** Anywhere else they have a copy button, and the Terminal page says why.
2. **Phlo looks at where the services listen, not at settings.** The helper reads the published ports of the running containers and the sockets of the services that run as processes. One service that listens to other computers is enough to refuse, because it may be a proxy in front of Observatory. When Phlo cannot tell, it refuses.
3. **The request has to come from there too.** The browser must have asked for `localhost` or a loopback address. A request that another website started is refused. Without sign-in, so is one that a proxy passed on. Observatory's server tells the API what the browser said.
4. **It is checked where it runs.** The API refuses first, so that the page can say why. It goes by what the helper saw in the last 30 seconds, and refuses when there is nothing that recent. The helper looks again just before it starts the command.
5. **They are entries on the helper's list.** The switch under Settings still cannot turn terminals on, and neither can SQL.
6. **A password does not stay.** The helper deletes what the command printed after 30 seconds, and when it stops or starts. None of it goes into the record of the job, which stays. The audit log keeps who asked and for which name, not the value.

## Consequences

- On a laptop, every command that Observatory shows can run from the page. On a server that others can open, someone at that computer types these three.
- A terminal that was turned on stays on when Observatory is opened to other computers later. The page says so before it turns them on.
- A proxy or tunnel on the same computer that hides itself, by asking for `localhost` and adding no header, cannot be told from a browser there. Phlo's own proxies do add one.
- In a stack with containers and no sign-in, a program inside one of the containers can pretend to be such a page. It could already ask for everything else on the list. Turn on sign-in when you run code there that you do not trust.
- For 30 seconds the password is in a file in `.phlo/host-jobs` that only its owner can read. This also holds for a project that keeps its passwords encrypted.

## Alternatives considered

- **A button for every administrator.** Rejected: without sign-in that is everyone who can open the page.
- **Only for people who signed in.** Rejected: it leaves out the laptop, which is where people want it.
- **Trust the address in the browser alone.** Rejected: a proxy that listens to everyone can ask for `localhost`.
- **Go by the setting that publishes ports.** Rejected: a Compose override or a service of one's own can publish a port without it.
