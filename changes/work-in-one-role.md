### Added
- phlo-observatory, phlo-api: work in one of your roles with `USE ROLE sales` on the Query page and in notebooks, or with the role pickers of Observatory and of each notebook; the API takes the role as the `X-Phlo-Role` header

### Changed
- phlo-api: the Query page and SQL cells check the rules for every table that a query reads, so a role with a rule for one schema can query that schema and sees only its tables
