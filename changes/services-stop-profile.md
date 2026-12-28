### Fixed
- phlo: `phlo services stop --profile`: a misspelt or empty profile is refused. It stopped every service, and with `--volumes` deleted all data
- phlo: `phlo services list`: a running service that publishes a range of ports no longer stops the command
