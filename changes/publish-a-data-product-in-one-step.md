### Added
- phlo: publish a table, or a data product with all of its tables, in one step with `phlo products publish`. It shows what each table has and lacks, and publishes none when one lacks something. `--dry-run` only shows it
- phlo-api: add routes that say what a data product still needs and that publish it in one step. Flo and other agents can ask for it, and a person approves
- phlo-observatory: publish a data product from its page

### Changed
- phlo: with `changes.review: required`, a second person has to approve a table before it is published
- phlo-api: keep data products under the project's name, so that the command line finds them too
