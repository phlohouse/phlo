### Changed
- phlo: `phlo packages` lists, searches, inspects, installs and updates packages. These commands were under `phlo plugin`, which now has only `create` and `check`, for people who write a package.
- phlo: `phlo wap approve` and `phlo wap reject` take `--copy`, which was `--candidate`. `phlo wap settle` takes `--live` or `--not-live`, which were `--published` and `--not-published`.
- phlo: commands, Observatory and the docs use one word for each thing. Data and code are put live, a checked run writes to a private copy, and a lakehouse is the whole running system. The glossary has the list.
- docs: phlo is written in lowercase everywhere.
