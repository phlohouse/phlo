### Fixed
- phlo-observatory: an exported file has a page of its own kind. It says where the file goes, when
  it was last sent, when it goes next and which table it is made from, in place of rows, columns,
  checks and an owner that a file does not have. Tables lists exported files apart, and the map,
  Home, Runs and search no longer call them tables
- phlo-observatory: the Data tab of something that names no table in the lakehouse says so, in
  place of an error with a button that could not help
- phlo-api: `/api/v1/assets` says what an export writes, where it goes and whether it arrived, and
  the counts of tables no longer include exported files
- phlo: when a write-audit-publish run is published, an exported file whose destination is no longer
  in `phlo.yaml` counts as a failed delivery, and no longer stops the other files of that run
