### Added
- Observatory: choose the graphs on Home yourself. Drag metrics onto it, put them in order, and
  change the title, the days and how each one is split up. Everyone in the project sees the same ones
- phlo: keep the graphs on Observatory's Home in `observatory/home.yml`, which
  `phlo semantic validate` checks

### Changed
- Observatory: graphs that phlo picks for Home show all values of a dimension of numbers, such as
  the hours of a day, in their own order, and split up a metric that adds up in place of an average
- phlo-api: `/api/v1/home/graphs` replaces `/api/v1/semantic/by-day`
