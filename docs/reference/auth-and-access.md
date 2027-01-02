# Sign-in and permissions

Two separate questions decide whether someone can do something in phlo:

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
| What each action is called, and checking it in the API, the command line and Dagster | phlo |
| The sign-in service, its users and its groups | You |
| Who has which role | You |
| HTTPS, the firewall and the addresses people use | You |
| Permissions inside Hasura, PostgREST and Superset | You, in those programs |
| Users in the databases, and changing their passwords | phlo creates them. You decide when to change them. |

## Ways to prove who you are

`authentication.provider` in `phlo.yaml` chooses one:

| Provider | How a request proves who sent it | Use it for |
| --- | --- | --- |
| `jwt` | A signed token from your sign-in service. | People in a browser. |
| `service_token` | A fixed token for each program. | Programs. |
| `static` | A fixed list of users. | Trying things out. |
| `proxy` | Headers set by a proxy in front of the API, together with a shared secret. | A proxy that already signs people in. |

Its settings go in a block of the same name:

```yaml
authentication:
  provider: jwt
  jwt:
    issuer: https://identity.example.com/realms/phlo
    audience: phlo
    jwks_url: https://identity.example.com/realms/phlo/protocol/openid-connect/certs
```

Run `uv run phlo services init --force` after a change. Each setting also has a variable that starts with `PHLO_AUTH_`, listed in [All settings](settings.md). A variable that is set and not empty wins over the block, except the choice of provider: there, the two must agree.

`uv run phlo services init` sets up a new project without sign-in: `provider: static` with `dev_mode: true`, which makes everyone the administrator `dev_user`. Replace the whole `authentication:` block to change that.

A project that runs without containers can use [`phlo share on`](../guides/share-a-puddle.md) instead. People are then signed in under the name that they have in a private network such as Tailscale, and you do not need to change `authentication:`.

phlo keeps three kinds of caller apart, so that the log says which it was:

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

Two files say who may do what. Edit them, or [use SQL or Observatory](#change-who-may-do-what):

| File | Contents |
| --- | --- |
| `access/roles.yaml` | The roles, and who has each one. |
| `access/policies.yaml` | What each role may do. |

A rule names an action, such as `table.query`, and what it applies to. `*` stands for anything:

```yaml
policies:
  - policy_id: analysts-read-sales
    effect: allow
    principal:
      roles: [analyst]
    action: table.query
    resource:
      type: table
      id_pattern: sales.*
```

A pattern such as `env=sandbox` or `env=sandbox|*` is about Observatory, the API and Trino. Postgres, MinIO and Nessie ignore it. Everything that no rule allows is refused. Rules can only allow: `effect: deny` is not accepted.

| Command | What it does |
| --- | --- |
| `uv run phlo authz validate` | Checks the two files. |
| `uv run phlo authz plan` | Shows what would change in services that keep their own users, such as Postgres. |
| `uv run phlo authz sync` | Makes those changes. |
| `uv run phlo authz verify` | Checks that they still match. |

### What each service does with the rules

Observatory and the API read the two files themselves. `phlo authz sync` copies the rules for people who use a service directly. It covers the services that your project runs; a puddle has none.

| Service | What it gets |
| --- | --- |
| Postgres | A role such as `phlo_analyst` with the grants, for schemas and tables that are in Postgres. Nobody can sign in as it. Give it to a person with `GRANT phlo_analyst TO ann;`. |
| MinIO | A group with the role's name, which may read or write the tables' files. Add people to it with `mc admin group add`. Tables of each installed table store are covered, such as Iceberg and Delta. With Delta, call no schema `delta`: Iceberg would keep it in the folder of the Delta tables, so a rule for it is refused. |
| Nessie | A rule for each role. Nessie follows them only with `NESSIE_AUTHZ_ENABLED=true`, once people, Trino and phlo sign in to it. |
| Trino | A file that lists what each person in `access/roles.yaml` may read and change, and what is hidden from them. The file applies where people [sign in to Trino](../guides/secure-the-stack.md#sign-in-for-the-query-engine), and for the project's default environment. |

To take a rule away, delete it from `access/policies.yaml` and run `phlo authz sync` again.

### Rules for some tables

The Query page and notebooks check every table that a query names. A rule for `sales.*`, like the one above, is enough to open the Query page. The page then lists the tables of `sales` and refuses a query on any other. A rule for `env=sandbox|*` covers every table of that environment.

Whoever may query a view sees what the view selects, also when it reads tables that they may not query.

To change a table with SQL, a person needs `table.write` for it. See [Change tables with SQL](../guides/change-tables-with-sql.md).

### Work in one role

If you have several roles, all of them count. To work with only one, pick it under your name in Observatory, or run this on the Query page:

```sql
USE ROLE sales;
```

All of Observatory then shows and allows what `sales` does, together with the roles that it includes. `USE ROLE ALL` goes back to all your roles. You can choose a role that you have, or one that it includes. An administrator can choose any role, which is a quick way to see what it allows.

A notebook can have a role of its own. Pick it at the top of the notebook, or run `USE ROLE` in a cell. It applies to the notebook's SQL cells, is saved with the notebook, and is the role that its schedule uses.

A program names the role in a header. A role that the caller does not have gets `403`:

```bash
curl -H "Authorization: Bearer $TOKEN" -H "X-Phlo-Role: sales" \
  "https://api.example.com/api/v1/query/catalog?env=sandbox"
```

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

Without a `mode`, a development project is `optional` and a production project is `required`. `PHLO_ENVIRONMENT` says which of the two it is. You can choose `optional` in production. phlo then warns you each time it starts.

A refused request gets `401` if nobody signed in, and `403` if the person may not do it.

The same keys can stand under `services.phlo-api.authorization`, which wins. `PHLO_AUTHORIZATION_MODE` wins over both. `PHLO_AUTHORIZATION_BACKEND` must agree with the file if both name a backend.

### The roles to start with

In a lakehouse whose `policies.yaml` phlo wrote, five roles start with these rules. Nobody but you has one of them until you give it, or until someone signs in who is in the group `viewers`, `analysts`, `developers` or `operators` of your sign-in service.

| Role | Sees tables, runs and logs | Also |
| --- | --- | --- |
| `viewer` | Yes, but not the rows of a table | |
| `analyst` | Yes | Asks questions of the data, saves queries, runs notebooks, brings files, writes changes to models for others to try and approve |
| `operator` | Yes, but not the rows of a table | Runs pipelines and stops them, reads all that the services print |
| `developer` | Yes | All of the above, and changes data, models, notebooks and branches |
| `admin` | Yes | Everything, also who has access, the settings, passwords, backups and tools |

`service` is for programs and starts with nothing: write rules for it, or give a program one of the other roles.

The rules are yours to change. phlo adds them once and does not put back what you remove. If you remove all of them, or want a role without any, list the role under `roles:` in `roles.yaml`, and phlo leaves it alone. A project from before these rules gets them with `uv run phlo services init --force`. If you wrote `policies.yaml` yourself, phlo adds nothing, and a role allows only what your rules say. A rule can name one of these roles without `roles.yaml` listing it.

## Change who may do what

You can do it in three places. All of them change the two files in `access/`, keep your comments there, and apply right away.

- **People and access**, under **Lakehouse** in Observatory. Each window shows the same change as SQL.
- **SQL** on the Query page or in a notebook cell.
- **A terminal** in the project's folder: `uv run phlo authz sql`.

You can also edit the files yourself. The API sees that within a second.

Only an administrator can change access. This makes a role that reads one schema, and gives it to someone:

```sql
CREATE ROLE finance COMMENT = 'Looks after the money';
GRANT SELECT ON SCHEMA gold TO ROLE finance;
GRANT ROLE finance TO USER "carla@example.com";
```

| Statement | What it does |
| --- | --- |
| `CREATE ROLE finance` | Makes a role. It can open Observatory, save queries and run notebooks, and reads no table yet. |
| `DROP ROLE finance` | Removes the role, its rules, and the role from everyone who has it. |
| `GRANT SELECT ON SCHEMA gold TO ROLE finance` | Lets the role read the schema, also tables that are added later. |
| `GRANT WRITE ON TABLE gold.budget TO ROLE finance` | Lets the role change the table with SQL. |
| `GRANT SELECT ON ALL SCHEMAS TO ROLE finance` | Lets the role read everything. |
| `GRANT ROLE viewer TO ROLE finance` | Everyone with `finance` is now also a `viewer`. |
| `GRANT ROLE finance TO USER "carla@example.com"` | Gives someone the role. |
| `GRANT ROLE finance TO SERVICE loader` | The same for a program. |
| `CREATE USER carla`, `DROP USER carla` | Adds someone without a role, or removes them. |
| `SHOW ROLES`, `SHOW USERS` | Lists them. |
| `SHOW GRANTS` | Says what you may do. |
| `SHOW GRANTS TO ROLE finance`, `TO USER carla`, `OF ROLE finance`, `ON SCHEMA gold` | Says what a role or person may do, who has a role, and which roles can use a schema. |

To hide a column or some rows from a role, see [Limit who sees what](access-policies.md#hide-something-with-sql). To hide every column with personal data, [use a label](access-policies.md#hide-everything-with-a-label).

`REVOKE ... FROM` takes back what `GRANT ... TO` gave. Put a name between double quotes when it has other characters than letters, digits, `_` and `-`.

From a terminal, `--check` shows what would change and changes nothing:

```bash
uv run phlo authz sql "GRANT ROLE analyst TO USER ben" --check
```

Good to know:

- **Name people as they sign in**, by their email address or by the name that your sign-in service sends. An email address counts unless the service says that it did not verify it.
- **For someone in `roles.yaml`, only that file counts.** They no longer get roles from their groups. Someone in the file without any role has no access. `DROP USER` makes their groups count again.
- **phlo keeps no passwords for people.** `CREATE USER` does not make an account with your sign-in service.
- **Read and write are the only rights.** `GRANT INSERT` by itself is refused, because phlo cannot allow it without `UPDATE` and `DELETE`.
- **You cannot lock everyone out.** phlo refuses a change after which you, or everyone, would no longer be an administrator.
- **Without sign-in**, everyone is the same administrator, so everyone can change access. The roles that you give others count once people sign in.
- With `changes.commit: true` in `phlo.yaml`, each change is a commit.
- [Settings](configuration.md#change-a-setting) can be changed with SQL too.
- **They also apply in Trino**, within 15 seconds, for people who [sign in to it](../guides/secure-the-stack.md#sign-in-for-the-query-engine). If nobody signs in to Trino, Trino lets everyone see everything.

### Let a program in

Choose **Let a program in** on the People and access page, and give the program the token that you see. It needs the shared PostgreSQL storage. The token is shown once, and you can take it back on the same page. The program's roles are in `roles.yaml`, like everyone's.

To see what you yourself may do, open **Check one thing for yourself** on that page, or run `SHOW GRANTS`.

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
| `project:write` | Changing the project's files: new pipelines and models. |
| `admin` | All of the above. |

Such a token works beside your sign-in service, but not in regulated mode. Its subject has the roles that `roles.yaml` gives it. Without one there, `admin` counts as the role admin, `lakehouse:operate` and `project:write` as developer, and `lakehouse:read` as analyst. Your rules for that role then decide, and the scope is the most that the token may do.

A sign-in token that names one of these scopes can do no more than it says, also when the person has a role that allows more. Without such a scope, the person's roles and your rules decide.

Changes are limited in how often they can happen, and are recorded in `.phlo/audit/operations.jsonl`. A program that sends the same `Idempotency-Key` twice does the work only once.

## Record who did what

```yaml
api:
  audit: true
```

The API then records every refusal and every change in the `compliance_audit_log` table in PostgreSQL. Each record is signed, so that a later edit shows. What Observatory asks the lakehouse's computer to do is recorded with its kind and what it was done to, such as `secrets.set` on `MY_KEY`, and never with the value. Looking at data is not recorded, and neither is a page that asks what you may do. A change that cannot be recorded does not happen: the API answers `503` with `audit_unavailable`.

Read the log in Observatory, or from `GET /api/v1/admin/audit/records?surface=phlo-api`.

## Ask for a second sign-in step

```yaml
api:
  second_factor: true
```

Off by default. When it is on, these changes need someone who signed in with a second factor, such as a code from their phone, in the last five minutes:

- changing who may do what, on any page or with SQL, and making or stopping a token for a program
- merging a branch, tagging a release, and closing a report in regulated mode
- putting a table back to an earlier snapshot, and loading one again in full

Your sign-in service has to report the second factor to phlo in the token's `amr` and `auth_time`. phlo's own local sign-in has no second factor, so do not turn this on with it. `regulated: true` always turns it on.

A token made for a program can never make these changes, whatever you choose.

## Regulated mode

Use regulated mode for work that somebody audits. Turn it on with `regulated: true` in `phlo.yaml`, or with `PHLO_REGULATED=true`. It turns the audit on, asks for a reason each time somebody changes who may do what, and refuses to start without the settings it needs.

It also refuses services that let people get around phlo's rules, such as pgweb, Superset, Hasura, PostgREST and OpenMetadata. Every service says in its own definition whether it fits, and a service that says nothing is refused too. That includes your own services in `phlo.yaml`. `uv run phlo doctor --security` lists the refused ones in your stack, with the reason.

To run one anyway, accept it in `phlo.yaml`:

```yaml
surfaces:
  superset:
    allow: true
```

phlo then warns you and records it each time the API starts.

People have to sign in with [your company's sign-in service](../guides/secure-the-stack.md#use-your-companys-sign-in). The local sign-in of `--auth` has one account that everybody shares and no second step, so phlo refuses that too. To try regulated mode with it, accept `dex` in the same way.

Regulated mode needs a stack that runs in containers. A project without containers, such as a puddle, can't pass the checks of this mode. Its database listens on a port of your computer, and anyone who may read the project folder can read the data. Move such a project with [`phlo migrate stack lake`](../guides/move-between-stacks.md) first.

### Turn it on

1. Set up [sign-in](../guides/secure-the-stack.md#sign-in-for-the-web-pages) first. That also writes the two files in `access/`, which regulated mode needs.
2. In regulated mode, the `phlo` command asks the rules in `access/policies.yaml` too. It knows you by `PHLO_AUTH_SUBJECT`. Give yourself the role `admin`:

   ```bash
   export PHLO_AUTH_SUBJECT=carla
   uv run phlo authz sql "GRANT ROLE admin TO USER carla"
   ```

   The rules that phlo starts with are about Observatory and the API, and none of them is about commands. Add them to `policies:` in `access/policies.yaml`. These two let administrators run every command and save passwords:

   ```yaml
   - policy_id: admin-runs-commands
     effect: allow
     principal:
       roles: [admin]
     action: "*"
     resource:
       type: "*"
       id_pattern: "*:*"
   - policy_id: admin-saves-secrets
     effect: allow
     principal:
       roles: [admin]
     action: secrets.write
     resource:
       type: secrets
       id_pattern: "*"
   ```

   A command is called `cli:` and its name, such as `cli:services.start`. One of a package has the package's name in front, such as `dbt:dbt.run`.

3. Add `regulated: true` to `phlo.yaml`. Then write the services' files again, so that the databases are not open on any port, and look at what is missing:

   ```bash
   uv run phlo services init --production --force
   uv run phlo doctor --security
   uv run phlo services start
   ```

phlo is alpha software. Check the [support matrix](support-matrix.md) before you rely on this mode.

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
