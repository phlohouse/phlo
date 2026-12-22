### Changed
- ci: the installed provider job no longer compresses the images it builds, since
  they never leave the runner
- ci: only one of the two installed provider jobs compiles MinIO next to its own
  images; the other uses the shared build cache
