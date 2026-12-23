# Change generated files

Phlo writes the settings files of its services into `.phlo/`, for example `trino/config.properties` and `dagster/dagster.yaml`. If you edit one there, the next `phlo services init` replaces it. To make a change that lasts, keep your version in the project and name it in `phlo.yaml`.

Look for a setting first. [Configuration](configuration.md) and [Trino limits](trino-settings.md) cover the common changes, and a setting keeps working when you upgrade.

## Change part of a file

This works for YAML and JSON. Put only the parts you want to change in a file of your own. Here, Dagster runs one job at a time for a tag, and checks more sensors at once:

```yaml
# config/dagster-instance.yaml
run_coordinator:
  config:
    tag_concurrency_limits:
      - key: workflow
        value: library_catalogue
        limit: 1
sensors:
  num_workers: 8
```

Then point to it in `phlo.yaml`. The key is the generated file, counted from `.phlo/`. `source` is your file, counted from the project's folder:

```yaml
infrastructure:
  services:
    dagster:
      files:
        dagster/dagster.yaml:
          source: config/dagster-instance.yaml
```

Run `uv run phlo services init`, then `uv run phlo services restart`.

Phlo puts the two files together like this:

| In your file | Result |
| --- | --- |
| A group of keys | Joined with the original group. Keys you leave out keep their value. |
| A single value | Replaces the original value. |
| A list | Replaces the whole original list. |
| A group that holds only `$replace` | Replaces the whole original group. |

Use `$replace` when the original's other keys must go. This swaps Phlo's run queue for Dagster's own:

```yaml
run_coordinator:
  $replace:
    module: dagster
    class: QueuedRunCoordinator
    config:
      max_concurrent_runs: 2
```

Doing so removes the record that Phlo's own queue keeps of each run.

## Replace a whole file

Files that are not YAML or JSON cannot be joined. Give the complete file, and say `mode: replace`:

```yaml
infrastructure:
  services:
    trino:
      files:
        trino/jvm.config:
          source: config/jvm.config
          mode: replace
```

Copy the generated file from `.phlo/` first and change the copy, so that you do not lose a line the service needs. Phlo does not check the contents of such a file, so try it before you use it in production.

If you replace `trino/config.properties`, the [limits](trino-settings.md) you set in `phlo.yaml` no longer apply. Phlo warns you.

## What you can change

| Key | Default | Meaning |
| --- | --- | --- |
| `source` | required | Your file. It must be inside the project. |
| `mode` | `merge` | `merge` joins YAML or JSON. `replace` uses your file as it is. |

You can change any file that a package says it generates: the `files` list in its `service.yaml`. You cannot add new files or replace a whole folder.

The older place for this, `services.<name>.files`, still works. If you use both, `infrastructure.services` wins.

## Passwords

Do not write a password in your file, because it goes into Git. Let the service read it from its environment:

| Service | How to write it |
| --- | --- |
| Dagster | `{env: POSTGRES_PASSWORD}` |
| Trino | `${ENV:TRINO_TOKEN}` |
| Alloy | `sys.env("ALLOY_TOKEN")` |

Phlo copies these as they are. The container must have the variable: set it in `services.<name>.environment`.

## If something is wrong

- **`phlo services init` stops.** It names the file and, where it can, the key. Your generated files have not changed. Phlo checks that your file can be read and joined, and for Dagster also that the settings exist.
- **You edited a file in `.phlo/` and it was replaced.** Phlo says which lines you had changed and which setting controls them. Your copy is in `.phlo/replaced-edits/<time>/`.

A package that adds a service can check these files itself: see [Plugin API](plugin-api.md#services).
