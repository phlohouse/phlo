### Fixed
- `phlo logs`, `phlo why` and `phlo diff`: a duration just under a second or a minute reads `1.0s` or `1m 00s` instead of `1000ms` or `60.0s`
- `phlo logs`: a damaged record of what a service normally writes no longer stops the command
