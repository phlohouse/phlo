### Fixed
- phlo-duckdb: a query or a change on the Query page that runs out of time, or is cancelled, always stops; before, the stop was lost when it came between two statements, and the change could still be made later
