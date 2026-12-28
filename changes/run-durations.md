### Changed
- phlo: `phlo diff`, `phlo why` and `phlo logs` say a duration in the same words: `240ms`, `1.5s`, `1m 05s`

### Fixed
- phlo: `phlo logs`, `phlo why` and `phlo diff`: a duration just under a second or a minute reads `1.0s` or `1m 00s` instead of `1000ms` or `60.0s`
- phlo: `phlo logs`: a damaged record of what a service normally writes no longer stops the command
