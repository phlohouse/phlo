### Fixed
- phlo: delete the branch of a failed or held write-audit-publish run after a day on Nessie; it was
  kept for ever
- phlo: publish a run whose publication was cut off half way, also when the target has moved since;
  it could stay stuck as `merge_outcome_unknown`
- phlo-dagster: start a write-audit-publish run of a `cron` or `watch` once Dagster's webserver
  answers again; the tick or the change was lost
- phlo: keep an approval when phlo moves the run onto a newer target, and a rejection when the
  catalogue does not answer for a while
- phlo: let `--wait` and `phlo backfill` wait on when the catalogue refuses a publication that phlo
  tries again
- phlo: keep the place in line of a `phlo materialize` whose computer slept, and never start one
  queued launch twice
- phlo: show in `phlo wap list` every run that was not published, with its reason, and let
  `phlo wap discard` delete a run whatever holds it
- phlo-api: approve a held run that someone re-executed in Dagster
- phlo-airflow: load a watched change that came while an earlier run of the asset waited in line

### Changed
- phlo: `phlo wap list --json` lists runs that failed or are held too; `candidate` is set only for
  those that wait for a person
