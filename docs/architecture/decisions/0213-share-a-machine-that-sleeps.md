# ADR 0213: A machine that sleeps is shared through a network that phlo brings to it

## Status

Accepted (2026-12-28).

- Decision owner: Phlo project maintainers
- Applies to `phlo share`, `phlo host`, `phlo deploy`, `phlo.hosting`, the `private_network` capability and phlo-core-plugins.

## Context

`phlo share on` gives Observatory an address in a private network ([ADR 0211](0211-a-private-network-signs-people-in.md)), and phlo neither installs nor starts that network. A project on a machine of `phlo host add` ([ADR 0212](0212-a-project-on-a-machine-that-sleeps.md)) has nobody at that machine who could. The machine starts bare after each sleep, except for its disk.

It also sleeps, and a request that comes through the private network cannot wake it. And roles that people are given in its Observatory change `access/roles.yaml` there, while `phlo deploy` refuses a folder with uncommitted changes.

## Decision

1. **A network may say that phlo can bring it.** `InstallsItself` is optional, beside `PrivateNetwork`: `bring` installs and runs its program, `join` adds the machine to somebody's network by a link that they open, and `stop` ends it. phlo calls these on its own machines only. On a person's computer it still installs and starts nothing.
2. **`phlo share` acts on the machine when the project has one,** as `phlo deploy` does.
3. **Tailscale is one fixed version, checked by its SHA-256.** Its program and its state are on the disk, so the machine keeps its name and stays signed in. The keeper has it running while the project is shared.
4. **It gets a network interface of its own.** Without one, in userspace mode, Tailscale passes what arrives on to the same port of 127.0.0.1, where services listen that ask nobody who they are. A machine that has no `/dev/net/tun` is refused.
5. **People keep the machine awake, and tabs do not.** A request of somebody who signed in counts for ten minutes. Observatory marks what a page out of sight asks by itself, and that does not count. `host.awake` names hours in which the machine is awake for people who cannot wake it.
6. **A deploy keeps roles that were given since the last version.** It carries uncommitted changes of `access/roles.yaml` and `access/policies.yaml` over, as `git checkout` would, and puts them back when the deploy fails. When the new version changes the same file, a person has to bring the two together. From another computer, `phlo deploy` brings the machine's changes there first.

## Consequences

- Nobody has to open the machine to the internet or add another sign-in to it.
- Somebody who opens the address while the machine sleeps gets no answer, and no page that says why.
- Tailscale asks for a new sign-in after 180 days, unless its owner turns that off for the machine.
- The version of Tailscale changes with a release of phlo, and not by itself.
- `phlo host open` cannot use localhost while the project is shared, since the sign-in is for the shared address. It shows that address and keeps the machine awake.
- It was tried with Headscale, an open server for Tailscale's own programs, and with the stand-in for Fly.io. Tailscale's service and Fly.io's machines need accounts, so no test uses them.

## Alternatives considered

- **Wake the machine when somebody opens the address.** Rejected for now: something of the project's would have to be on the network all the time, which costs as much as a small machine that is always on.
- **Ask for a Tailscale key and keep it on the machine.** Rejected: a link that its owner opens needs no secret, and the owner sees which machine they add.
- **Let the machine's owner install Tailscale by hand.** Rejected: everything outside the disk is gone after a sleep, so it would have to be done in a way that phlo knows.
- **Commit roles on the machine.** Rejected: the project's history would then have two ends, and the machine cannot push.
