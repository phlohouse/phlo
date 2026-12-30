# phlo-observatory-example

This package demonstrates a Observatory extension with a route, a
navigation item, a slot, a settings panel, and a bundled JavaScript
asset. phlo discovers the extension through the
`phlo.plugins.observatory` entry point when the package is installed.

## Install the extension

Install the package in the phlo environment so plugin discovery can read its
manifest:

```sh
uv add phlo-observatory-example
```

After a restart, Observatory has **Example** under **Data**, a line on the page
of each table, and a panel in **Settings**. [Observatory pages](../../docs/reference/plugin-api.md#observatory-pages)
says how it works.

To develop against this repository, install the package in editable mode from
the repository root:

```sh
uv pip install --python .venv/bin/python -e packages/phlo-observatory-example
```

## Verify the package

From the repository root, run its smoke tests:

```sh
uv run --locked pytest packages/phlo-observatory-example/tests/test_smoke.py
```

The tests check the extension manifest and confirm that the packaged
`example.js` asset is present.
