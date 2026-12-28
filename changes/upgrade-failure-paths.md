### Fixed
- `phlo migrate database` also works on a stopped stack: reading the schema started the database, after which phlo looked for the migration only in that one service
- `phlo upgrade apply`: when the backup fails and scheduled runs cannot be started again, the error names both
