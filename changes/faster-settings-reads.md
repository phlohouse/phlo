### Changed
- phlo: settings read the process environment and `.phlo` dotenv files once per change instead of on every construction, so API requests, definitions loads and CLI commands stop re-parsing unchanged inputs (Observatory API requests 2-4.5x faster); values still follow any environment or file change at once
