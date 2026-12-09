### Fixed
- phlo: `phlo upgrade plan` no longer treats every generated service file of a pre-0.19.0 project as an operator edit; the installed release renders its files again, and the review compares against that
- phlo: a file rewritten by a step the upgrade plan names (such as `phlo minio migrate-image`, run with the target release) still matches the generated file it came from
- phlo: backup and restore leave tool caches (`.cache` directories) out, so a root-owned cache left by a 0.18 Dagster container no longer makes `phlo upgrade rollback` fail
