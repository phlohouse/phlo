# Use Phlo with coding agents

This page sets up a coding agent, such as Claude Code, Cursor or Codex, to work on a Phlo project. The agent gets two things: documentation it can read as plain text, and, if you want it, an MCP server that reads your running lakehouse and can ask you to approve changes.

## Give the agent the docs

| What | Where |
| --- | --- |
| Index of every page, with a summary each | `https://phlohouse.com/llms.txt` |
| Every page in one file | `https://phlohouse.com/llms-full.txt` |
| One page as Markdown | add `.md` to the page URL |
| Agent skill that points at all of the above | `https://phlohouse.com/skill.md` |

`phlo init` writes an `AGENTS.md` in your project that already points agents at these. To install the skill for Claude Code in one project:

```bash
mkdir -p .claude/skills/phlo
curl -fsSL https://phlohouse.com/skill.md -o .claude/skills/phlo/SKILL.md
```

## Let the agent ask the CLI

The CLI describes itself, so an agent does not have to guess flags. Only the commands of your installed packages appear:

```bash
uv run phlo commands --json
uv run phlo doctor --json
uv run phlo materialize dlt_events --partition 2025-01-15 --dry-run
```

`--json` prints one machine-readable result, and `--dry-run` previews a command without running it. The [CLI reference](../reference/cli.md) lists which commands support each, and [Use Phlo in scripts](../guides/use-phlo-in-scripts.md) says what the result holds.

## Let the agent query the data

`phlo query` runs one read-only `SELECT` on the project's lakehouse, on every stack. An agent can look at the data before it writes a model, and check the result afterwards:

```bash
uv run phlo query --tables
uv run phlo query "SELECT * FROM raw.events LIMIT 5" --json
```

It uses the same path as Observatory's Query page, so access policies and masking apply, and anything that would change data is refused. It returns 100 rows unless you set `--limit`.

If you define [metrics](../guides/define-metrics.md), the agent can use them instead of working out its own version of revenue:

```bash
uv run phlo semantic list
uv run phlo query "SELECT region, revenue FROM semantic.metrics"
```

## Connect the MCP server

`phlo-mcp` gives an agent tools to read assets, runs, quality results, lineage, logs and service health from your running stack, to find out why a run failed, to list and compute your metrics, and to query tables. It talks to `phlo-api`, which a pond and a lake run on port 4000. On a puddle, add it first with `uv run phlo services add phlo-api`.

Add it to the project, then write the client configuration:

```bash
uv run phlo services add mcp
uv run phlo mcp install claude-code
```

The client names are `claude-code`, `cursor`, `vscode` and `amp`. Add `--dry-run` to see the configuration without writing it. The command adds phlo to the client's configuration in your home directory and keeps your other settings. If a settings file has comments, the command leaves it as it is and prints the lines for you to add. For `vscode` the file is `~/.copilot/mcp-config.json`, which the agents in VS Code share, and the server it starts belongs to the project where you ran the command.

Check what the agent will see:

```bash
uv run phlo mcp tools
```

The agent can look at everything that you can see. It can also ask to do anything that you can do in Observatory or with the `phlo` command, such as loading a table, changing a model or merging a branch. Unless you let an action run at once, it waits in Observatory until you approve it, under **Agent requests**. [Let an agent work](../guides/let-agents-ask.md) shows how both work.

To give the agent only the tools that read:

```bash
uv run phlo mcp install claude-code --read-only
```

If your project has sign-in, the server needs an API token. See the [`phlo-mcp` README](../../packages/phlo-mcp/README.md) for every tool and its scope.

## What to tell the agent

Ask for the outcome and let it read the docs, for example:

> Read https://phlohouse.com/llms.txt, then add an ingestion asset for this API with a Pandera schema, and prove it with a dry run.

> Which region had the most revenue last month? Use the project's metrics.

> The last run of `dlt_events` failed. Use `phlo why dlt_events` and fix the cause.
