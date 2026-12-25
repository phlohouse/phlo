### Added
- phlo-api, phlo-observatory: `DESCRIBE`, `SHOW TABLES`, `SHOW SCHEMAS`, `SHOW COLUMNS` and `EXPLAIN` work on the Query page, for
  the tables that you may see
- phlo-observatory: rename a saved query, or save a copy of it
- phlo-observatory: **Search or do** finds saved queries and notebooks, and says what it could not search
- phlo-observatory: the Query page keeps your SQL when you reload it, in that browser tab only and never the rows

### Changed
- phlo-api: a query may ask for up to 100,000 rows within the same 2 MB and two minutes, so **Download** gets every row of an answer
  that shows 1,000
- phlo-api: the list of earlier queries has your own SQL and says who ran each; the SQL of others stays hidden

### Fixed
- phlo-api: a change that was refused before it began no longer blocks the next one on the same table, branch or job
- phlo-api: a saved query keeps its comments and layout, and saving one that somebody else changed or deleted says so
- phlo-api: an answer with infinity, NaN or a very large number no longer fails
- phlo-observatory: a query whose record could not be kept shows its answer, and a page that lost the API stops waiting
- phlo-observatory: **Stop** in Ask phlo no longer sends the question again
- phlo-observatory: a new terminal starts empty instead of with the text of another one, and people who may not open one read why
- phlo-observatory: the notebooks, models and menu say what is wrong instead of something else, and what to do about it
