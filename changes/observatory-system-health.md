### Added
- phlo-observatory: **System health**, under Lakehouse, shows how much memory, processor and disk
  the lakehouse's computer has left, what uses it, and how it was over the last day. Where the
  containers run in a virtual machine, as on a Mac, that machine is shown as well. The menu says
  when little is left
- phlo: projects with `alerts:` get a message when memory or disk runs short, and again when there
  is enough. The new event is `computer_low`
- phlo-api: `GET /api/v1/host-health` gives the same numbers and says whether each is fine, getting
  short or as good as full

### Changed
- phlo-observatory: Storage says that a disk is nearly full by the same measure as System health, so
  a large disk with plenty of room left no longer gets a warning
