### Added
- observatory: you can ask the Ask phlo chat to describe all your tables and columns. It drafts them together and marks the ones to check. Change or leave out any of them, then save the rest as one change

### Changed
- phlo: a transformation provider's `plan_descriptions` now gets the descriptions for all tables at once. It returns the files to write, and the descriptions that it has no place for

### Fixed
- phlo-dbt: descriptions for many models in one YAML file are now written all at once. Before, this took minutes for a large file
- observatory: Home no longer counts a table as missing a description after someone has described it
