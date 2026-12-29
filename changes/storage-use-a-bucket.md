### Added
- phlo: `phlo storage use r2`, `s3` and `here` move the files of a puddle's or
  pond's tables to a bucket, or back into the project. They try the bucket and
  its keys first, and put everything back when a step fails. Observatory's
  Storage page does the same with **Move the files**
- phlo: `phlo storage show` says where the files of the tables are
- phlo-ducklake: a lakehouse on disk moves into the project's own object store with
  `phlo storage use here`

### Fixed
- phlo: a backup says when the files of a puddle's or pond's tables are in a
  bucket, and so not in the backup
- phlo: `phlo settings set` on a project without containers takes a changed
  `env:` value into the generated settings at once
