### Fixed
- phlo: sign-in works with services that leave the optional `alg` out of their signing keys, such as Microsoft Entra; phlo refused to start with them
- phlo: `groups: admin` of a static user or service token is one group, not one for each letter, and an empty `groups:` no longer fails every request
- phlo: a token signed with a shared secret no longer counts before its `nbf` time
- phlo: the startup check of regulated mode names the services that it blocks
- phlo: the event recorder closes the engine's event stream, and does not start a new one after it was told to stop
- phlo-api: the context of an operation (`GET /api/v1/operations/{operation_id}/agent-context`) holds the log lines of its run; its `logs` were always empty
