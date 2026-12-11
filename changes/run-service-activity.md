### Added
- phlo: `phlo logs --run` shows what the project's services did while the run was going: a container that exited, was killed, ran out of memory, restarted or turned unhealthy, with the stage that was under way, the service's last lines before it went down, and the warnings and errors other services wrote in the run's time window
- phlo: a run whose container ran out of memory, or went down before any step reported, is listed as failed with that as its cause. `phlo materialize` prints it in place of the orchestrator's stack trace
- phlo: `phlo why` lists services that went down during the failed run under its guesses, and rules out those that were just as down in the last good run
- phlo: while services are up, a small background process on the host records container exits, kills, memory kills and restarts to the run journal, because container runtimes forget them within minutes. It stops by itself when the project has no containers; `infrastructure.record_service_events: false` in `phlo.yaml` turns it off
- phlo: container runtimes can provide the `ContainerActivity` capability (events, container state and limits, output by time window); the Docker and Podman backends do
