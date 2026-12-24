### Fixed
- phlo-postgres: PostgreSQL without Docker keeps working on a Linux server after
  its user signs out. systemd then clears that user's shared memory, and
  Observatory answered "Authorization is unavailable"
