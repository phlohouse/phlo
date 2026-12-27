# ADR 0208: A service says where its web page is, and Observatory opens it

## Status

Accepted (2026-12-27).

- Decision owner: Phlo project maintainers
- Applies to `service.yaml`, `phlo.connect`, the host helper, `/api/v1/services` and Observatory.

## Context

ClickStack, Superset, Dagster and others have web pages of their own. To open one, people had to know its port, or find the tool on the Tools page. Dagster, Trino, Nessie and MinIO are no tools that someone adds, so they were not there at all. The ports are the project's choice, and with sign-in they are published by the gateway, so an address that Observatory writes down itself is wrong on many projects.

## Decision

1. **The service says that it has a page.** A `web_page` block in `service.yaml` has its title, its container port, its path, what to do there first and which setting holds the password. A tool's card says some of that already, and the block may not repeat it. Observatory has no list of names.
2. **The host helper finds the address.** It has the packages of every service and the rendered stack, which the API's container has not. It writes the published port, `http` or `https`, and whether other computers can reach the port beside each service that it reads. `/api/v1/services` answers with that.
3. **The browser makes the link.** It knows by which name it came. On the lakehouse's own computer it uses `localhost`. From elsewhere it uses the same host name, and only for a port that is open to others. A project that gives a tool a domain of its own gets a link to that.
4. **A tool opens in a new tab.** One that says `inside: true` also opens beside a page of Observatory, in a frame that cannot take over the browser tab. Each value was checked against what the tool's own image sends, and a tool that was not tried has none.
5. **What does not open says why.** A stopped tool leads to where someone can start it.

## Consequences

- Another package's service is in the menu and in search as soon as its `service.yaml` has the block.
- A link shows a few seconds after a service was added, when the helper has read it. Without a helper there are no links.
- An upgrade of a tool can forbid the frame. Its page then stays empty beside Observatory, and still opens in a new tab.

## Alternatives considered

- **Pass every tool through Observatory's own address.** Rejected: most of these pages work only at the root of an address, and each would need rules of its own. Observatory's sign-in would also reach pages that phlo did not write.
- **Read the address from container labels.** Rejected: services that run without containers have none.
- **Try whether a page can be framed when someone opens it.** Rejected: a browser does not tell the page around it, and asking from the server costs a request to each tool.
