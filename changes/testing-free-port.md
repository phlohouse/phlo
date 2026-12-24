### Fixed
- phlo-testing: `free_port()` returns a port that outgoing connections never take, so a service under test no longer finds it in use now and then
