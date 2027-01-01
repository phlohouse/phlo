### Fixed
- phlo-iceberg: a cleanup or retention window shorter than seven days no longer deletes the files of a load that is still running, which left the table unreadable once the load committed. Files that no version of the table used are now kept for seven days
- phlo-iceberg: going back to an earlier version whose files are gone is refused. It used to make the table unreadable
- phlo-iceberg: going back to an earlier version and deleting old files of the same table wait for each other
- phlo-nessie: a branch that is published and deleted while a cleanup looks at all branches no longer makes the cleanup fail

### Added
- tests: a TLA+ model of the cleanup of old Iceberg files, which shows that no file goes that a branch, a recent version or an unfinished load needs
