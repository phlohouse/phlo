### Fixed
- phlo: the helper on the host no longer follows a link that stands in for its folder of requests, and leaves other files alone
- phlo: `phlo helper stop` and `phlo services stop` let the helper finish its work on Windows too
- phlo-alerting: `phlo alerts on` and `off` leave a stopped stack without containers stopped, and keep `alerts:` settings with their own `events:`
- phlo-api: the services of a stack without containers show their state when the project's name has capitals or spaces, or is left out
