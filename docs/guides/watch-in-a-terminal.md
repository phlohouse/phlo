# Watch your lakehouse in a terminal

`phlo monitor` shows what is running and what needs you, on one screen that keeps itself up to date. It works over SSH, so you can use it on a server that has no browser.

## Open it

In the project's folder:

```bash
uv run phlo monitor
```

Press `q` to leave. Nothing stops when you do.

The first tab is an overview:

```text
1 Overview  2 Runs 9  3 Assets 11
4 Pipelines 1  5 Services 4

RUNNING NOW
  Nothing is running.

NEEDS ATTENTION  1
✗ dlt_payments  failed 23s ago
    FileNotFoundError: No such file: ...

SERVICES  4 of 4 up
● dbos-worker ● observatory
● phlo-api ● postgres
```

Below that are the last runs. At the top are the processor, memory, network and disk that the services use, and how many runs there were in the last 24 hours.

## The five tabs

| Tab | What it lists |
| --- | --- |
| `1` Overview | What runs now, and what needs someone |
| `2` Runs | Each run. Below the list: its steps, and why it failed |
| `3` Assets | Each load and model: when it was written, how many rows it has and what it reads |
| `4` Pipelines | Each job, its schedule and its last runs |
| `5` Services | Each service: whether it is up, what it uses, and its output |

## The keys

| Key | What it does |
| --- | --- |
| `1` to `5`, or `Tab` | Go to a tab |
| `↑` `↓` | Pick a line |
| `Enter` | Open it: the steps of a run, the output of a service |
| `/` | Show only the lines with a word in them. `Esc` shows all again |
| `r` | Do it again: retry a run, load an asset, start a pipeline, restart a service |
| `c` | Stop a run |
| `p` | Pause a schedule, or resume it |
| `?` | Show the keys |

Before `r`, `c` and `p` do anything, the screen says what will happen and waits for `y`.

## What it needs

- **Runs** come from the project's folder, so they always show.
- **Assets and pipelines**, and the keys that start or stop something there, need `phlo-api`. A pond and a lake run it. On a puddle, add it with `uv run phlo services add phlo-api`, or [add Observatory](run-a-puddle-or-pond.md#add-observatory-to-a-puddle), which brings it.

When something cannot be read, the screen says what, and the command that starts it. The other tabs keep working.

If your project has several environments, choose one with `--env`:

```bash
uv run phlo monitor --env staging
```

`phlo monitor` needs a real terminal. In a script, use `uv run phlo logs --runs --json` and `uv run phlo services status --json`. See [Use Phlo in scripts](use-phlo-in-scripts.md).

## Related

- [Monitor and debug](monitor-and-debug.md) to find out why something failed
- [Send alerts](send-alerts.md) to hear about it without looking
