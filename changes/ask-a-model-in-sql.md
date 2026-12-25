### Added
- phlo, phlo-api, phlo-observatory: `ai_classify`, `ai_filter`, `ai_extract` and `ai_complete` in
  SQL have the project's language model read each text, on the Query page, in notebooks and in
  `phlo query`. Phlo asks about each different text once and keeps the answer. A hosted model gets
  texts from rows only with `assistant.send_texts`, and `assistant.most_texts` limits one query
- phlo-dbt, phlo-transform: the same functions work in models that are saved as tables, and a run
  asks only about new texts
- phlo-transform: `phlo transform plan` says how many new texts the model would read
- phlo-dagster, phlo-airflow, phlo-dbos: runs in containers get `PHLO_ASSISTANT_KEY` and can reach a
  model on the computer that runs them

### Changed
- phlo: the providers for OpenAI, Anthropic and your own server come with phlo itself, so
  `phlo settings` has the `assistant` settings also without phlo-api

### Fixed
- phlo-clickhouse: the read-only path takes queries of up to 4 MB, as the other engines take 1 MB
  and more
