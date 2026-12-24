### Added
- phlo-observatory: a Terminal page gives administrators a shell on the lakehouse's computer, and can stay below other pages
- phlo: `terminal.enabled` in phlo.yaml lets Observatory open terminals; it is off, and no page can turn it on (ADR 0153)
### Fixed
- phlo: `phlo why last-failed` and `phlo logs --run last-failed` say so when no run has failed
- phlo-observatory: a terminal opened again does not answer old questions of its programs a second time
- phlo-observatory: a terminal says when you are signed out, and goes on after you sign in again
