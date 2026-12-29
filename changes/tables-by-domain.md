### Added
- phlo: work out which domain each table is about, such as Shop or Diabetes, from its group, its folder or the tables it is built from (ADR 0222)
- phlo: add `phlo assets domain` to say which domain assets are in, and show and filter domains in `phlo assets list`
- phlo-observatory: change a table's domain on its page

### Changed
- phlo-observatory: put a heading for each domain in every list of tables, and show the domain on Home, runs, jobs, the map, models, Query, search and notifications
- phlo-observatory: show a table's domain and its owner as two things, in place of one "team"
- phlo-api: answer with `domain` and filter by it where routes had `team`
