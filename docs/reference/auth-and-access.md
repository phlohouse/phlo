# Sign-in and permissions

Two separate questions decide whether someone can do something in Phlo:

- **Who is it?** *Authentication* answers this. A sign-in page, a token or a password proves it.
- **May they do this?** *Authorisation* answers this. Rules say which roles may do what.

A new project asks neither: only your own computer can reach it, and its one user may do everything. [Secure the stack](../guides/secure-the-stack.md) shows how to turn both on. This page is for looking things up.

## What a request goes through

```mermaid
flowchart TD
    person["A person or a program"] --> who["Authentication: who is it?"]
    who --> may["Authorisation: may they do this?"]
    may --> api["The API and Observatory do the work"]
    api --> data["Trino, PostgreSQL and storage check their own users"]
```

| Part | Who sets it up |
| --- | --- |
| What each action is called, and checking it in the API, the command line and Dagster | Phlo |
| The sign-in service, its users and its groups | You |
| Who has which role | You |
| HTTPS, the firewall and the addresses people use | You |
| Permissions inside Hasura, PostgREST and Superset | You, in those programs |
| Users in the databases, and changing their passwords | Phlo creates them. You decide when to change them. |

## Ways to prove who you are

`authentication.provider` in `phlo.yaml` chooses one:

| Provider | How a request proves who sent it | Use it for |
| --- | --- | --- |
| `jwt` | A signed token from your sign-in service. | People in a browser. |
| `service_token` | A fixed token for each program. | Programs. |
| `static` | A fixed list of users. | Trying things out. |
| `proxy` | Headers set by a proxy in front of the API, together with a shared secret. | A proxy that already signs people in. |

The settings of each one start with `PHLO_AUTH_` and are in [All settings](settings.md).

Phlo keeps three kinds of caller apart, so that the log says which it was:

| Kind | Example | When |
| --- | --- | --- |
| `user` | `alice@example.com` | A person. |
| `service` | `service:phlo-api` | A program that calls another. |
| `platform` | `platform:dagster-daemon` | A schedule or sensor, with no person behind it. |

When one service calls another, it sends its own short-lived token, not the person's. Two headers keep the story together: `X-Phlo-Initiator` names the person who started it, and `X-Phlo-Correlation-Id` is the same in every log line about it.

## Sign-in with your company's account

`uv run phlo services init --auth` sets up a sign-in page. The guide shows [how to connect it to your company's sign-in](../guides/secure-the-stack.md#use-your-companys-sign-in). This is what then happens:

```mermaid
sequenceDiagram
    participant Browser
    participant Traefik
    participant oauth2-proxy
    participant phlo-api

    Browser->>Traefik: Open a page
    Traefik->>oauth2-proxy: Is this person signed in?
    oauth2-proxy->>Browser: No. Go to the sign-in page
    Browser->>oauth2-proxy: Signed in
    oauth2-proxy->>Browser: A session cookie
    Browser->>Traefik: Open the page again, with the cookie
    Traefik->>phlo-api: The request and a signed token
    phlo-api->>phlo-api: Check the token itself
    phlo-api-->>Browser: The page
```

The API checks the signature, the sender, the intended receiver and the time of every token. It does not trust headers that only claim a name. If it can no longer get the keys to check tokens, it answers `503` until it can.

Use the same issuer in both programs. These are the settings, with example values:

```dotenv
PHLO_AUTHENTICATION_PROVIDER=jwt
PHLO_AUTH_JWT_ISSUER=https://auth.example.com/application/o/phlo/
PHLO_AUTH_JWT_AUDIENCE=phlo-api
PHLO_AUTH_JWT_JWKS_URL=https://auth.example.com/application/o/phlo/jwks/
PHLO_AUTH_JWT_GROUPS_CLAIM=groups
OAUTH2_PROXY_PROVIDER=oidc
OAUTH2_PROXY_OIDC_ISSUER_URL=https://auth.example.com/application/o/phlo/
OAUTH2_PROXY_CLIENT_ID=phlo-api
OAUTH2_PROXY_CLIENT_SECRET=<secret>
OAUTH2_PROXY_COOKIE_SECRET=<generated-secret>
OAUTH2_PROXY_COOKIE_SECURE=true
OAUTH2_PROXY_REDIRECT_URL=https://api.example.com/oauth2/callback
```

- The audience must be one of the `aud` values in the token. It is usually the client ID, but some services put the callback address there.
- To give roles by group, the token must contain the groups.
- `TRAEFIK_DOMAIN` is the end of the API's host name.
- Production needs the issuer, the audience and the JWKS address. A shared secret is not accepted there.

## Roles and rules

Two files say who may do what:

| File | Contents |
| --- | --- |
| `.phlo/authorization/roles.yaml` | The roles, and who has each one. |
| `.phlo/authorization/policies.yaml` | What each role may do. |

A rule names an action, such as `dataset.query`, and what it applies to. `*` stands for anything:

```yaml
policies:
  - policy_id: analysts-read-sales
    effect: allow
    principal:
      roles: [analyst]
    action: dataset.query
    resource:
      type: dataset
      id_pattern: sales.*
```

A pattern such as `env=sandbox` or `env=sandbox|*` is about Observatory and the API, and `phlo authz sync` passes it by. Everything that no rule allows is refused. Rules can only allow: `effect: deny` is not accepted.

| Command | What it does |
| --- | --- |
| `uv run phlo authz validate` | Checks the two files. |
| `uv run phlo authz plan` | Shows what would change in services that keep their own users, such as Trino. |
| `uv run phlo authz sync` | Makes those changes. |
| `uv run phlo authz verify` | Checks that they still match. |
| `uv run phlo authz revert` | Undoes what `sync` did. |

### When the API checks the rules

```yaml
api:
  authorization:
    backend: default
    mode: required
```

`backend: default` uses the two files above. A package can add another backend.

| `mode` | No backend is set | A backend is set |
| --- | --- | --- |
| `optional` | Requests are allowed. | Every request is checked. |
| `required` | Requests are refused with `503`. | Every request is checked. |

Without a `mode`, a development project is `optional` and a production project is `required`. You can choose `optional` in production. Phlo then warns you each time it starts.

A refused request gets `401` if nobody signed in, and `403` if the person may not do it.

The same keys can stand under `services.phlo-api.authorization`, which wins. `PHLO_AUTHORIZATION_MODE` wins over both. `PHLO_AUTHORIZATION_BACKEND` must agree with the file if both name a backend.

### Give people roles from Observatory

**Lakehouse**, **People and access** shows who can get in and what each role allows, and changes roles without editing files. It needs the shared PostgreSQL storage and an administrator. The roles are `admin`, `operator`, `developer`, `analyst`, `viewer` and `service`.

In a lakehouse whose `policies.yaml` Phlo wrote, the first five start with these rules. Nobody but you has one of them until you give it, or until someone signs in who is in the group `viewers`, `analysts`, `developers` or `operators` of your sign-in service.

| Role | Sees tables, runs and logs | Also |
| --- | --- | --- |
| `viewer` | Yes, but not the rows of a table | |
| `analyst` | Yes | Asks questions of the data, saves queries, brings files, suggests changes to models |
| `operator` | Yes, but not the rows of a table | Runs pipelines and stops them, reads all that the services print |
| `developer` | Yes | All of the above, and changes data, models, notebooks and branches |
| `admin` | Yes | Everything, also who has access, the settings, passwords, backups and tools |

`service` is for programs and starts with nothing: write rules for it, or give a program one of the other roles.

The rules are yours to change. Phlo adds them once and does not put back what you remove. If you remove all of them, or want a role without any, list the role under `roles:` in `roles.yaml`, and Phlo leaves it alone. A project from before these rules gets them with `uv run phlo services init --force`. If you wrote `policies.yaml` yourself, Phlo adds nothing, and a role allows only what your rules say. A rule can name one of these roles without `roles.yaml` listing it.

To let someone new in, choose **Invite someone**. Phlo gives you a link to send them. It works once, for a week, and only for someone who signs in with that email address. A newer invitation for the same address replaces the older one. To let a program in, choose **Let a program in**, and give it the token. You can take that token back on the same page.

The same from the command line, with an administrator's token in `PHLO_AUTHZ_TOKEN`:

```bash
uv run phlo authz identity --api-url https://api.example.com roles
uv run phlo authz identity --api-url https://api.example.com members
uv run phlo authz identity --api-url https://api.example.com assign user-subject
```

`assign` asks for the full list of roles, not only the new one, and for a reason. To run it from a script:

```bash
uv run phlo authz identity --api-url https://api.example.com assign user-subject \
  --role analyst --role viewer --expected-version 3 \
  --operation-id reviewed-access-change-4 \
  --justification 'Approved analytical access' --yes
```

Good to know:

- Roles given here apply to the whole installation and replace the ones from the sign-in service's groups.
- If you do not know whether a change arrived, run exactly the same command again, with the same operation ID. `409` means that somebody changed the member in between, so look at the member first.
- The first administrator cannot be made here. Put them in `roles.yaml`.
- The address must use HTTPS, unless it is this computer.

To see what you yourself may do, open **Check one thing for yourself** on that page, or run:

```bash
uv run phlo authz identity --api-url https://api.example.com \
  permissions dataset.query dataset sales.orders
```

## Tokens for agents and scripts

With sign-in on, a program that uses the API or the [MCP server](../getting-started/coding-agents.md#connect-the-mcp-server) needs a token. For one project on one computer, `PHLO_API_TOKENS` is enough:

```bash
export PHLO_API_TOKENS='{
  "agent-token": {
    "subject": "agent:local",
    "scopes": ["lakehouse:read", "lakehouse:operate", "project:write"]
  }
}'
```

A *scope* says how much the token may do. Give the least that works:

| Scope | Allows |
| --- | --- |
| `lakehouse:read` | Looking: status, logs, tables, queries. |
| `lakehouse:operate` | Running things: loads, retries, backfills, schedules, branches, approvals. |
| `project:write` | Changing the project's files: new workflows and models. |
| `admin` | All of the above. |

A sign-in token that names one of these scopes can do no more than it says, also when the person has a role that allows more. Without such a scope, the person's roles and your rules decide.

Changes are limited in how often they can happen, and are recorded in `.phlo/audit/operations.jsonl`. A program that sends the same `Idempotency-Key` twice does the work only once.

## Record who did what

```yaml
api:
  audit: true
```

The API then records every refusal and every change in the `compliance_audit_log` table in PostgreSQL. Each record is signed, so that a later edit shows. Looking at data is not recorded. A change that cannot be recorded does not happen: the API answers `503` with `audit_unavailable`.

Read the log in Observatory, or from `GET /api/v1/admin/audit`.

## Ask for a second sign-in step

```yaml
api:
  second_factor: true
```

Off by default. When it is on, these changes need someone who signed in with a second factor, such as a code from their phone, in the last five minutes:

- inviting someone, changing a role, and making or stopping a token for a program
- merging a branch, tagging a release, and closing an incident
- putting a table back to an earlier snapshot, and loading one again in full

Your sign-in service has to report the second factor to Phlo in the token's `amr` and `auth_time`. Phlo's own local sign-in has no second factor, so do not turn this on with it. `regulated: true` always turns it on.

A token made for a program can never make these changes, whatever you choose.

## Regulated mode

`regulated: true` in `phlo.yaml`, or `PHLO_REGULATED=true`, is for work that somebody audits. It turns the audit on, refuses to start without the settings it needs, and keeps two services off because they go around Phlo's rules: pgweb, and OpenMetadata when people reach it directly. To run one anyway, set `surfaces.<service>.allow: true`. Phlo warns you and records that you did.

Phlo is alpha software. Check the [support matrix](support-matrix.md) before you rely on this mode.

Before production, run:

```bash
uv run phlo services preflight --production
```

It says which sign-in and audit checks pass, which fail, and which do not apply because you chose to leave them off.

## Related

- [Secure the stack](../guides/secure-the-stack.md)
- [Limit who sees what](access-policies.md)
- [Privacy and access](../concepts/privacy-and-access.md)
- [How the security options work](security-details.md)
