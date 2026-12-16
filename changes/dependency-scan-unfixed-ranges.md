### Fixed
- security: the daily dependency scan no longer blocks on an advisory whose
  only fix is a git commit or an older release line (orjson PYSEC-2026-4406
  has no fixed release for 3.10.6 to 3.13.0); it is reported as a notice until
  a fixed release exists for the locked version
- ci: Renovate updates npm lockfiles with npm 11, as the Observatory image
  build does; npm 12 refused the Tailwind WebAssembly package's bundled
  dependencies, so the weekly update PR carried stale lockfiles

### Security
- observatory, github-writer: semver 6.3.2 and 7.8.6 (GHSA-rfgr-cjwv-66j6,
  ReDoS in range parsing)
