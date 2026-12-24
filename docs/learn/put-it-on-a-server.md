# Put it on a server

Your project works, but only while your own computer is on. In this chapter it moves to a server. It starts again by itself after a reboot, makes a backup every night, and takes a new version of your code without losing a run.

You need:

- A Linux machine that you can reach with `ssh` and where you may use `sudo`. A small one is enough: 2 processors, 4 GB of memory and 20 GB of disk.
- git on that machine.
- An empty git repository that both machines can reach, for example a private one on GitHub.

You do not need Docker. If you have no server at hand, read along. Each step also works in a second folder on your own computer, except those that start with `sudo`.

![Your computer pushes code and encrypted secrets to git. The tables are copied once. From then on the server loads its own data, and writes a backup to another machine each night. The key that opens the secrets stays on each machine.](../images/shop-on-a-server.svg)

## 1. Send the project to git

Three things make up your lakehouse, and they travel in different ways:

| What | How it gets to the server |
| --- | --- |
| The code: `workflows/`, `transforms/`, `phlo.yaml` and the rest | In git |
| The secrets, such as the key that hides email addresses | In git, encrypted |
| The tables | As a copy of a folder. They are too large for git, and they change every day |

You made a git repository in chapter 2. Commit what changed since then, give this version a name, and send it to your empty repository:

```bash
git add .
git commit -m "Run every day, with alerts"
git tag v1
git remote add origin git@github.com:you/shop.git
git push -u origin HEAD --tags
```

The encrypted secrets are in `.phlo/secrets.sops.env`. Phlo's own `.gitignore` lets that file through and holds back everything else in `.phlo/`.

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

On your own computer you started everything by hand. On a server, let the system do it. That takes `sudo`, which the user `phlo` may not use, so go back to your own user:

```bash
exit
```

Save this as `/etc/systemd/system/phlo-shop.service`, for example with `sudo nano`:

```ini
[Unit]
Description=Phlo, the shop
Wants=network-online.target
After=network-online.target

[Service]
Type=oneshot
RemainAfterExit=yes
User=phlo
WorkingDirectory=/srv/shop
ExecStart=/srv/shop/.venv/bin/phlo services start
ExecStop=/srv/shop/.venv/bin/phlo services stop
TimeoutStartSec=300

[Install]
WantedBy=multi-user.target
```

Then switch it on:

```bash
sudo systemctl enable --now phlo-shop
```

From now on the worker and Observatory start when the machine does. Try that now, and not on the day you need it. Run `sudo reboot`, wait a minute, sign in again and ask:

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

One thing is left, and only because this shop is made up. `shop.py` has to make new orders each day, or the load finds no payment file. Let the system run it. `exit` makes you your own user again:

```bash
exit
echo '5 * * * * phlo cd /srv/shop && .venv/bin/python shop.py trade yesterday >/dev/null' | sudo tee /etc/cron.d/shop-orders
```

It runs every hour and skips a day that it has made already, so it works in any time zone. With a real shop you leave this out.

If the machine was off at 06:00, the worker loads yesterday as soon as it is back.

## 5. Look at it from your own computer

Observatory has no sign-in here. Everyone who can open the page can do everything with it. That is why it listens only on the server itself, and why you should not open its port to the network.

You can still reach it, through the `ssh` connection that you already trust. On your own computer:

```bash
ssh -N -L 3001:localhost:3001 you@your-server
```

While this runs, [localhost:3001](http://localhost:3001) on your computer shows the server's Observatory. If you have your own running there too, stop it first with `uv run phlo services stop`, since both use the same number.

This is fine for you and one or two colleagues with an account on the server. If more people need the page, give them a sign-in. That needs a pond or a lake, which are described at the end of this chapter.

## 6. Make a backup every night

A puddle is a folder, so a backup is a copy of that folder. Stop Phlo while you copy, or you may copy a table that is half written. Create `backup.sh`:

```bash
#!/bin/sh
# Copy the whole project while nothing writes to it, and keep 14 days.
set -eu
umask 077
trap 'systemctl start phlo-shop' EXIT
systemctl stop phlo-shop
mkdir -p /var/backups/shop
tar -czf "/var/backups/shop/$(date +%F).tar.gz" -C /srv/shop \
    --exclude=./.venv --exclude=./.phlo/bin --exclude=./.phlo/duckdb .
find /var/backups/shop -name '*.tar.gz' -mtime +14 -delete
```

The three folders that it leaves out hold programs, and Phlo downloads those again. `umask 077` makes the copy readable for the administrator only. The `trap` line starts Phlo again also when the copy fails, for example because the disk is full.

Add the file to git:

```bash
git add backup.sh
git commit -m "Back up every night"
git push
```

Get it onto the server, as the user `phlo`:

```bash
sudo -iu phlo
cd /srv/shop
git pull
exit
```

Then let the system run it each night at 02:00, well before the loads:

```bash
echo '0 2 * * * root sh /srv/shop/backup.sh' | sudo tee /etc/cron.d/phlo-shop
```

Two things are still missing, and people usually find out too late:

- **The copy is on the same disk.** Send it to another machine or to cloud storage as well, with the tool that you already use for that, such as `rsync` or `rclone`.
- **The key is not in it.** The backup holds the secrets, encrypted. Keep a copy of `/home/phlo/.config/sops/age/keys.txt` in your password manager. If you still have your own computer, its key opens them too.

### Try to restore it

A backup that you have never restored is only a hope. Make one now, unpack it in an empty folder, and ask it a question:

```bash
sudo sh /srv/shop/backup.sh
sudo mkdir /srv/restored
sudo sh -c 'tar -xzf /var/backups/shop/$(date +%F).tar.gz -C /srv/restored'
sudo -iu phlo
cd /srv/restored
uv sync
uv run phlo semantic query --metric revenue
```

You should see the number that the real one gives. Then remove the copy:

```bash
exit
sudo rm -r /srv/restored
```

This is also the way back after a disaster: unpack the newest copy in `/srv/shop`, run `uv sync`, and start. Afterwards, load the days since that copy again. [Backups and recovery](../concepts/backups-and-recovery.md) helps you decide how often is often enough.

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

So let somebody else expect a sign of life. Services such as [Healthchecks.io](https://healthchecks.io) give you a web address and send you a message when nobody has opened it for a day. The end of the backup is a good moment, because then you know that the machine is on *and* that the backup worked. Add the address you got to the end of the job:

```bash
exit
echo '0 2 * * * root sh /srv/shop/backup.sh && curl -fsS https://hc-ping.com/your-id' | sudo tee /etc/cron.d/phlo-shop
```

## When this is no longer enough

A puddle on one server goes a long way. These are the signs that you have outgrown it:

| You notice | Move to |
| --- | --- |
| Several people query and load at the same time, or need to sign in | A **pond**: the list of tables moves to PostgreSQL, and everything runs in Docker |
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
