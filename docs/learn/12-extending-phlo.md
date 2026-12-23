# Extending Phlo

At some point you need something Phlo does not have: a system it cannot read, a tool your company uses. This page helps you choose the simplest way to add it.

## First, look whether it exists

Phlo is made of packages. Many are not in a new project because not everyone needs them. [Packages](../reference/packages.md) lists them all. To add one:

![Your workflows stay the same. For each job, such as storing tables or running queries, one package does it by default and others can take its place.](../images/swap-a-part.svg)

```bash
uv add phlo-clickhouse
uv run phlo services init
uv run phlo services start
```

See what you have now:

```bash
uv run phlo plugin list
```

## Then, try ordinary Python

Many people think they need a plugin when they need a function. If Python can fetch it, so can an asset: your function may use any package you add with `uv add`.

Code that several assets share can go in a file of its own, for example `workflows/shared/shop_api.py`. Import it where you need it.

## Write a plugin when others need it too

A plugin is a Python package that Phlo finds by itself once it is installed. Write one when:

- several projects need the same thing
- you want to start another container together with the others
- you want to add a `phlo` command
- something should happen each time a run starts, ends or fails

## Try it

Phlo can create an empty plugin. This makes one that adds a service:

```bash
uv run phlo plugin create mydb --type service --path plugins/mydb
uv add --editable plugins/mydb
uv run phlo plugin list --type service
```

`mydb` is now in the list. It does nothing useful yet. `--editable` means that your changes take effect without installing it again.

To remove it:

```bash
uv remove mydb
rm -r plugins/mydb
```

[Write a plugin](../guides/write-a-plugin.md) turns this into a real one.

## How Phlo finds it

In the plugin's `pyproject.toml` there is a section like this:

```toml
[project.entry-points."phlo.plugins.services"]
mydb = "phlo_mydb.plugin:MydbPlugin"
```

This is a standard feature of Python packages, called an entry point. It says: I have a service, and this is the class for it. When Phlo starts, it asks Python for all entry points with names it knows. If a plugin does not show up in the list, look here first.

## You have finished the series

You have loaded data, stored it, transformed it, checked it, changed it, watched it and repaired it. Next, use your own data: [Connect your first API](../guides/connect-your-first-api.md), or [load files](../guides/load-files.md) that you already have.
