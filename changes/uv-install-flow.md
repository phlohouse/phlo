### Changed
- phlo: the docs install and run phlo with `uvx`, `uv add` and `uv run`, so no virtual environment has to be activated and `uv sync` no longer removes a package added by hand

### Fixed
- phlo: hints from `phlo init`, `phlo workflow check` and `phlo plugin create` suggest `uv add` or `uvx` instead of `pip install`, which `uv sync` undoes
- phlo: the plugin guide passed an existing folder to `phlo plugin create --path`, which the command refuses
