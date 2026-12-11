### Fixed
- phlo-nessie: give Nessie two minutes to start before failed health checks count, so a slow machine (such as a 4-CPU Colima VM) no longer marks it unhealthy while it is still starting
- security: the release dependency scan no longer stops with "assessment unavailable" when an advisory's GitHub alias isn't published on OSV yet; the advisory counts as unrated instead
