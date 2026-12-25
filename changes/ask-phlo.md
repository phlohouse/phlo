### Added
- observatory: Ask phlo, a chat that looks things up in the lakehouse with the rights of the person who asks. It is off until a project chooses a language model with `assistant` in `phlo.yaml` or in Settings: one on its own computer, OpenAI's or Anthropic's
- observatory: SQL from plain words on the Query page and in notebooks, and "Fix it" for a query that failed. The query engine checks the SQL before it shows, and nothing runs by itself
- observatory: drafts of descriptions, models and metrics, and "Explain further" on a failed run. Models, metrics and fixes become changes that can be tried, reviewed and undone
- observatory: write what a table, a column or a metric is on its page. phlo keeps it in the project's files, also without a language model
- phlo: `descriptions/` says what tables and columns are, for tables that dbt does not make
- phlo: the `model_provider` capability, for packages that add another language model
- phlo-api: a record for administrators of every question to the language model, with the exact text that it was sent
