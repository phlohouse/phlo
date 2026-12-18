### Fixed
- phlo: Ctrl-C on a `phlo materialize` (Dagster or Airflow) waiting in line for an earlier Write-Audit-Publish run now stops the launch inside the stack too; before, it printed "Aborted" and the run still launched and published
- phlo: a launcher that dies while waiting in line no longer blocks later runs of its assets for up to six hours; its place in line lapses within a minute
- phlo: a WAP launch whose launcher died after preparing its branch but before submitting settles as `launch_rejected` (`launch_abandoned`) after ten minutes, its empty branch is deleted, and it can be discarded
- phlo-dagster: a run started or re-executed from the Dagster UI under WAP fails once, without three retries, and says it was not started by phlo
- phlo-api: under WAP, the Observatory's Materialize and Backfill buttons queue WAP launches that Dagster's queued-launch sensor, or Airflow's new `phlo_wap_requests` DAG, prepares and starts; before, they started runs that WAP refused
- phlo: `phlo wap discard` accepts runs held because the same table moved on (`target_hash_drift`) and launches that never started
- phlo: rejecting and then discarding a run no longer flips it back to pending and blocks its assets for six hours
- phlo-airflow: an interrupted `phlo materialize` that had not started every planned DAG run no longer publishes the part that ran
