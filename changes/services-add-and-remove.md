### Fixed
- phlo: `phlo services add s3`, or another store outside the stack, no longer fails by starting a container that does not exist
- phlo: `phlo services remove --json` prints only JSON for a service whose package is gone, and `--check` says what would change
- phlo: `phlo services add` and `remove` no longer name running services as restarting when their containers stay as they are
- phlo: a command refused in a project that is not set up no longer makes a `.phlo` folder, which let the next command go ahead
