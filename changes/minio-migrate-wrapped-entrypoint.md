### Fixed

- `phlo minio migrate-image` no longer refuses a generated stack's MinIO as a
  custom entrypoint: the secret_env wrapper around the image's own `minio`
  entrypoint is kept. Upgrading a 0.20.0 project to the MinIO 0.17.6 image
  stopped at this step.
