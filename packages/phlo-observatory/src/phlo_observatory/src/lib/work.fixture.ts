/** Things that go on in a lakehouse, for the tests of the bar and of what it says. */
import type { Going, HostJob } from './data/api/host'
import type { WorkItem } from './data/api/work'

export const start = '2026-12-28T10:00:00Z'
export const now = '2026-12-28T10:00:14Z'
export const later = '2026-12-28T10:00:30Z'

export const going = (more: Partial<Going> = {}): Going => ({
  steps: [
    { name: 'Copy the databases', state: 'worked', seconds: 9 },
    { name: 'Copy settings', state: 'running', seconds: 5 },
    { name: 'Start the services', state: 'coming', seconds: null },
  ].map((step) => ({
    about: null,
    started_at: null,
    usual_seconds: null,
    ...(step as Pick<Going['steps'][number], 'name' | 'state' | 'seconds'>),
  })),
  services: [],
  fetched_bytes: null,
  fetching_bytes: null,
  all_known: true,
  share: 0.4,
  usual_seconds: 30,
  can_stop: true,
  stopping: false,
  ...more,
})

export const jobItem = (
  job: Partial<HostJob> = {},
  more: Partial<WorkItem> = {},
): WorkItem => {
  const whole: HostJob = {
    id: 'j1',
    kind: 'backups.create',
    title: 'Make a backup',
    details: {},
    asked_by: 'sam',
    asked_at: start,
    state: 'running',
    started_at: start,
    finished_at: null,
    left_alone: false,
    said: null,
    result: null,
    going: going(),
    ...job,
  }
  return {
    id: whole.id,
    what: 'host_job',
    asked_by: 'sam',
    mine: true,
    asked_at: start,
    over: !['waiting', 'running'].includes(whole.state),
    run: null,
    job: whole,
    doing: null,
    tables_done: 0,
    rows: null,
    checks_passed: 0,
    checks_failed: 0,
    usual_seconds: null,
    stopping: false,
    ...more,
  }
}
export type Run = NonNullable<WorkItem['run']>
export const runItem = (
  run: Partial<Run> = {},
  more: Partial<WorkItem> = {},
): WorkItem => {
  const whole: Run = {
    run_id: 'r1',
    job_id: '__ASSET_JOB',
    state: 'running',
    created_at: start,
    started_at: start,
    ended_at: null,
    duration_seconds: null,
    tables: ['orders'],
    table_count: 1,
    file_count: 0,
    domains: [],
    partition: null,
    reason_id: null,
    reason: null,
    backfill: null,
    ...run,
  }
  return jobItem(
    {},
    {
      id: whole.run_id,
      what: 'run',
      job: null,
      run: whole,
      over: whole.ended_at !== null,
      ...more,
    },
  )
}
