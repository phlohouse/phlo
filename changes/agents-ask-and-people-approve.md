### Added
- phlo-api: one list of every action that a person can do in Observatory or with the phlo command, at `/api/v1/actions`, which a program can search and read
- phlo-api: programs ask for an action, or for several in order, at `/api/v1/action-requests`; a person approves or rejects it, and phlo does it with that person's permissions
- phlo-observatory: Agent requests shows what waits for a person, with what changes, Approve, Reject and Undo, and has what each agent may do without a person
- phlo: `phlo agents list` and `phlo agents set`, and `agents.actions` in `phlo.yaml`, say which actions run at once, wait for a person or never happen
- phlo-mcp: `find_actions`, `describe_action`, `read_with_action`, `do_action`, `do_plan`, `get_request` and `list_requests` cover all of that list
- phlo-mcp: `--read-only` and `PHLO_MCP_READ_ONLY` leave out the tools that ask for changes

### Removed
- phlo-mcp: `--enable-write-tools`, `PHLO_MCP_ENABLE_WRITE_TOOLS` and the tools that changed things without a person, such as `materialize_asset`; use `do_action`
