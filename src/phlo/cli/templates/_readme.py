"""The generated README's parts that describe Dagster and the local stack.

The module is private so that the API reference leaves out these blocks of
Markdown, which break the page they are shown on.
"""

from __future__ import annotations

# The README's parts about the local stack, for an orchestrator to replace.
SERVICES_README_STEPS = """2. **Generate local runtime state:**
   ```bash
   uv run phlo services init
   ```

   Commit shared Compose and service configuration files under `.phlo/`.
   Local defaults live in `.phlo/overrides/.env`; credentials live in
   `.phlo/secrets/.env`. These directories are ignored by Git. Read or
   change a credential with `phlo secrets get NAME` and `phlo secrets set
   NAME`; `phlo secrets encrypt` encrypts them so they can be committed.
   Optional `.phlo/compose.windows.yaml`, `.phlo/compose.linux.yaml`, and
   `.phlo/compose.macos.yaml` apply only on that host OS (WSL uses Linux).
   Personal Compose overrides belong in `.phlo/overrides/compose.yaml`.
   Relative bind/build paths resolve from `.phlo/`; use `../` for project files.
   See the sharing lakehouses guide for examples.

3. **Start and inspect the local stack:**
   ```bash
   uv run phlo services start
   uv run phlo services status
   ```

"""
SERVICES_README_COMMANDS = (
    "- `phlo services init` - Generate local runtime files under `.phlo/`",
    "- `phlo services start` - Start the local stack",
    "- `phlo services status` - Check generated service state",
)
DAGSTER_README_LINE = (
    "Dagster is available at http://localhost:10006 when the default stack is running."
)

# The line of the project's tree about its SQL models, for each transformation engine.
DBT_README_LINE = "│   └── transforms/dbt/ # dbt transformation models when enabled"
TRANSFORM_README_LINE = """│   └── NAME/transforms/ # SQL models of one workflow
├── transforms/        # SQL models"""
