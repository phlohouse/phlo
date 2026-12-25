### Fixed
- phlo, phlo-dbos: commands that only look (`phlo status`, `connect`,
  `dataset list` and `inspect`, `storage show` and `dropped`, `settings list`,
  `semantic query`, `try inspect`, `migrate schema diff`, `doctor --security`)
  no longer fail because one dbt model or workflow file does not load. They
  show the rest and name what they left out
- phlo-dbt: `phlo dbt portability` works while a model of the project does not parse
