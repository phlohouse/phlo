### Fixed
- phlo-pandera: `phlo schema inspect` shows which columns may be empty, their rules and descriptions, and with `--iceberg`
  the types that Phlo creates
- phlo-pandera: `phlo schema diff` sees a column that starts or stops taking empty values, and says why it cannot read a schema
- phlo-pandera: `phlo schema generate --update` imports the types that the new columns need
- phlo: `phlo migrate schema` uses the schema class named after the table when several could match
- phlo: `phlo contracts snapshot` accepts a field without `nullable`, as its help says
- phlo: `phlo governance check --module` with a module that does not exist gives an error, not a traceback
