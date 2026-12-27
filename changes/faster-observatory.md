### Changed
- phlo-api: Observatory opens pages and follows clicks faster in a project that has containers.
  phlo asks Docker's engine about all of them at once, where it started the `docker` program again
  for each container
- phlo-ducklake: reading a table's history takes the same few queries however often the table
  changed, and the rows of a version are counted once
- phlo-api: permissions, settings and routes are worked out once for a request, not for each
  thing that it checks
- phlo-observatory: Settings no longer reads the frame around the page twice, and Query asks for
  its tables while it checks that queries can run
