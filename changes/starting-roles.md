### Added
- phlo: viewers, analysts, developers and operators start with rules that let them do their work; run `phlo services init --force` in an existing project (ADR 0154)
### Changed
- phlo-api: with the project's rules in force, a person's roles count for every scope but `admin`, and a token that names a scope can do no more than it says
### Fixed
- phlo: `phlo authz plan`, `sync` and `verify` accept the rules that phlo writes
- phlo: a check that passed no longer shows as an error in a run's log
- phlo-api: requests no longer fail now and then while the API reads the project's workflows again
- phlo-api: a project that moved off containers no longer lists the ones it had
- phlo-observatory: pages for administrators say so to everyone else, and no longer show an error
