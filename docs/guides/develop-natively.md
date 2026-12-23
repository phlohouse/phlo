# Run Dagster on your own machine

Phlo normally runs Dagster in a container. When you are changing code a lot, `phlo dev` can run it directly on your machine instead, so you do not have to restart a container after each change. The other services still run in containers.

## Before you start

You need a Phlo project in which `phlo services start` works.

## 1. Start the other services

```bash
uv run phlo services start
```

This also starts Dagster in its container, on port 10006. Stop that one, so that yours can use the port:

```bash
uv run phlo services stop --service dagster
```

## 2. Start Dagster

Run this from your project's folder and leave it running:

```bash
uv run phlo dev --port 10006
```

Open `http://localhost:10006`. You should see your assets. If your code is not in `workflows/`, add `--workflows-path` with its folder.

## 3. Load something

Select an asset in Dagster and choose **Materialize**.

## Good to know

- Runs you start this way are kept in `.phlo/state/dagster/`. The Dagster in the container has its own history and does not show them. To keep them in another folder, set `DAGSTER_HOME`.
- You can also run the API, Observatory and SeaweedFS without containers: `uv run phlo services start --native`. Observatory needs `uv add "phlo-observatory[native]"` for this. Trino and most other services always need containers.
- If the command says that `pyproject.toml` is not found, you are not in your project's folder.

## Related

- [How Phlo works](../concepts/how-phlo-works.md)
- [Run in production](run-in-production.md)
- [Configuration](../reference/configuration.md)
