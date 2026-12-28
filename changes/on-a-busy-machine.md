### Fixed
- phlo-core-plugins: someone who comes in through Tailscale is no longer turned away now and then
  on a busy computer, where the kernel's list of connections can leave one out
- phlo-core-plugins: phlo no longer gives up on Tailscale on a machine of its own when the program
  takes a moment to load
- phlo-dbos: a connection that a thread still used when the run database closed is closed too
- phlo-api: the page cache closes its connection when its file is locked
