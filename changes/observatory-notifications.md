### Added
- phlo-observatory: alerts can show in Observatory itself. "Here in Observatory" is the first choice
  when you turn alerts on, and needs no address. Broken checks, loads of an unusual size, missing
  files, failed backups and services that are down then show behind the bell, beside failed loads.
- phlo-observatory: get a notification of your browser when something new comes in, while Observatory
  is open in a tab. It is off until you tick it.
- phlo-observatory: Settings, Alerts says where alerts go, and lets you add, test or stop a place.
- phlo-alerting: `observatory` is a place for `alerts` in `phlo.yaml`, alone or beside addresses.
  `phlo alerts on --observatory` adds it, and `phlo alerts off` takes `--observatory` or `--address`
  to stop one of the two.
- phlo-api: `/api/v1/notifications` has items of the type `alert`, and `/api/v1/alerts` says whether
  alerts show in Observatory (`observatory`) and whether they go elsewhere (`away`).

### Changed
- phlo: turning alerts on in Observatory, or choosing which events to hear about, no longer restarts
  the services that run loads. A new address still does.
- phlo-dagster, phlo-dbos: the watcher reads `alerts` in `phlo.yaml` each minute, so it no longer has
  to be registered by a restart.
