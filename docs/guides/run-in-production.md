# Run in production

This guide sets phlo up on one server that other people depend on. It covers passwords, access, backups, alerts and a final check.

phlo runs on a single machine. If that machine stops, phlo stops, so plan for how long you can be without it.

## Before you start

You need:

- A server with Docker and enough disk space for your data to grow.
- A project that already works on your own machine, in a git repository.
- Someone who looks after the server: its firewall, HTTPS, backups and upgrades.

Run all commands on the server, in the project's folder. Clone the repository there first, then install the packages:

```bash
uv sync
```

## 1. Say that this is production

On the server, set this for every session, for example in the shell profile of the account that runs phlo:

```bash
export PHLO_ENVIRONMENT=production
```

phlo then refuses default passwords and checks more before it starts.

## 2. Create the services

```bash
uv run phlo services init --production
```

This writes the settings into `.phlo/` and generates a new password for every service. Do not copy the passwords from your own machine. Passwords that you got from elsewhere, such as an API key, you add yourself:

```bash
uv run phlo secrets set GITHUB_TOKEN
```

[Manage secrets](manage-secrets.md) shows how to encrypt them or keep them in a secret manager.

## 3. Decide who can get in

By default only the server itself can reach the services. Before you let anyone else in, follow [Secure the stack](secure-the-stack.md) to:

1. turn on sign-in, with your company's accounts
2. ask for a password on queries
3. encrypt the traffic between the services
4. put HTTPS and a firewall in front

Do not open Postgres, MinIO, Nessie or Trino to a network you do not trust.

## 4. Check, then start

```bash
uv run phlo services preflight --production
uv run phlo services start
```

`preflight` lists what is wrong and does not start anything. An option you have not turned on shows as `off`. That does not stop you, but read those lines. If something fails, `services start` refuses to start too.

Once everything runs, check the parts that need running services, and list which ports are open:

```bash
uv run phlo services preflight --production --live
uv run phlo doctor
uv run phlo services ports
```

[What production readiness checks](../reference/security-details.md#what-production-readiness-checks) explains each check.

## 5. Back up, and try a restore

```bash
uv run phlo backup schedule enable
```

This makes a backup every night at 02:00 in the project's `timezone`. Backups stay on the same machine unless you also send them elsewhere, so do that too: see [Back up and restore](back-up-and-restore.md#send-sets-to-an-s3-bucket).

Before people depend on the server, restore a backup into a copy of the project and look at the data. A backup you have never restored may not work.

## 6. Hear about problems

[Send alerts](send-alerts.md) to Slack, email or PagerDuty when a run, a check, a backup or a service fails. The alerts come from the same server, so also use an outside service that tells you when they stop. Make a check at a service such as [healthchecks.io](https://healthchecks.io), store its address with `uv run phlo secrets set HEARTBEAT_URL`, and add it to `phlo.yaml`:

```yaml
schedules:
  heartbeat: ${HEARTBEAT_URL}
```

phlo requests that address every 5 minutes while schedules run. When the requests stop, the service writes to you.


These commands show how things are:

```bash
uv run phlo status
uv run phlo services status
uv run phlo logs
uv run phlo metrics summary
```

Watch the free disk space as well.

If a feature in Observatory does not work, open **Settings → Feature readiness**. It shows which part is missing and what to do.

## 7. Write down what to do when

Before you go live, write these down and try each one:

- how phlo starts again after the server restarts
- how to [put a new version of your project live, and go back](put-a-version-live.md) after a change goes wrong
- how to [upgrade phlo](upgrade-phlo.md)
- who to call, and when

## Ready to go live

All of these should be true:

- `preflight --production --live` passes.
- `phlo doctor` reports no failures.
- You have restored a backup and checked the data.
- You have received a test alert (`uv run phlo alerts test`).

## Which versions are supported

```bash
uv run phlo support status
```

This lists the package versions that belong together, and whether yours match. `Production ready` in that list is about the phlo release, not your server. [Packages](../reference/packages.md) says how well each package is supported.

## What phlo does not cover

Version 1.0 is for one project on one server. Kubernetes, a second server that takes over when the first one fails, and servers in several regions are not part of it.

phlo has not been validated for GxP or other regulated work. It has a regulated mode and can collect evidence about runs, but nobody has checked phlo against a regulatory standard.

## More than one API process

Run one copy of the phlo API, which is the default. If one is not enough, read [Run several copies of the API](../reference/api-workers.md) first.

## Related

- [Secure the stack](secure-the-stack.md)
- [Back up and restore](back-up-and-restore.md)
- [Maintain a table](maintain-a-table.md) to keep queries fast and free disk space.
- [Recover a failed run](recover-a-failed-run.md)
