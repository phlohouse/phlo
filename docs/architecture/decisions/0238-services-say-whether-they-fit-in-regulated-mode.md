# ADR 0238: Services say whether they fit in regulated mode

## Status

**Accepted (2027-01-02)**

- Decision owner: phlo project maintainers
- Changes [ADR 0060](0060-regulated-mode-and-signed-service-identity.md), decision 2

## Context

Regulated mode refused every service that was missing from fixed lists of names in
`phlo.security.gating`. The lists had fallen behind. A lake made with
`phlo services init --auth` and `regulated: true` could not start, because the gateway and
oauth2-proxy, which every sign-in service needs in front of the pages, were not on them, and
neither was Dex. RustFS, SeaweedFS, the DBOS worker and Traefik were missing too.

The check also looked only at services that `phlo.yaml` names. A service that is on by default,
such as Superset when its package is installed, ran without being checked. The API runs the
check in a container where most service packages are not installed, so it cannot ask them there.

## Decision

1. **A service declares it.** `service.yaml` takes a `regulated` block with `supported` and
   `because`. All services that phlo ships have one. The core names no service.
2. **Silence means no.** A service without the block was not reviewed, and is refused.
3. **The container carries the answer.** The Compose generator stamps the label
   `phlo.regulated`, as it does for `phlo.internal`. It removes that label from a service
   that is written in `phlo.yaml`, so that a project cannot approve its own service unseen.
   A container without the label is refused, even with the name of a package's service, since
   `phlo.yaml` can put something else in its place.
4. **Every service in the generated Compose file is checked**, and not only the named ones.
5. **The operator decides.** `surfaces.<service>.allow: true` accepts any refused service,
   with a warning and an audit event at each start.
6. **A project without containers does not pass.** Its database listens on a port of the
   computer and its data files are open to whoever may read the folder. The check says so, and
   names `phlo migrate stack lake`. It is not weakened.
7. **The setting `surfaces.<service>.allow_writes` is gone.** Nothing enforced it: Hasura and
   PostgREST were refused whatever it said.

## Consequences

- A lake whose people sign in with their organisation's service starts in regulated mode.
- Dex, the local sign-in, declares that it does not fit: it has one shared account and no second
  step. Accepting it lets someone try regulated mode without a sign-in service of their own. The
  start of the services honours that too, where it used to refuse without a way out.
- A stack that ran Superset or pgweb unnoticed in regulated mode is now refused until the
  operator accepts or removes it.
- A third-party package has to add the block before its service runs there without `allow`.
- The declaration is the package author's word. Installing a package is already trusting it with
  code, so this adds no new trust.

## Alternatives considered

- **Add the missing names to the lists.** They would fall behind again, and packages from
  others could never be on them.
- **Let unknown services pass with a warning.** That loosens the check for exactly the
  services that nobody looked at.
- **Ask the installed packages when the API starts.** Its image holds few of them.
