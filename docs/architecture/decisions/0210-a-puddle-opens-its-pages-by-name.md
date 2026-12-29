# ADR 0210: A puddle opens its pages by name, through a process of its own

## Status

Accepted (2026-12-28).

- Decision owner: phlo project maintainers
- Applies to projects without containers of their own (`infrastructure.container_backend: none`), the host helper, `phlo services start`, `phlo services ports` and Observatory.
- Builds on [ADR 0209](0209-a-service-says-where-its-web-page-is.md).

## Context

Someone with a puddle had to open Observatory at port 3001 and ClickStack at port 18080. On a lake, Traefik gives names. It finds containers, and a puddle's own services are not in any. It would also bring a container engine to a stack that needs none.

Three things make names harder than a proxy with a fixed list. Port 80 may be taken, and an ordinary user of Linux may not have it. Several projects may run at once. And phlo gives out a terminal or a password only to a page that nobody else can open, which it decides from the name in the address and from what a proxy adds to the request.

## Decision

1. **The names end in `phlo.localhost`.** Browsers take such a name for the computer they run on, so nothing has to be set up. `http://observatory.phlo.localhost` is on from the start, and `names: false` in `phlo.yaml` turns it off. The ports keep working.
2. **The host helper starts a small process that leads each request to its service.** It is part of phlo and needs no other program. Which names there are comes from the services' `web_page` and the ports that the helper read.
3. **One process serves all projects.** Each writes in a folder of the user that it runs, and holds a lock there. The one that has the port serves everyone's names. When it ends, another takes the port. The project that started first has the short names. All have a name with their own in it, such as `observatory.shop.phlo.localhost`.
4. **Port 80, or else 8880.** The address then has the port in it. A port that another program answers at is left alone.
5. **Only this computer gets an answer.** It listens at the loopback address. macOS gives port 80 to an ordinary user only at all addresses together, so there it closes each connection that comes from elsewhere. A request for any other name gets an empty page, so a website that points its own name here learns nothing.
6. **It adds nothing to a request.** The rule for the terminal and passwords therefore works as it does at `localhost`: a name under `.localhost` is this computer. What another proxy in front has added stays in the request, and the rule still refuses.
7. **It changes two things in an answer.** A redirect to the service's own `localhost` port goes to the name, and a cookie loses `Domain=localhost`. Otherwise signing in to ClickStack ends at the port, or not at all.
8. **Observatory links to names for someone who came by name.** Safari does not know these names on every version of macOS, so at `localhost:3001` the links keep their ports.

## Consequences

- Each tool has cookies of its own. At `localhost` they share them across ports.
- A page with a certificate has no name, because the certificate is for `localhost`.
- When the project with the short names stops, another one has them from then on.
- Each request has its own connection. Home loads as fast by name as at the port (about half a second in six tries each).

## Alternatives considered

- **Traefik in a container.** Rejected: a puddle may have no container engine, and a container cannot reach services that listen on this computer only.
- **Traefik or Caddy as a process.** Rejected: one more program to download, update and check for each system, for a list of at most a dozen names. Several projects would still have to agree on who has the port.
- **Names that end in `.phlo`.** Rejected for now: they need an entry in the computer's settings and an administrator's password.
