# Use Phlo in scripts

Every `phlo` command can run without a person: in CI, in cron, or in a program of your own. This guide shows how to read the answer, how to see that something failed, and how to keep a command from waiting for you.

## Read the answer

Add `--json` to a command:

```bash
uv run phlo query "select count(*) as n from raw.payments" --json
```

```json
{
  "data": {
    "columns": [{"name": "n", "type": "bigint"}],
    "rows": [{"n": 136}]
  },
  "errors": [],
  "exit_code": 0,
  "next_steps": [],
  "reason_code": null,
  "schema_version": 1,
  "status": "success",
  "warnings": []
}
```

`data` here is shortened. The parts around it are the same for every command:

| Key | What it holds |
| --- | --- |
| `data` | The answer. Each command has its own. |
| `status` | `success`, `error`, or a word of the command's own, such as `planned` after a `--dry-run` |
| `errors`, `warnings` | Sentences for a person |
| `reason_code` | The kind of error, for a program |
| `next_steps` | Commands that may solve it |
| `exit_code` | The number that the command ends with |

This prints only the number of rows. It needs [jq](https://jqlang.org):

```bash
uv run phlo query "select count(*) as n from raw.payments" --json | jq '.data.rows[0].n'
```

A command without an answer of its own gives what it printed, in `data.output`. `phlo dev`, `phlo monitor` and `phlo mcp serve` refuse `--json`, because they keep running.

## See that it failed

| Exit code | Meaning |
| --- | --- |
| `0` | It worked |
| `1` | It failed |
| `2` | The command is not complete or not right: a wrong option, or a question that nobody answered |
| `130` | Somebody stopped it |

With `--json`, an error is one line on stderr, and stdout stays empty. There is one exception. A command that has something to tell although it failed, such as which of ten loads went wrong, prints that on stdout as usual. So look at the exit code first:

```bash
if ! uv run phlo materialize dlt_payments --partition 2025-03-03 --json > result.json; then
  echo "The load failed"
  uv run phlo why last-failed
fi
```

## Keep it from asking

Phlo asks nothing when it runs with `--json` or `--non-interactive`, when the variable `CI` is set, or when there is no terminal. If it needs an answer, it stops with exit code `2` and names the option that gives it.

- **To agree to something that deletes or replaces**, add `--yes`:

  ```bash
  uv run phlo services remove superset --yes
  ```

- **To give a password**, send it in. It is then not in the list of running programs:

  ```bash
  printf '%s' "$GITHUB_TOKEN" | uv run phlo secrets set GITHUB_TOKEN --stdin
  ```

Many commands have `--dry-run` or `--check`, which say what would happen and change nothing.

## Turn colours off

Add `--no-color`, or set the variable `NO_COLOR=1`.

## Find a command

```bash
uv run phlo help services add
uv run phlo commands --json
```

The first prints the help of one command. The second lists all commands of your project with their options, for a program to read.

## Related

- [Commands](../reference/cli.md)
- [Test a project](test-a-project.md#5-run-it-all-in-ci) in CI
- [Use Phlo with coding agents](../getting-started/coding-agents.md)
- [HTTP API](../reference/http-api.md), for a program on another machine
