### Added
- phlo: `-h` works everywhere `--help` does, and `phlo help [COMMAND...]` prints the same help
- phlo: root help groups commands by job and never cuts a summary short with `...`

### Changed
- phlo: `phlo services stop --volumes` now shows what it deletes and asks first; scripts pass `--yes`. With `--service` it is refused, because Compose only deletes volumes for the whole project (use `phlo services reset --service`); with `--profile` it says that the default services and all of the project's volumes go too
- phlo: a run without a terminal, with `--non-interactive` or `--json`, or in CI (`CI` set) never prompts; a missing value or confirmation fails with exit code 2 and names the option to pass (`secrets set`, `secrets rotate` with or without `--json`, `authz identity assign`, `services reset`, `migrate schema apply`, `workflow create`)
- phlo: cancelling (Ctrl+C, or No at a confirmation, including `services reset` and `migrate schema apply`) prints `Cancelled.` and exits 130 instead of `Aborted!` and 1
- phlo: a command group run without a subcommand, including with only options such as `phlo --json services`, shows its help and exits 0, like `phlo services` always did

### Fixed
- phlo: running any phlo command, even `--help` or `--version`, outside a project no longer creates `.phlo/logs` in the current folder; inside a project the log file is created on the first record
- phlo: `phlo authz identity <command> --help` works without `--api-url`
- phlo: help examples keep one command per line, and Markdown code fences no longer show in help
- phlo: commands that need the settings store say to start the stack instead of printing a traceback (`phlo trino` outside a running stack)
