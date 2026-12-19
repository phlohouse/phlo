### Changed
- phlo: with `--json`, a failed command now writes nothing to stdout and its error document as one line on stderr, so stdout only ever holds a successful answer. Results that carry data alongside a failure (doctor, preflight, bulk checks) stay on stdout
