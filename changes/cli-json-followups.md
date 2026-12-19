### Fixed
- phlo: `services remove --json` reports `stopped` from what happened and warns when the service could not be stopped, instead of always saying it stopped
- phlo: `test --json` keeps pytest's stderr in the result, and its last line is the error when pytest fails
- phlo: `authz verify --json` names the drifted backends in `errors`
