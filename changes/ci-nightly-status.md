### Fixed
- ci: Nightly no longer runs on macOS, where GitHub often has no runner free, so it is no longer red with nothing broken
- ci: an image upload that the registry loses is tried once more
- ci: `make check-quick` also runs the commit hooks, such as the spelling check and a syntax check of the workflows, on the changed files,
  and looks for unexplained lint exceptions in files not yet added to git
