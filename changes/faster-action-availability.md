### Changed
- phlo-api: the Observatory action-availability page looks up the installed upload source once per request instead of once per CSV action (each lookup rediscovered every capability provider), about 2x faster on its own
- phlo-catalog-plugin: the catalogue hook ignores events it never turns into catalogue events (log records among them) before it resolves its client, so API requests and runs stop building settings for every log line
