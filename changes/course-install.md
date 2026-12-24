### Changed
- phlo: phlo names the Python versions it supports (`>=3.12,<3.15`), so `uvx` picks one of them for a phlo from GitHub when the machine's own Python is newer

### Fixed
- phlo: the `uvx` commands in the docs and in the hints name a supported Python, because uv could choose 3.15 and then had to compile dependencies
- phlo: `phlo upgrade` runs the target release on the Python that phlo already runs on
- phlo: the course says when to go back to your own user on the server, and shows the output that phlo gives now
- phlo: the install guide gives a command that does move a project to the newest phlo from GitHub
