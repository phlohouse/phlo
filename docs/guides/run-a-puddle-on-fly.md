# Run a puddle on Fly.io

A puddle runs on your own computer, and its schedules stop when you close the lid. `phlo host add fly` gives the project a small machine at [Fly.io](https://fly.io). The machine sleeps when nothing runs. It wakes for each load, and then sleeps again. You pay for the time it is awake, and a little for its disk.

`phlo deploy` then puts versions live on that machine. The machine has no address on the internet. Only you can reach it, with your own Fly.io sign-in, until you [let other people in](#let-other-people-open-observatory) through Tailscale.

> Phlo 0.20 does not have this yet. Until the next release, [install the newest version](../getting-started/install.md#use-the-newest-version-before-it-is-released).

## What it costs

`phlo host add` shows the price before it makes anything. This table shows December 2026 prices for the default machine in London:

| Part | Price |
| --- | --- |
| Each hour that it is awake | about $0.03 |
| The 5 GB disk and the small machine that wakes the project, each month | about $1.25 |
| Together, awake 2 hours a day | about $2.90 a month |

Fly.io's Free plan covers the first $5 of each month, once your account has a card. It includes a disk of up to 5 GB. If a month costs more, Fly.io moves you to a paid plan. [Fly.io's price list](https://fly.io/pricing) has the current numbers.

The default machine has 2 GB of memory. A small shop with Observatory used 0.9 GB when idle and 1.3 GB during a load.

## Before you start

- The project runs without containers, like a [puddle](run-a-puddle-or-pond.md). [Tools that need Docker](add-a-tool.md#on-a-puddle) do not run on the machine.
- The project is a git repository of its own. You have committed everything, including `uv.lock`.
- You have a Fly.io account with a card. Make one with `flyctl auth signup`.
- Fly.io's program `flyctl` is [installed](https://fly.io/docs/flyctl/install/), and you are signed in: `flyctl auth login`.

## 1. Make the machine

```bash
uv run phlo host add fly
```

```text
A machine at Fly.io, called shop-fe1c37
  where      lhr, London
  size       shared-cpu-8x, 2 GB memory, 5 GB disk

Fly.io costs about $0.028 for each hour the machine is awake, plus $1.24 a month for storage and for waking it.
If it is awake 2 hours a day, that comes to about $2.90 a month, at December 2026 prices: https://fly.io/pricing
Fly.io's Free plan covers the first $5 of each month.

Make shop-fe1c37? [y/N]:
```

To use a different region, add `--region`. For example, `fra` is Frankfurt. For more disk space, add `--disk-gb 20`. You can change the size later, but not the region.

The command writes a `host:` block to `phlo.yaml`. Commit it:

```bash
git add -A
git commit -m "Run on a machine of its own"
```

## 2. Put the project on it

```bash
uv run phlo deploy HEAD
```

The first time takes a few minutes, because the machine installs the project's packages. Phlo also copies the project's secrets to the machine. At the end, the command says when the machine wakes:

```text
It sleeps when nothing runs, and wakes for: 0 6 * * * (Europe/London)
```

From now on, when you run `phlo deploy v12` in this project, `v12` goes live on the machine, not in your folder. Everything in [Put a version live, and go back](put-a-version-live.md) works there too, such as `phlo deploy --back` and `phlo deploy --status`. `phlo deploy` wakes the machine if it sleeps. With `--dry-run`, it also wakes the machine and copies the version, to check it there, but puts nothing live.

The machine gets only committed files. A load may read files that git does not track. If so, put those files in a bucket, or create them on the machine with `phlo host run`.

If the project's secrets are [encrypted](manage-secrets.md), the machine needs a key of its own to open them. The first `phlo deploy` then stops, adds that key to the encrypted file, and shows two commands: one to commit the file, and one to deploy again.

## 3. Take your tables along

The machine starts without tables. You may have tables in this folder that you want to keep. If so, copy them to the machine once:

```bash
uv run phlo host bring-tables
uv run phlo services stop
```

The first command replaces the tables, runs and secrets on the machine with the ones from your folder. The second command stops the project on your own computer. Then only the machine loads new data.

## 4. Send backups somewhere else

The machine's disk is on one computer at Fly.io, and that computer can break. So send a backup to a bucket every night. You can use a bucket at [Cloudflare R2](https://developers.cloudflare.com/r2/), or any other storage that works like S3:

```bash
uv run phlo backup remote on --endpoint https://ACCOUNT_ID.r2.cloudflarestorage.com --bucket shop-backups
uv run phlo backup schedule enable --cron "0 3 * * *" --keep-days 14
git commit -am "Back up every night"
uv run phlo deploy HEAD
uv run phlo host secrets
```

The last command copies the bucket's keys to the machine. The machine wakes for the backup, as it does for a load. If you set the backup time close to a load time, the machine wakes once instead of twice.

If you lose the machine, make a new one with steps 1 and 2. Then restore the newest backup on it:

```bash
uv run phlo host run -- phlo backup list --remote
uv run phlo host run -- phlo restore <backup-id> --remote --confirm <backup-id>
```

This brings back the tables, runs and secrets. It does not change the settings. The settings come from the version you deployed.

To see the result of the last backup, run:

```bash
uv run phlo host run -- phlo backup schedule status
```

## Open Observatory

```bash
uv run phlo host open
```

This wakes the machine and opens its Observatory at [localhost:3001](http://localhost:3001) on your computer. Nobody else can open it there. The connection stays open while the command runs. Press Ctrl-C to close it. The machine goes to sleep a few minutes later.

If your own Observatory uses that port, stop it with `uv run phlo services stop`, or choose another one with `--port 3002`.

## Let other people open Observatory

Other people can open the machine's Observatory through [Tailscale](https://tailscale.com), a private network between devices. Everyone has their own name and role. Nothing is open to the internet.

First, [turn on HTTPS in your Tailscale network](share-a-puddle.md#get-ready), which is step 2 in that guide. You do not need to install Tailscale on the machine, because Phlo does that for you. Then run this in the project's folder on your own computer:

```bash
uv run phlo share on
```

The command wakes the machine and shows a link. Open the link in your browser and add the machine to your network:

```text
Installing Tailscale 1.106.6 on the machine
Open this link to add the machine to your Tailscale network:

  https://login.tailscale.com/a/1a2b3c4d

Waiting for you to do that.
```

After that, the command shows the address, such as `https://shop-fe1c37.tail1234.ts.net`, and asks you to confirm. [Share a puddle through Tailscale](share-a-puddle.md#let-someone-in) explains how to give people roles. `phlo share status` and `phlo share off` also work on the machine.

### When people can open it

The address works while the machine is awake. Opening it cannot wake the machine. The machine stays awake while someone uses Observatory, and for ten minutes after that. A tab that stays visible on a screen counts as use. A tab in the background does not.

To make sure that the machine is awake for other people, choose one of these:

- Run `uv run phlo host open`. It wakes the machine, shows the shared address, and keeps the machine awake until you press Ctrl-C.
- Set the hours in which the machine stays awake, in the block that `phlo host add` wrote:

  ```yaml
  host:
    # what `phlo host add` wrote stays here
    awake:
      - "* 9-17 * * 1-5"
  ```

  The five fields say which minutes the machine stays awake. In this example, it stays awake from 9:00 until 18:00 on weekdays, in the project's time zone. Commit this change and deploy it. On the default machine, these hours cost about $6 a month.

### Roles and new versions

When you give someone a role in Observatory, the file `access/roles.yaml` changes on the machine, not in your folder. `phlo deploy` keeps that change.

If your new version changes the same file, `phlo deploy` stops and copies the machine's changes into your folder. Look at them, commit them, and deploy again. The command shows how.

### After about six months

Tailscale asks you to sign a device in again after 180 days. People then cannot open the address, and `phlo share status` says that the machine is not in your network. Run `phlo share on` again and open the new link. To prevent this, choose **Disable key expiry** for the machine in [Tailscale's list of machines](https://login.tailscale.com/admin/machines).

If you delete the machine with `phlo host remove`, also remove it from that list.

## Run a command there

Put any command after `--`. The machine wakes for the command, and stays awake until the command ends:

```bash
uv run phlo host run -- phlo materialize dlt_orders --partition 2026-12-22
uv run phlo host run -- phlo logs --runs
uv run phlo host run -- bash
```

`uv run phlo host status` says if the machine is awake and when it wakes next. This command does not wake the machine.

## Change it or delete it

| You want | Run |
| --- | --- |
| More memory | `uv run phlo host resize --memory-mb 4096` |
| A bigger disk | `uv run phlo host resize --disk-gb 20`. A disk cannot get smaller |
| A different processor | `uv run phlo host resize --size performance-1x` |
| A new value for a secret on the machine | `uv run phlo host secrets SHOP_API_KEY` |
| Delete the machine | `uv run phlo host remove`. This also deletes the tables on the machine, and the backups on its disk. Backups in a bucket stay |

After a resize, commit `phlo.yaml`, so that it shows the new size of the machine.

## When the machine wakes, and when it stays awake

The machine wakes for each `cron=` of a load, for the times under `schedules:`, for the backup, and when you run a command. It also wakes at the start of the hours under `host.awake`. It sleeps when nothing has run for two minutes. It never goes to sleep during a load, a backup, a deploy or a command that you run.

Fly.io cannot start a machine at an exact time. So a second, very small machine starts every hour. If the next load is due in the next 90 minutes, this small machine waits until that time. Then it wakes the project's machine. A load usually starts within a minute of its time.

Two things work only while the machine is awake:

- **Watched sources.** A load with `watch=` checks its source only while the machine is awake. To check the source every four hours, add a wake time to the block that `phlo host add` wrote:

  ```yaml
  host:
    # what `phlo host add` wrote stays here
    wake:
      - "0 */4 * * *"
  ```

- **The heartbeat.** Do not use [`heartbeat:`](send-alerts.md) for a machine that sleeps. The heartbeat service would get no signal while the machine sleeps, and would report a problem. [Alerts](send-alerts.md) for failed loads do work.

## If something is wrong

| You see | Do this |
| --- | --- |
| `It ran out of memory` in `phlo host status` | Give the machine more memory with `phlo host resize --memory-mb 4096` |
| The machine starts and then stops again | Read its log: `flyctl logs --app NAME`. If the project does not start, the machine stays up for a few minutes. In that time you can repair it with `phlo deploy --back` or `phlo host run -- bash` |
| `phlo host add` stopped before it finished | Run it again. It makes only the missing parts |
| `flyctl is not signed in` | `flyctl auth login` |

## Related

- [Put a version live, and go back](put-a-version-live.md)
- [Share a puddle through Tailscale](share-a-puddle.md)
- [Back up and restore](back-up-and-restore.md)
- [Put it on a server](../learn/put-it-on-a-server.md), if you want a server that is always on
