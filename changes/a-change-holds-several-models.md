### Added
- phlo: let a change hold several models. They are tried together on one private copy, put live together with each table built once, and undone together or one at a time with `phlo change undo --model` (ADR 0220)
- phlo: `phlo try run` takes several models, and `--change` tries all of a change without naming a model
- phlo-api: add routes to leave a model out of a change, put it back and delete it, and let a new model join a change that is open
- phlo-observatory: tick several suggested models and put them in one change. The ones that are not ticked are kept with it
- phlo-observatory: show a corrected line when a model names a column that does not exist and a similar one does

### Changed
- phlo-observatory: the page of a change lists its models and what each one does, shows what goes live before it does, and afterwards the time of each step and what is worth doing next

### Fixed
- phlo: stop warning that a scheduled run may use a change that is not live
- phlo: recognise DuckDB's error about a missing column as a missing column
