### Added
- phlo-api, phlo-observatory: the chat of Ask phlo can offer everything that a person can do, also as
  a plan of several steps that is approved once. Its offers are agent requests, which also wait
  under **Agent requests** and follow what the project lets agents do.
- phlo-observatory: say no to an offer of the chat with **Dismiss**. With a reason, the chat offers
  something else.

### Changed
- phlo-api: `POST /api/v1/assistant/asks/{ask_id}/offers/{number}/dismiss` takes the place of
  `.../undo`. A file that the chat changed is put back with the undo of its request.
- phlo-api: `POST /api/v1/action-requests` takes `check: true` to look at a request without keeping it.

### Fixed
- phlo-api: a request for an empty command is refused when it is made, and not when it is approved.
