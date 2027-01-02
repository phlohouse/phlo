# Secure the stack

A new phlo project is set up for one person on one machine: only that machine can reach it, and there is no sign-in. Before other people use it, turn on what you need from this guide. Everything here is optional, and each part works on its own.

| You want to | Go to |
| --- | --- |
| See what is still open | [Check what is off](#check-what-is-off) |
| Turn on the usual options at once | [Turn on the usual options](#turn-on-the-usual-options) |
| Ask people to sign in to the web pages | [Sign-in for the web pages](#sign-in-for-the-web-pages) |
| Ask for a password on SQL queries | [Sign-in for the query engine](#sign-in-for-the-query-engine) |
| Encrypt traffic between the services | [Encrypt traffic inside the stack](#encrypt-traffic-inside-the-stack) |
| Hide columns, rows or tables from some people | [Limit who sees which data](#limit-who-sees-which-data) |
| Decide who may do what in Observatory | [Decide who may do what](#decide-who-may-do-what) |
| Let other machines reach the services | [Open it to other machines](#open-it-to-other-machines) |

phlo generates every password for you and keeps it out of `phlo.yaml` and git. See [Manage secrets](manage-secrets.md) to read, change or encrypt them.

## Check what is off

```bash
uv run phlo doctor --security
```

This lists every option you have not turned on, how much that matters, and the command that turns it on. It changes nothing.

| Result | Meaning |
| --- | --- |
| `ok` | It is on. |
| `info` | It is off, which is normal on your own machine. |
| `warn` | It is off or set wrongly, and that matters here. For example, other machines can reach the services, or the project is for production. |
| `not_applicable` | You do not run that service. |

In an automated check, add `--strict`. The command then fails when there is a warning.

## Turn on the usual options

```bash
uv run phlo services init --secure --force
uv run phlo services start
```

`--secure` encrypts traffic between the services, asks for a password on queries, encrypts stored files in MinIO, and records who ran which query in Trino. The choices are saved in `phlo.yaml`, so they stay on. Settings you made there yourself are kept.

It does not turn on sign-in for the web pages, limits on who sees which data, or encrypted secrets, because those need decisions from you.

## Sign-in for the web pages

```bash
uv run phlo services init --auth
uv run phlo services start
```

Observatory, the API, Dagster and the MinIO console now ask you to sign in. So do PostgREST, Hasura, pgweb, Grafana and Prometheus, if you added them. On a lake, [Trino asks you to sign in too](#sign-in-for-the-query-engine). To begin with there is one account. [Set up Observatory locally](set-up-observatory-locally.md#require-sign-in) shows how to use it.

Whoever opens pgweb can also change phlo's own records. To let it only read, set `PGWEB_READ_ONLY: "true"` under `env` in `phlo.yaml`.

This needs containers. If your puddle runs without them, [share it through Tailscale](share-a-puddle.md) instead.

### Use your company's sign-in

You need a sign-in service that supports OpenID Connect, such as Keycloak, Okta or Microsoft Entra.

1. In that service, create a client called `phlo` with these redirect addresses:

   ```text
   http://localhost:3001/oauth2/callback
   http://localhost:4000/oauth2/callback
   http://localhost:10006/oauth2/callback
   http://localhost:10002/oauth2/callback
   ```

2. Run `uv run phlo services init --auth` if you have not yet.
3. In `phlo.yaml`, turn the built-in account off and give the addresses of your service. This example is for Keycloak:

   ```yaml
   services:
     dex:
       enabled: false
   env:
     OAUTH2_PROXY_OIDC_ISSUER_URL: https://identity.example.com/realms/phlo
     OAUTH2_PROXY_CLIENT_ID: phlo
     PHLO_AUTH_JWT_ISSUER: https://identity.example.com/realms/phlo
     PHLO_AUTH_JWT_AUDIENCE: phlo
     PHLO_AUTH_JWT_JWKS_URL: https://identity.example.com/realms/phlo/protocol/openid-connect/certs
   ```

4. Store the client's secret and start the services:

   ```bash
   uv run phlo secrets set OAUTH2_PROXY_CLIENT_SECRET
   uv run phlo services init
   uv run phlo services start
   ```

5. Give your people a role: see [Decide who may do what](#decide-who-may-do-what).

If you can sign in but Observatory then shows `401 Unauthorized`, `PHLO_AUTH_JWT_AUDIENCE` is probably wrong. It must be the `aud` value in the tokens your service sends, which is not always the client's name. [Sign-in for the API](../reference/security-details.md#sign-in-for-the-api) explains how to find it.

## Sign-in for the query engine

On a lake, `phlo services init --auth` also turns on sign-in for Trino. People then use one account everywhere, and what they may see is the same in Observatory and in any program that connects to Trino. Their [role](#decide-who-may-do-what) decides what they see. You do not keep a second list of people.

Open Trino's web page to sign in with your account. With the Trino command line, add `--external-authentication`. If you change or remove someone's role, they see the difference within 15 seconds.

Someone needs a role in `access/roles.yaml` to use Trino. Trino does not know the groups that your company's sign-in service sends, so people who have a role only through a group can use Observatory, but get nothing from Trino.

If you use your company's sign-in, also add `https://localhost:10005/oauth2/callback` to its redirect addresses.

To have sign-in for the web pages but leave Trino open, add `--no-query-auth`. Anyone who can reach Trino can then use any name and see everything.

Sign-in for Trino also encrypts traffic to it, because Trino accepts passwords only over an encrypted connection. phlo makes an account for each of its own services, and one for you called `admin`. `phlo trino` signs in as `admin` by itself. This command prints the password for `admin`:

```bash
uv run phlo secrets get TRINO_ADMIN_PASSWORD
```

### Ask for passwords only on queries

You can also turn on sign-in for Trino without sign-in for the web pages:

```bash
uv run phlo services init --query-auth --force
uv run phlo services start
```

### Add accounts for programs

A program, such as a BI tool, signs in with a name and a password. List it in `phlo.yaml`:

```yaml
query_auth:
  enabled: true
  users:
    - user: finance-bi
      access: read
```

```bash
uv run phlo services init --force
uv run phlo services restart --service trino
uv run phlo secrets get QUERY_USER_FINANCE_BI_PASSWORD
```

The last command prints the password to hand over. Its name is the user name in upper case.

`read` allows only `SELECT`. `write` also allows creating, changing and deleting tables. The account can use every table, but cannot see anything that a rule hides from any role. To give the account exactly what a role has, name it under `subjects` in `access/roles.yaml`:

```yaml
subjects:
  services:
    finance-bi: [finance]
```

## Encrypt traffic inside the stack

The services talk to each other without encryption by default. To encrypt that traffic:

```bash
uv run phlo services init --tls --force
uv run phlo services start
```

PostgreSQL, MinIO, Nessie and Trino then use encrypted connections, with certificates that phlo makes for you in `.phlo/certs/`. The phlo API and Observatory still use plain HTTP, and so do some optional services. The [full list](../reference/security-details.md#encrypted-traffic) is in the reference.

A program on your machine has to trust these certificates before it can connect. `phlo` does so already. For other programs, point them at `.phlo/certs/ca.crt`:

```bash
curl --cacert .phlo/certs/ca.crt https://localhost:10005/v1/info
```

`uv run phlo services ports` prints examples for each service. To open the MinIO console in a browser without a warning, import that file into your system's list of trusted certificates.

Use the name `localhost`, not `127.0.0.1`, when you connect to Trino.

Certificates last 825 days, and `phlo doctor --security` warns you 30 days before they end. To make new ones, run the first command again and restart the services.

## Limit who sees which data

Everyone who can query sees every table, column and row. To hide some, an administrator can [write it in SQL](../reference/access-policies.md#hide-something-with-sql), or add rules in `access/tables/`, for example in a file for each table. This one shows analysts only the rows for the EU, with `***` in place of each email address:

```yaml
access_policies:
  - table: sales.customers
    roles: [analyst]
    column_masks:
      email: "'***'"
    row_filter: "region = 'EU'"
```

If you do not know which columns to hide, ask phlo. `uv run phlo authz personal-data`, or the page **Personal data** in Observatory, lists columns that [look like personal data](../reference/access-policies.md#find-personal-data) and that everyone can read. You decide about each.

To hide personal data in all tables at once, including the tables that your models make from them, [give the columns a label](../reference/access-policies.md#hide-everything-with-a-label). One rule then covers all of them.

On a lake, this one lets the Trino user `consumer_a` see only the tables listed. Tables you add later stay hidden from them:

```yaml
access_policies:
  - {users: [consumer_a], tables: [marts.orders, reporting.*]}
```

Run `uv run phlo services init` and `uv run phlo services restart` to apply the rules.

The rules also hold for programs that connect to Trino, once [people sign in to it](#sign-in-for-the-query-engine). Without sign-in, someone can avoid the rules by using another name.

To check the result, open a table in Observatory and choose **Who can see it**. Type a user's name to see what that person sees. [Column masks and row filters](../reference/access-policies.md) lists every setting.

## Decide who may do what

These rules cover actions in Observatory and the API, such as starting a load or approving data. They also say which tables someone may use, including in Trino. phlo writes them into two files when the project gets Observatory:

- `access/roles.yaml` says who has which role.
- `access/policies.yaml` says what each role may do.

An administrator can change them under **People and access** in Observatory, or [with SQL](../reference/auth-and-access.md#change-who-may-do-what). This gives one person a role:

```bash
uv run phlo authz sql "GRANT ROLE analyst TO USER ben"
```

You can also edit the files. Then check them and see what would change:

```bash
uv run phlo authz validate
uv run phlo authz plan
```

`uv run phlo authz sync` then copies the rules to services that keep their own, such as Trino, Postgres and MinIO.

To make the API refuse every request when it cannot check these rules, set this in `phlo.yaml`. Sign-in must be on:

```yaml
api:
  authorization:
    backend: default
    mode: required
```

[Sign-in and permissions](../reference/auth-and-access.md) explains roles and policies in full.

## Open it to other machines

By default only your own machine can reach the services. To let others in:

1. Turn on sign-in for the web pages and for queries, as above.
2. Put a firewall in front, so that only the people who need it can connect.
3. Run `uv run phlo services init --publish-all-interfaces --force`, then `uv run phlo services start`.

Use the flag each time you run `services init`. People should connect over HTTPS, which you set up in your own proxy or load balancer. See [Observatory behind your own proxy](../reference/security-details.md#observatory-behind-your-own-proxy).

For a server that people depend on, use [Run in production](run-in-production.md). It checks your settings before it starts:

```bash
uv run phlo services preflight --production
```

## What phlo does not do

You look after the firewall, HTTPS for visitors, your company's sign-in service, and how long logs are kept. Superset, OpenMetadata and ClickStack have their own accounts, so phlo's rules do not tell their users apart. Rules for the user `superset` hold for [everyone in Superset](../reference/access-policies.md#superset).

## Related

- [Manage secrets](manage-secrets.md) to read, change, encrypt and share passwords.
- [How the security options work](../reference/security-details.md) for what each option changes.
- [Run in production](run-in-production.md).
