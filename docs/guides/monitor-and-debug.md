# Monitor and debug

When something fails, start here:

```bash
uv run phlo why last-failed
```

It names the cause of the most recent failure and what to run next. The rest of this guide is for when that is not enough. It shows how to find which run failed, what it was doing, and whether your code, your data or a service caused it.

## 1. Check project and service health

Start with the diagnostic commands before reading individual logs:

```bash
uv run phlo doctor
uv run phlo status
uv run phlo services status
```

`doctor` checks your machine, the project and the running services, and prints a fix under each problem. `status` lists every asset with its last run and how fresh it is. `services status` lists the containers, their health and their ports. In a healthy project `doctor` ends with `Everything is in order`.

## 2. See what is happening and what is unusual

`phlo logs` with nothing else answers two questions: what is running now, and what is not as it normally is.

```bash
uv run phlo logs
```

```text
Running now
  ▶ dlt_events · partition 2026-12-10 · write · 31.0s so far (usually 1.0s to 1.2s)  run ff0ef1d8

Unusual  last hour
  14:53:41  new        dagster-daemon        code server: no heartbeat in 20 seconds, shutting down
  14:52:10  changed    dlt_events > extract  rows 1,204 (usually 90 to 110)
                       phlo logs --run ff0ef1d8 --diff
  14:41:07  failed     dlt_orders            ConnectionError: connection refused
                       phlo why dlt_orders
  14:40:58  down       nessie                was killed (exit 137) and came back

Quiet  minio · postgres · trino: nothing unusual in 3,112 lines
```

| Kind | Meaning |
| --- | --- |
| `failed` | A run failed. The line below it is the `phlo why` command that explains it. |
| `changed` | A number is outside the range it had in earlier good runs of the same step, or a service is writing far more than it usually does. |
| `new` | A service wrote a kind of line it has never written before. |
| `stopped` | Something regular has gone missing: a line a service wrote at steady intervals, or an asset that ran on a steady schedule. |
| `down`, `restarted`, `unhealthy` | What a service's container did. |
| `silent` | A run stopped reporting in the middle of a stage and gave no result. |

phlo learns what is normal from earlier runs, so a new project shows less here. It needs three good runs before it can call a number `changed`, and about an hour before it can judge a service. Until then, the service is listed under `Learning`.

| Option | Effect |
| --- | --- |
| `--since 6h` | Look further back than the last hour (`10m`, `2h`, `1d`). |
| `--follow` | Keep going: print every run's stages and your own log lines as they happen, and each new unusual thing once. |
| `--json` | Emit the view as JSON. |

## 3. Read the run

Every run is recorded in the project, and `phlo logs` reads it back as a tree:

```bash
uv run phlo logs --runs
uv run phlo logs --run last-failed
uv run phlo logs --run 4e09d3ba --attempt 1
```

`--run` takes a run id, the start of one, `last` or `last-failed`. The tree shows each step, every attempt at it, the stages inside the attempt, and under each stage the log lines, queries and commits that happened there. A failed run ends with its cause: the error, the stage it happened in, the line of your code that raised it, whether every attempt failed the same way, and which stages never ran.

```text
run e65fc400  failed  after 1m 46s  partition 2026-12-09  started 15:17:12

dlt_events
├─ attempt 1 of 2  failed  359ms  15:17:12
└─ attempt 2 of 2  failed  272ms  15:17:47
   └─ extract  failed  3ms
      ├─ info  about to call the vendor API for 2026-12-09
      ├─ warn  vendor API answered slowly (4.2s)
      └─ error ConnectionError: vendor API refused the connection: HTTP 503

Cause  ConnectionError: vendor API refused the connection: HTTP 503
       raised at domains/csv/ingest/events.py:22 in events during extract
       the same error on all 2 attempts
       did not run: validate, write
```

`phlo run` itself does not show these stages. It shows the result, and the cause when a run fails. To see the stages while a run is going, use `phlo logs --follow` in a second terminal.

To add lines of your own, call `print` or `phlo.log("fetched page", page=3)` in your code. They appear under the stage that wrote them.

Runs are kept for 14 days in `.phlo/runs`. To keep them longer, set `PHLO_RUN_JOURNAL_DAYS` under `env:` in `phlo.yaml`.

### Read the debug detail of a failed run

When a step fails, phlo keeps extra detail about it, so you do not have to run it again to see more. The last line of the run's log, in `phlo logs --run`, tells you how to read it:

```text
6 lines of debug detail were kept because the run failed: phlo logs --run f545206d --verbose
```

```bash
uv run phlo logs --run last-failed --verbose
```

```text
dlt_nightly_events  failed  1.5s
├─ debug nessie_resource_initialized  base_url=http://nessie:19120 explicit_base_url=False
├─ debug capability_resolved  capability_type=table_store capability_name=iceberg
├─ extract  1,200 rows  ok  423ms
```



### Ask why

`phlo why` answers for an asset (its most recent run) or a run:

```bash
uv run phlo why dlt_events
uv run phlo why last-failed
```

```text
✗ dlt_events has failed since 2026-12-10 02:00 (1 attempt in the last run, 1 run)

  Cause      PanderaContractValidationError: 171 of 1,200 rows failed
             during validate
  Probably   dlt_events > extract: rows 1,200, usually 96 to 104
             warned for the first time: "vendor payload is Nx its usual size"
  Effect     dlt_events: no table commit was recorded in this run
             raw.events was last committed by run a1fbd5bd
  Note       Cause is the error the run recorded. Probably is a guess from what changed.

  phlo logs --run 0f67cf3f          the full run
  phlo logs --run 0f67cf3f --diff   against the last good run
  phlo run dlt_events               try again
```

**Cause** is the error itself. **Probably** is a guess, from what was different compared with earlier good runs. If there are no good runs yet, there is no guess.

### Compare with the last good run

```bash
uv run phlo logs --run last-failed --diff
```

```text
run 0f67cf3f against run a1fbd5bd  started 2026-12-09 02:00:04  succeeded in 7.5s
numbers are judged against the last 3 good runs

  changed   dlt_events > validate: failed, was ok
            dlt_events > extract: rows 1,200, usually 96 to 104
  new       "vendor payload is Nx its usual size"
  missing   dlt_events > write
```

`changed` lists numbers that are well outside their usual range, `new` lists messages no good run had, and `missing` lists steps that did not happen this time.

### See how recent runs went

To see whether one failure is part of a pattern, look at the totals:

```bash
uv run phlo metrics summary
uv run phlo metrics asset dlt_events
```

`summary` counts the project's recent runs, how many failed, how long they took and how much they wrote. `asset` lists the recent runs of one asset. Both read the records phlo keeps of each run, so no service has to be running. A number that no run recorded shows as "not recorded".

To chart these numbers in a tool of your own, export them to a file as JSON, CSV or Prometheus text. For example, as CSV:

```bash
uv run phlo metrics export \
  --format csv --output runs.csv --period 7d
```

### See what the services did during the run

Sometimes a run fails because a service stopped. `phlo logs --run` also shows what the services did during the run:

```text
run 01dee0d7  failed  after 3m 33s  partition 2026-12-10  started 02:00:41

dlt_events
├─ attempt 1 of 4  failed  26.3s  02:00:41
...
└─ attempt 4 of 4  failed  26.3s  02:03:48
   ├─ extract  50 rows  ok  25.3s
   └─ write  merge into raw.events  failed  108ms
      └─ error ConnectionError: ... Connection refused

services during this run
├─ nessie  was killed (signal 9, exit code 137)  02:01:01  during dlt_events > extract  and did not come back
│  its last lines before that:
│    2026-12-10 02:00:57,836 INFO  [io.quarkus.http.access-log] ... "GET /api/v1/config HTTP/1.1" 200 62
└─ 13 others had nothing to report

Cause  ConnectionError: ... Connection refused
       during write
       the same error on all 4 attempts
```

If the run used more memory than it may, it is stopped before it can say anything itself. Then you see this:

```text
run 4598ec1b  failed  partition 2026-12-10  started 02:53:16

services during this run
├─ dagster  ran out of memory (limit 4 GB)  4 times, 02:53:21 to 02:55:25  (this run was running in it)
└─ 13 others had nothing to report

Cause  OutOfMemory: the dagster container, which was running this run, ran out of memory (limit 4 GB)
       4 times in this run
       last heard from the run: "building the vendor payload in memory"
```

Allow it more memory in `phlo.yaml`, or change your code to handle less data at once:

```yaml
services:
  dagster:
    memory: 6g
```

Then run `uv run phlo services init` and `uv run phlo services start`.

Dagster at `http://localhost:10006` shows the same runs with its own step logs and asset checks.

## 4. Read the raw service output

When the question is about a service rather than a run, read what the containers wrote:

```bash
uv run phlo logs --all --lines 100 --timestamps
uv run phlo logs --all trino --since 10m
```

Naming a service, or passing any of the options below except `--since` and `--follow`, also gives raw output, as does `phlo services logs`.

| Option | Effect |
| --- | --- |
| `--lines N` | Limit the number of log lines. |
| `--since VALUE` | Show entries after a relative or absolute time. |
| `--until VALUE` | Stop at a time boundary. |
| `--timestamps` | Include timestamps in the output. |
| `--follow` | Keep printing new lines. |
| `--backend NAME` | Select the container backend (`docker`, `podman`). |

## 5. Look at the table and what it feeds

Check whether the table changed, and which assets read it:

```bash
uv run phlo tables history raw.events
uv run phlo query "SELECT count(*) FROM raw.events"
uv run phlo lineage inspect dlt_events --direction downstream
```

`phlo tables history` lists every version of the table with its time, so a run that failed before its write left nothing there.

`phlo lineage` needs one more package: `uv add phlo-lineage`, then `phlo services restart`. It records what each run reads and writes from then on, so an asset appears after its next run. [See what a table is built from](see-what-a-table-is-built-from.md) tells you more, including how to set this up on a puddle.

## 6. Reproduce one partition

Run the failed asset again for its exact partition:

```bash
uv run phlo run dlt_events --partition 2025-01-15
```

A run that works shows `✓ dlt_events loaded`. One that fails shows its cause. [Recover a failed run](recover-a-failed-run.md) covers when it is safe to repeat a run, and how to repeat many days.

## 7. Look in the browser

To stay in the terminal, [watch your lakehouse there](watch-in-a-terminal.md) with `phlo monitor`.

Observatory shows the same runs, plus asset health, table previews and quality results. Add it once:

```bash
uv run phlo services add observatory
```

Then open `http://localhost:3001`:

- **Home** says what needs someone now: each problem once, with how many tables it stopped. If 30 tables failed because one source was down, that is one line, not 30. Pick one to see when it began, what it said and what to do.
- It also lists checks that fail without stopping a load, late tables, and what people reported. To look into one, choose **I'll take it**, so nobody else starts on it too. See [Keep track of a problem](keep-track-of-a-problem.md).
- **Runs** lists every run, with what happened in the one you pick. Choose **Failed**, and then a reason, to see the runs that failed for it.
- Open a problem to see its tables, what it said and what to do. Once you have fixed it, choose **Try one first**. If that table loads, choose **Run the other 29**.
- Open a run to read its log across the whole page. It opens at the error. You can search it, show only the problems, or follow it while it runs.
- **Runs → Logs** is `phlo logs` in the browser. It reads every run and service together, hides what they always write, and counts lines that say the same thing. An error is shown as unusual even if the run worked in the end.

The command to do the same in a terminal is next to each problem and run. [Run it from the page](#run-a-command-from-the-page) or copy it.

Dagster at `http://localhost:10006` shows the steps, schedules and asset checks. `phlo services ports` lists the address of everything that is running.

### Start, stop or restart a service from the browser

**Lakehouse**, **Services** shows what each service does, how long it has been up, how much memory it uses, its log, and how it did over the last day. An administrator can stop, start or restart one there. Before anything happens, the page names the other services that need it.

- **Stop**: the service stays stopped until someone starts it again, or until `phlo services start` starts them all. Runs that use it fail until then. Its data stays.
- **Start**: the stopped services that it needs start with it.
- **Restart**: the service stops and starts again, mostly within a minute or two.

A service that someone stopped is shown as **Stopped**, and not as a problem. The page cannot stop what Observatory itself needs, such as its API and database, because nobody could start those again from there. `uv run phlo services stop --service postgres` in a terminal can.

A small helper on the computer that runs the services does the work. `uv run phlo services start` starts it.

```bash
uv run phlo helper status
```

This says whether the helper is running, what the pages asked for lately and how it went. To do without the helper, set `helper: false` in `phlo.yaml`. The page then shows you the command instead.

### See whether the computer runs short

**Lakehouse**, **System health** shows how much memory, processor and disk the lakehouse's computer has left. Pick a line to see the last day and which services use the most. The same helper reads the numbers, on every stack.

The menu shows a mark beside **System health** when little is left:

| | Getting short | As good as full |
| --- | --- | --- |
| Memory | Less than a tenth is left, and less than 4 GB | Less than 3% is left, and less than 1 GB |
| Disk | Less than a tenth is left, and less than 50 GB | Less than 3% is left, and less than 10 GB |

A processor that is busy for half an hour gets a mark on the page only. It makes loads slower, and does not stop them.

**On a Mac, Docker runs in a virtual machine** with memory and a disk of its own. It can be full while the Mac has plenty, so the page then shows two machines: the lakehouse's computer and the containers' machine. If the second one runs short, give it more in the settings of Docker Desktop, or with Colima:

```bash
colima stop
colima start --memory 12 --disk 100
```

A number that phlo cannot read says "Not known". To hear about it without looking, [turn alerts on](send-alerts.md).

### Run a command from the page

Where a page of Observatory shows a command, an administrator can press the **Run it** button beside it. The helper runs the command in the project's folder on the lakehouse's computer, and the page shows what it says. If the answer names another command, that one has the same button.

- A command that only reads runs at once. One that changes, sends or deletes something says so first, and waits for you to choose **Run it**.
- The command goes on if you close the page. `uv run phlo helper status` lists it.
- Terminals can stay off for this. The page cannot run a command of your own, only those that phlo shows.

These hand out a password or a shell, so they have the button only while nobody at another computer can open Observatory:

- `phlo secrets get` and `phlo connect --show-secrets`
- `phlo settings set terminal.enabled=true`

phlo checks that every service listens only to its own computer, and that you opened Observatory there at an address like `localhost`. Otherwise you copy the command and run it at that computer. A password is not kept in the log of what ran.

`phlo helper start` has the button too in a project without containers. In other projects Observatory runs in a container, and cannot start a program outside it.

### Open a terminal in the browser

Observatory can give administrators a terminal on the computer that runs phlo, under **Build**, **Terminal**. It is off until you turn it on. If only that computer can open Observatory, press **Run it** on the Terminal page. Otherwise, run this in the project's folder there:

```bash
uv run phlo settings set terminal.enabled=true
```

A terminal is a real shell of the person who started phlo, and it can do everything that person can. That is why a page that others can open cannot turn it on. Any administrator can turn it off again, under **Settings**.

**Warning:** in a project without sign-in, everyone who can open Observatory gets this shell. [Turn on sign-in](secure-the-stack.md#sign-in-for-the-web-pages), or turn terminals off, before other machines can reach it.

- It opens in the project's folder with the project's Python environment active, so `phlo` and `python` work as they are, without `uv run`. Your own shell settings still count. This is for bash, zsh, fish and sh.
- **Keep it below other pages** keeps the terminal in sight while you go through Observatory. Commands on other pages then have a button that types them for you. You press Enter.
- What runs in a terminal goes on when you close the page, and is there when you come back. After half an hour without you, it ends.
- You see only your own terminals. The audit log says who opened one and when, not what they typed.

It needs macOS or Linux, and the helper.

## See failed loads behind the bell

In [Observatory](set-up-observatory-locally.md), the bell at the top of the menu shows a red dot when a load has failed and you have not read about it. Click the bell to see the list. **See what to check** opens a page that shows the cause and the tables held up by it, with a button to run them again.

- Each reason for failure has one entry. If a source is down and stops 40 tables, you still see only one.
- **For you** shows failed loads for the tables you own and the tables nobody owns. If you own no tables, it shows every failed load. If you have chosen domains on **Home**, it shows failed loads for the tables in those domains, and for your own tables.
- After you mark an entry as read, it stays read while the load keeps failing for the same reason. It becomes unread again if the load works and then fails again, or after about a week of failing.
- When the tables load again, the entry tells you so, and the red dot goes away by itself unless something else is unread.

The list covers the last 7 days. [Turn alerts on](send-alerts.md#in-observatory) to also see broken checks, unusual loads, missing files, failed backups and services that are down in this list, or to hear about them outside Observatory.

## Common problems

| You see | Do this |
| --- | --- |
| A service is `unhealthy` or keeps restarting | `phlo logs --all <service> --lines 50`, then `phlo services restart --service <service>`. |
| A partition is refused | Use `--partition YYYY-MM-DD`, with a date the asset covers. Leave it out for an asset that has no partitions. |
| Validation failed | `phlo why` names the column and the rule. Fix the data or [the rule](add-quality-checks.md). |
| `Catalog ... not found` in a query on a lake | Name the catalogue: `iceberg.raw.events`, not `raw.events`. |
| A schedule, or Dagster's own page, still uses the old code | `phlo services restart --service dagster-code`. `phlo run` always uses the new code. |
| A new asset does not appear | `phlo doctor`, then `phlo logs --all dagster-code --lines 50` for an import error. |

## Related

- [Pages of Observatory](../reference/observatory-pages.md).
- [Recover a failed run](recover-a-failed-run.md).
- [Send alerts](send-alerts.md) to hear about a failure without looking.
- [Test a project](test-a-project.md) for repeatable pipeline checks.
- [Add quality checks](add-quality-checks.md) for validation failures.
- [Evidence, audit, and compliance](../concepts/evidence-audit-and-compliance.md) for run records and evidence packs.
- [Add observability](add-observability.md) for telemetry, logs, metrics, and alerts.
