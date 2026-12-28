# ADR 0208: A private network can sign people in to a project without containers

## Status

Accepted (2026-12-27).

- Decision owner: Phlo project maintainers
- Applies to `phlo.sharing`, `phlo share`, phlo-api, Observatory and the `private_network` capability. Tailscale is in phlo-core-plugins.

## Context

A project without containers has no sign-in: whoever reaches Observatory is its administrator, so it listens on loopback. People who wanted to share it had to tunnel over SSH, or move to a stack in Docker with an identity provider, an OAuth proxy and a gateway.

A private network such as Tailscale already knows who uses each device, gives a computer a name with an HTTPS certificate, and can pass requests on to a local port with the person's name in a header. Any program on the same computer can send that header too.

## Decision

1. **Sharing is one optional command and is off by default.** `phlo share on` gives Observatory an address, `status` shows it and `off` closes it.
2. **The network is a capability.** `private_network` says what this computer is called and whose it is, publishes paths, and says who sent a request. The command, the API and Observatory name no network.
3. **One path of the address signs people in.** The network passes `/phlo-sign-in` to a path of phlo-api that is made from the project's key, and everything else to Observatory. Phlo-api asks the network who is there and gives the browser a signed cookie for 12 hours. Observatory hands the API that token and decides nothing.
4. **The header alone is never believed.** The Tailscale provider asks the local daemon who the device belongs to. On Linux it also checks that the connection was opened by the user that the daemon runs as.
5. **`access/roles.yaml` decides.** Someone whose name has no role gets a page that says so, and no cookie. Roles are read with each request.
6. **While a project is shared, nobody is the local user.** The API needs a token on loopback too. It starts to ask before the address is opened, and stops only after the address is closed. When the file that says so is missing and the network still leads here, the API answers nobody. It looks again every few seconds, because a network can start after the API does.
7. **The state belongs to the computer.** `.phlo/sharing.json` holds the address and the key, outside Git, so a copy of the project on a laptop stays as it was.

## Consequences

- Terminals and passwords in Observatory are off while a project is shared, because a request can claim to come from any page.
- Commands of the project's owner sign in with the key, which only the owner can read.
- Other operating systems do not say which user opened a connection. There, another user of the same computer can read the secret path from the network's settings and imitate it.
- Another network or an authenticating proxy fits by implementing six methods.

## Alternatives considered

- **Trust the header on every request**, as with a reverse proxy. Rejected: Observatory would have to pass on headers that any local program can send to it.
- **Have the network reach phlo by a Unix socket** whose folder only it can open. Rejected: Tailscale serves sockets only for root, and not in its app for macOS.
- **Run the OAuth proxy and an identity provider without containers.** Rejected: three more programs, and one more password for each person.
- **Write the choice to `phlo.yaml`.** Rejected: every copy of the project would ask for a sign-in that only one computer can give.
