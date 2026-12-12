### Changed
- phlo: structured log events below the configured level are dropped before redaction, timestamps and context merging run on them; most debug and info events in a process never pass the level, so API requests and CLI commands stop paying for them
