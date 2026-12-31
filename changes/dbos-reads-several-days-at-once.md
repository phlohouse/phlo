### Added
- phlo-dbos: `phlo backfill --parallel 4` reads four days from the source at once and still writes them one at a time, oldest first
- phlo: a load can say that it reads its source before it writes (`RunSpec.fetches_first`), so that an orchestrator may read several days at once
