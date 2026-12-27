### Added
- phlo: an extra last chapter of the course keeps the shop's tables in Cloudflare R2 and
  MotherDuck, and queries them in a web browser
- phlo: `phlo try discard --all` deletes every try, which a move to MotherDuck needs

### Fixed
- phlo: after a command in a terminal changed the project's settings, Observatory's Storage
  page showed for a moment where the tables were before
- phlo-api: the Query page said that queries cannot run when the first answer took longer than
  4 seconds, as it can with a catalogue in MotherDuck
