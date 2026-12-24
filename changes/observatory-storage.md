### Added
- phlo-observatory: the Storage page shows what every table and everything else on the disk takes up, and tidies tables
- phlo: `phlo storage show` says what takes up space, and `phlo storage tidy` joins a table's small files and deletes its old versions
- phlo: a table store can say how large its tables are and join their small files (`TableSizeStore`, ADR 0152)
- phlo-iceberg, phlo-ducklake: say how large their tables are, and join small files
