### Added
- observatory: give a job a name and say what it does, with the pencil beside its name in Jobs and schedules. Every page then calls it that, also for past runs
- phlo: `descriptions/jobs/` keeps what the project's jobs are called and what they do
- phlo-api: `GET /api/v1/jobs` says each job's `name`, and `POST /api/v1/jobs/{job_id}/description` sets it. Agents can ask for the same change
- observatory: Ask phlo sees every job and what starts it, and can suggest names and descriptions for all of them at once

### Changed
- phlo: jobs that phlo makes are called after what they build and when, such as "orders and payments, every day at 06:00". "Ad-hoc materialization" is now "Selected tables"
- observatory: Ask phlo knows the settings in `phlo.yaml` as well as every action and command, so it says yes or no when someone asks whether phlo can do something
- observatory: the list of jobs is found by name as well as by id
