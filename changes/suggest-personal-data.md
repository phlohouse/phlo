### Added
- phlo: find columns that look like personal data, by their names and some of
  their values, and get the SQL that hides each: `SHOW PERSONAL DATA` and
  `phlo authz personal-data`. Nothing is hidden until someone runs it
- phlo: say that a column is not personal data with `ALTER TABLE ... ALTER
  COLUMN ... SET NOT PERSONAL DATA`, or in `not_personal_data` beside the
  table's rules
- phlo-api: `GET /api/v1/admin/personal-data` and
  `POST /api/v1/admin/personal-data/looks`
- phlo-observatory: the page Personal data, and suggestions on the tab "Who can
  see it" of each table

### Fixed
- phlo-api: a table that someone makes, drops or renames with SQL counts right
  away where Observatory lists columns, and not after up to ten minutes
