# Put it on a server

Your project works, but only while your own computer is on. In this chapter it moves to a server. It starts again by itself after a reboot, makes a backup every night, and takes a new version of your code without losing a run.

You need:

- A Linux machine that you can reach with `ssh` and where you may use `sudo`. A small one is enough: 2 processors, 4 GB of memory and 20 GB of disk.
- git on that machine.
- An empty git repository that both machines can reach, for example a private one on GitHub.

You do not need Docker. If nobody has to open the project all day, a machine that sleeps between loads is cheaper and needs less care: [Run a puddle on Fly.io](../guides/run-a-puddle-on-fly.md). If you have no server at hand, read along. Each step also works in a second folder on your own computer, except those that start with `sudo`.

![Your computer pushes code and encrypted secrets to git. The tables are copied once. From then on the server loads its own data, and writes a backup to another machine each night. The key that opens the secrets stays on each machine.](../images/shop-on-a-server.svg)

## 1. Send the project to git

Three things make up your lakehouse, and they travel in different ways:

| What | How it gets to the server |
| --- | --- |
| The code: `workflows/`, `transforms/`, `phlo.yaml` and the rest | In git |
| The secrets, such as the key that hides email addresses | In git, encrypted |
| The tables | As a copy of a folder. They are too large for git, and they change every day |

The secrets are still in readable text, in `.phlo/secrets/.env`, and git leaves that file out. Encrypt them, so that they can travel with the code:

```bash
uv run phlo secrets encrypt
```

```text
Encrypted the project's secrets into .phlo/secrets.sops.env (safe to commit).
Created an age key in /home/you/.config/sops/age/keys.txt. Back it up somewhere safe: without it nobody can start this lakehouse or restore its backups.
```

You made a git repository in chapter 2. Commit what changed since then, give this version a name, and send it to your empty repository:

```bash
git add .
git commit -m "Run every day, with alerts"
git tag v1
git remote add origin git@github.com:you/shop.git
git push -u origin HEAD --tags
```

Phlo's own `.gitignore` lets `.phlo/secrets.sops.env` through and holds back everything else in `.phlo/`.

## 2. Let the server read the secrets

Sign in to the server. This guide keeps the project in `/srv/shop`, with a user called `phlo` that owns it. The last two lines install uv for that user:

```bash
sudo useradd --create-home --shell /bin/bash phlo
sudo install -d -o phlo -g phlo /srv/shop
sudo -iu phlo
curl -LsSf https://astral.sh/uv/install.sh | sh
exec bash -l
```

If your repository is private, the server needs permission to read it. Make an SSH key for it with `ssh-keygen -t ed25519`, and add the public part to the repository as a [deploy key](https://docs.github.com/en/authentication/connecting-to-github-with-ssh/managing-deploy-keys#deploy-keys), which can read this one repository and nothing else. If it is public, use its `https://` address below instead.

Then get the project:

```bash
git clone git@github.com:you/shop.git /srv/shop
cd /srv/shop
uv sync
```

`uv sync` installs exactly the versions that you use yourself, because they are in `uv.lock`.

The server cannot read the secrets yet. It needs a key of its own. This makes one and shows the public part:

```bash
uv run phlo secrets key
```

```text
age1pwwhyz7mqsshzn623qxshjyaj02sk6c4utxenmcrj0336gzu0ajqlq8rqg
Created an age key in /home/phlo/.config/sops/age/keys.txt. Back it up somewhere safe.
```

The public part is not secret, so you can send it in a chat. On *your own computer*, which can already read the secrets, let this key in:

```bash
uv run phlo secrets recipients add age1pwwhyz7mqsshzn623qxshjyaj02sk6c4utxenmcrj0336gzu0ajqlq8rqg
git commit -am "Let the server read the secrets"
git push
```

Then fetch that on the server, where you are still the user `phlo` in `/srv/shop`, and check:

```bash
git pull
uv run phlo secrets list
```

It lists the names of the secrets, and no values. No password was ever sent in readable form, and you can take the server's access away with `phlo secrets recipients remove`.

## 3. Bring the tables

You could leave the tables behind. Everything in the lakehouse comes from the sources and your code, so the server could load all days again. It is worth trying in an empty folder, because it does *not* work here:

```text
Did not materialize *
  fct_sales: fct_sales: gold_fct_sales_generated_not_null_customer_version_id failed (test returned 18 row(s))
```

Some customers moved in the second week, and the shop's database only knows where they live now. The orders they placed before that have no address that was true at the time. You have those addresses, since you saved every version from the first day. The source has forgotten them.

This is true for almost every lakehouse: after a while it knows more than its sources. So take the tables with you. On your own computer, stop everything and pack them:

```bash
uv run phlo services stop
tar -czf shop-tables.tar.gz --exclude=.phlo/bin --exclude=.phlo/duckdb .phlo source
scp shop-tables.tar.gz you@your-server:/tmp/
```

`.phlo` holds the tables and the record of every run. The two folders that are left out hold programs, and Phlo downloads those again. `source` is in it because `shop.py` writes the shop's data to that folder. A real shop's database stays where it is, and the server connects to it.

On the server, unpack it in the project and ask for the revenue:

```bash
cd /srv/shop
tar -xzf /tmp/shop-tables.tar.gz
uv run phlo semantic query --metric revenue
```

The number is the same as on your own computer. From now on, only the server loads. Do not let both do it, because then you have two lakehouses that slowly become different.

## 4. Start it with the machine

On your own computer you started everything by hand. On a server, let the machine do it. Start Phlo, and tell it to come back after a reboot:

```bash
uv run phlo services start
uv run phlo services boot enable
```

This uses `cron`, the scheduler that nearly every Linux machine has. If the command says that `crontab` is missing, install it with `sudo apt install cron`.

From now on the worker and Observatory start when the machine does. Try that now, and not on the day you need it. Leave the `phlo` user with `exit`, run `sudo reboot`, wait a minute, sign in again and ask:

```bash
sudo -iu phlo
cd /srv/shop
uv run phlo services status
```

```text
SERVICE      STATUS
dbos-worker  Up (native, pid 437)
observatory  Up (native, pid 438)
phlo-api     Up (native, pid 414)
postgres     Up (native, pid 401)
```

If something is missing, `.phlo/logs/start-at-boot.log` says what happened.

One thing is left, and only because this shop is made up. `shop.py` has to make new orders each day, or the load finds no payment file. Let the system run it. That needs `sudo`, which the user `phlo` may not use, so `exit` makes you your own user again:

```bash
exit
echo '5 * * * * phlo cd /srv/shop && .venv/bin/python shop.py trade yesterday >/dev/null' | sudo tee /etc/cron.d/shop-orders
```

It runs every hour and skips a day that it has made already, so it works in any time zone. With a real shop you leave this out.

If the machine was off at 06:00, the worker loads what it missed as soon as it is back.

## 5. Look at it from your own computer

Observatory has no sign-in here. Everyone who can open the page can do everything with it. That is why it listens only on the server itself, and why you should not open its port to the network.

You can still reach it, through the `ssh` connection that you already trust. On your own computer:

```bash
ssh -N -L 3001:localhost:3001 you@your-server
```

While this runs, [localhost:3001](http://localhost:3001) on your computer shows the server's Observatory. If you have your own running there too, stop it first with `uv run phlo services stop`, since both use the same number.

This is fine for you and one or two colleagues with an account on the server. If more people need the page, [share it through Tailscale](../guides/share-a-puddle.md): everyone then opens the same private address, and you decide by name who may do what.

## 6. Make a backup every night

First say when, and how long to keep them. On your own computer, add this at the end of `phlo.yaml`:

```yaml
backup:
  schedule: "0 2 * * *"
  retention:
    keep_days: 14
```

Send that to git:

```bash
git commit -am "Back up every night"
git push
```

On the server, fetch it and switch it on:

```bash
sudo -iu phlo
cd /srv/shop
git pull
uv run phlo backup schedule enable
```

Every night at 02:00, well before the loads, Phlo stops for a moment, copies the tables, the settings and the secrets to `.phlo/backups`, and starts again. It deletes backups that are older than 14 days. `uv run phlo backup status` shows what you have, and you get an alert when one fails.

Two things are still missing, and people usually find out too late:

- **The copy is on the same disk.** Send it somewhere else as well. `uv run phlo backup remote on` does that for cloud storage: run it on your own computer too, and commit what it changes. For another machine, copy `.phlo/backups` with a tool such as `rsync`.
- **The key is not in it.** The backup holds the secrets, encrypted. Keep a copy of `/home/phlo/.config/sops/age/keys.txt` in your password manager. If you still have your own computer, its key opens them too.

### Try to restore it

A backup that you have never restored is only a hope. Make one now:

```bash
uv run phlo backup create
```

It ends with the id of the backup, such as `20261224T122121Z-7fbd9e`. Get the project a second time in an empty folder, and put the backup in there. Type your own id in the two places of `BACKUP_ID`:

```bash
git clone /srv/shop ~/restored
cd ~/restored
uv sync
uv run phlo restore /srv/shop/.phlo/backups/BACKUP_ID --confirm BACKUP_ID --no-restart
uv run phlo semantic query --metric revenue
```

You should see the number that the real one gives. Then remove the copy:

```bash
rm -rf ~/restored
exit
```

This is also the way back after a disaster: get the project from git, and restore the newest backup in it. Afterwards, load the days since that backup again. [Backups and recovery](../concepts/backups-and-recovery.md) helps you decide how often is often enough.

## 7. Put a new version live

Sooner or later you change a model. Do not edit files on the server. Change them on your own computer, look at the effect with `phlo try` as in chapter 4, then commit and name the version:

```bash
git commit -am "Call the app orders by their channel"
git tag v2
git push origin HEAD v2
```

On the server, fetch it and put it live:

```bash
sudo -iu phlo
cd /srv/shop
git fetch --tags
uv run phlo deploy v2
```

```text
Checking v2 in a separate copy

v2 loads, with 10 assets. It replaces 6c457f9f65 and changes 1 file:
  changed  transforms/silver/orders.sql
Running jobs finish first. New ones wait until the version is live.

Put v2 live? [y/N]: y
Stopping dbos-worker, observatory, phlo-api, postgres
Changing the project's folder to v2
Starting dbos-worker, observatory, phlo-api, postgres
Loading the project where it runs
Loaded 10 assets

v2 is live. Every run from now on is marked with it.
Return to the version before it with: phlo deploy --back
```

It replaces the commit that was on the server, and names it by its number. The version is checked *before* anything stops. One with a mistake in it never becomes live. If the numbers are wrong all the same, go back:

```bash
uv run phlo deploy --back
```

That brings back the code, and not the tables. Whatever the wrong version wrote, you repair as in chapter 4: load those days again. [Put a version live](../guides/put-a-version-live.md) explains the rest.

## 8. Notice when the server is silent

Your alerts come from the server. When it is off, they are off, and silence looks the same as good news.

So let somebody else expect a sign of life. Services such as [Healthchecks.io](https://healthchecks.io) give you a web address, and send you a message when nobody has opened it for a while. Phlo opens it every five minutes, for as long as the worker runs. On your own computer, add the address you got under `schedules:` in `phlo.yaml`:

```yaml
schedules:
  cron: "0 6 * * *"
  heartbeat: https://hc-ping.com/your-id
```

At the service, ask for a message after half an hour of silence, since the backup also stops the worker for a moment. Then put this version live, as in step 7.

## When this is no longer enough

A puddle on one server goes a long way. These are the signs that you have outgrown it:

| You notice | Move to |
| --- | --- |
| Several people query and load at the same time | A **pond**: the list of tables moves to PostgreSQL, and everything runs in Docker |
| Other tools must read the tables directly, or new data must be approved before anyone sees it | A **lake**: Iceberg tables, with Trino for queries |

You do not start again. `phlo migrate stack` moves the project with its tables and its history, and your loads stay as they are. [Choose your stack](../guides/choose-your-stack.md) compares the three, and [Move between stacks](../guides/move-between-stacks.md) has the steps.

## What you have now

- A server that loads, builds and checks every morning, also after a reboot
- Code and secrets in git, with the readable secrets nowhere
- A backup that you have restored once
- A way to put a change live, and a way back
- A message when something fails, and another when everything is silent

**Next:** [Share it with others](share-it-with-others.md)

## Go further

- [Manage secrets](../guides/manage-secrets.md) for changing them and taking access away
- [Run in production](../guides/run-in-production.md) for a pond or a lake, with sign-in and encryption
- [Environments and deployment](../concepts/environments-and-deployment.md) on trying changes away from the real tables
