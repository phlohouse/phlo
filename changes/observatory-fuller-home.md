### Added
- Observatory: Home shows the last 24 hours when you pick them, or when nothing
  needs anyone: the project's first metrics by day, what was loaded with its rows
  and checks, and the latest runs. A load with far fewer or far more rows than
  usual comes first.
- Observatory: Home suggests turning on alerts, making a first backup and
  describing tables, while a project lacks them. Alerts can be turned on from there.
- phlo-api: `GET /api/v1/semantic/by-day` gives the project's first metrics for each
  of the last 28 days. The answer is kept until a table behind them is loaded again.
- phlo-api: each load of a table says how many of its checks passed and failed, and
  tables can be listed by whether someone described them.

### Fixed
- Observatory: the link in Settings that says where alerts go opened Services, which
  has no such choice. It opens Home.
