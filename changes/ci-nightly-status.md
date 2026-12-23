### Fixed
- ci: Nightly no longer fails when GitHub has no macOS runner for it; the check for this broke when the run got more jobs
- ci: an image upload that the registry loses is tried once more
- ci: `make check-quick` also runs the commit hooks, such as the spelling check, on the changed files
