### Fixed
- phlo-minio: `MINIO_AUTO_ENCRYPTION: "on"` now works. Phlo generates `MINIO_KMS_SECRET_KEY` (a static key in the shape MinIO reads) into the project's secrets and passes it to MinIO only while encryption is on, so new objects are stored with SSE-KMS; the security advisor reports encryption as ok only when that key exists, and `phlo secrets rotate` refuses to rotate it (#1466)

### Added
- phlo: a service can declare the shape of a generated secret with `generate: {format: "name:{base64:32}"}` on the variable; a conditional block's trigger set to `off`, `false`, `0` or `no` now counts as unset
