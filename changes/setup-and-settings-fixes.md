### Changed
- phlo: `phlo init . --force` keeps your files: your `README.md` stays, `.gitignore` gets phlo's lines too, and any other file it replaces is kept as `NAME.bak`
- phlo: a command typed in a folder below the project stops and names the project's folder, instead of answering as if the project had no settings or tables
- phlo: a name set twice in one block of `phlo.yaml` is an error; before, the last one won without a word
- phlo: `phlo config validate` finds misspelled keys under `api`, `infrastructure` and `infrastructure.network`, a container naming pattern that cannot work, and a `format_version` that needs a newer phlo, and warns about a misspelled block
- phlo: a workflow setting is no longer replaced by a shell variable that happens to have its name, such as `PATH` or `USER`; use `PHLO_SETTINGS__<NAME>`
- phlo: `phlo secrets set` keeps a new project's secrets readable until you turn encryption on

### Fixed
- phlo: a secret with `$`, ` #`, quotes or spaces is the same in phlo as in the services, and `phlo secrets set` stores it as given and keeps the file's comments
- phlo: `phlo secrets encrypt --recipient` no longer locks out this computer and the people who had access before
- phlo: two commands that change secrets at the same time no longer lose one of the changes, also with OpenBao
- phlo: a secret with several lines is refused everywhere; before, an encrypted project accepted it and could not start
- phlo: `phlo settings set` keeps the comments of a `phlo.yaml` that starts with `---`, the comment behind a changed value, letters such as é, and Windows line ends
- phlo: `PHLO_*` names in `env:` of `phlo.yaml` count for typed commands also where a setting is read from the environment only
- phlo: `env:` gives `true`, lists and mappings as JSON, and leaves out a name without a value
- phlo: `phlo init` makes a project that installs in folders called `My Shop`, `café`, `123` or like a package
- phlo: `phlo services add` turns on again what the service needs, such as postgres for pgweb after `phlo services remove postgres`
- phlo: `phlo workflow check` no longer fails on schema files and helpers beside the workflows
- phlo: a service, Docker or Podman that does not answer gives an error with what to do, and `| head` no longer ends in a traceback
- phlo: `phlo services logs`, `restart` and `stop` name a service that the project does not have
- phlo: `phlo backup schedule disable` and `phlo services boot disable` work on a computer without cron
- phlo: files that are not UTF-8 text, and a damaged record of a secret rotation, are named instead of a traceback
