### Changed
- phlo-api: the Observatory Query page, its catalog browser, saved queries and readiness run on the selected query engine's read-only path instead of assuming Trino; engines declare catalog listing, explain and setup checks as optional capabilities
- phlo-duckdb: list, describe and explain DuckLake tables read-only for the Query page
- phlo: generated stacks assert the single API process the Query page needs whenever phlo-api runs one worker, and local development sign-in gets Query page rights with phlo-api
