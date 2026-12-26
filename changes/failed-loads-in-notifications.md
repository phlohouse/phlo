### Added
- phlo-observatory: Notifications show loads that fail, one entry for each reason, with what they hold
  up and a link to what to check. A dot on the bell says that something is unread. An entry goes quiet
  once its tables load again.
- phlo-api: `/api/v1/notifications` lists failed loads of the last 7 days beside what happened to
  incidents. Each item has a `type` (`failed_load` or `incident`), `team` names the caller's teams, and
  `loads_known` is false when the runs could not be read.
