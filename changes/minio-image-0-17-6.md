### Security
- minio: image `0.17.6` moves `klauspost/compress` to v1.20.2
  (CVE-2026-116591) and `go-openapi/swag/yamlutils` to v0.27.1
  (CVE-2026-85280), and rebuilds on an Alpine base with busybox 1.37.0-r32
  and OpenSSL 3.5.10 (CVE-2026-140044, CVE-2026-107494, CVE-2026-124709)
