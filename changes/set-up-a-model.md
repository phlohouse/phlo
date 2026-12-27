### Added
- phlo: `phlo assistant use here` sets up Ask phlo with a model on your own computer. It finds the Ollama that you have or runs its own, downloads the model that suits your query engine, makes it read enough at a time, asks it something and only then fills in the settings. `phlo assistant use openai` and `phlo assistant chat openai` (or `anthropic`) do the same with a company's model, and `phlo assistant show` and `off` show it and turn it off
- phlo-observatory: one guided setup for Ask phlo, from choosing a model to the open chat. Home, search, Settings and Passwords and keys lead to it. You paste a key once and choose from the models that it opens
- phlo-core-plugins: Ollama as a service, for `phlo assistant use here`
- phlo: a package can add a `model_server`, and a service can say `dev.not_in_containers_on` to stay a process on a Mac

### Changed
- phlo-observatory: the Ask phlo button shows whenever Ask phlo is on. Without a model for the chat it says what is missing and sets one up
- phlo-observatory: "Ask a question" on Home is now "Write a query", because it opens Query

### Fixed
- phlo: the chat works with OpenAI's newest models, which refuse to look things up over chat completions. phlo now uses OpenAI's Responses API
- phlo: `phlo services remove` stops a service that runs as a process beside containers
- phlo-observatory: Settings no longer says "No setting like that" while it is still reading the settings
