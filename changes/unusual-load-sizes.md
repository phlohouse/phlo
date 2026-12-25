### Added
- phlo: alerts tell you when a load has far more or fewer rows than the table
  usually gets (`load_unusual`). phlo learns the usual size by itself, so there
  are no limits to set. `alerts.ignore_unusual_loads` leaves tables out

### Changed
- phlo-observatory: Home and the table pages mark the same unusual loads as the
  alerts do. They compare with the loads of the last 100 days, by weekday and
  hour, instead of with those of the last week

### Fixed
- phlo-api: a table with a dot in its name shows the rows, checks and result of
  each of its loads
