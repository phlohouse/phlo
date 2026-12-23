### Changed
- development: CI test jobs reuse compiled Python packages from `main` instead of
  compiling them in every test worker
- development: `make check-quick` also checks the Observatory frontend when it changed
- packages write YAML with the same emitter as core, so `phlo minio migrate-image`
  no longer reformats the generated Compose file
