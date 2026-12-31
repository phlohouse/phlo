/** Tests a job's history, source correlations and maintenance windows. */
import { expect, it } from 'vitest'
import { collectRunPages } from '@/lib/data/api/jobs'
import {
  correlatedFailures,
  countStates,
  jobMatches,
  jobRows,
  overlappingMaintenance,
} from './evidence'
import { NOT_SAID } from './bits'
import type { JobSearch } from './bits'
import type { ApiRun } from '@/lib/data/api/jobs'

function run(id: string, job: string, minute = 0): ApiRun {
  return {
    run_id: id,
    job_id: job,
    status: 'FAILURE',
    created_at: new Date(minute * 60_000).toISOString(),
    started_at: null,
    ended_at: null,
    duration_seconds: null,
    selected_assets: [],
  }
}
const jobs = ['one', 'two', 'unknown', 'different'].map((id) => ({
  id,
  name: id,
  named: false,
  described: false,
  description: null,
  repository_name: 'not-a-source',
  domains: ['Telemetry'],
  owners: [],
  selected_assets: [],
  turned_off: [],
  feeds_batch_release: false,
  source:
    id === 'unknown' ? null : id === 'different' ? 'other' : 'declared-source',
}))

it('collects beyond 100 rows and continues after an empty scoped page', async () => {
  const requested: Array<string | null> = []
  const result = await collectRunPages((cursor) => {
    requested.push(cursor)
    return Promise.resolve({
      env: 'prod',
      items:
        cursor === null
          ? []
          : Array.from({ length: cursor === 'first' ? 100 : 37 }, (_, index) =>
              run(`${cursor}-${index}`, 'one'),
            ),
      next_cursor:
        cursor === null ? 'first' : cursor === 'first' ? 'last' : null,
    })
  })
  expect(requested).toEqual([null, 'first', 'last'])
  expect(result).toHaveLength(137)
  expect(result.at(-1)?.run_id).toBe('last-36')
  await expect(
    collectRunPages(() =>
      Promise.resolve({
        env: 'prod',
        items: [],
        next_cursor: 'stuck',
      }),
    ),
  ).rejects.toThrow('cursor did not advance')
})

it('correlates declared source and distinct failed jobs inside a fixed 10-minute window', () => {
  const result = correlatedFailures(jobs, [
    run('a', 'one'),
    run('b', 'one', 2),
    run('c', 'two', 10),
    run('d', 'two', 10.01),
    run('e', 'unknown', 1),
    run('f', 'different', 1),
  ])
  expect(result.map((group) => group.runs.map((item) => item.run_id))).toEqual([
    ['a', 'b', 'c'],
  ])
  expect(
    correlatedFailures(jobs, [run('a', 'one'), run('b', 'one', 2)]),
  ).toEqual([])
})

it('annotates actual policy intervals, excluding touching but non-overlapping boundaries', () => {
  const windows = [
    {
      id: 'policy',
      starts_at: new Date(60_000).toISOString(),
      ends_at: new Date(180_000).toISOString(),
      description: 'Upgrade',
    },
  ]
  expect(overlappingMaintenance(windows, 0, 60_000)).toEqual([])
  expect(overlappingMaintenance(windows, 60_000, 90_000)).toEqual(windows)
  expect(overlappingMaintenance(windows, 180_000, 240_000)).toEqual([])
})

it('narrows the jobs by name, owner, source, release and how they went', () => {
  const job = { ...jobs[0], owners: ['fleet'], feeds_batch_release: true }
  const row = { job, runs: [run('a', 'one')] }
  const me = { subject: 'fleet', email: 'operator@example.test' }
  const search: JobSearch = {
    q: ' ONE ',
    owner: 'fleet',
    source: 'declared-source',
    last: 'failed',
  }
  expect(jobMatches(row, search, me)).toBe(true)
  expect(jobMatches(row, { saved: 'mine' }, me)).toBe(true)
  expect(
    jobMatches(row, { saved: 'mine' }, { subject: 'other', email: null }),
  ).toBe(false)
  expect(jobMatches(row, { saved: 'release' }, me)).toBe(true)
  for (const next of [
    { q: 'two' },
    { owner: NOT_SAID },
    { source: 'other' },
    { last: 'worked' },
  ] satisfies Array<JobSearch>)
    expect(jobMatches(row, { ...search, ...next }, me)).toBe(false)
  expect(
    jobMatches(
      { job: jobs[2], runs: [] },
      { owner: NOT_SAID, source: NOT_SAID, last: 'never' },
      me,
    ),
  ).toBe(true)
})

it('puts the jobs that failed last time first, each with its newest run first', () => {
  const rows = jobRows(jobs, [
    run('old', 'two', 1),
    { ...run('new', 'two', 5), status: 'SUCCESS' },
    run('c', 'unknown', 3),
  ])
  expect(rows.map(({ job }) => job.id)).toEqual([
    'unknown',
    'different',
    'one',
    'two',
  ])
  expect(rows[3].runs.map(({ run_id }) => run_id)).toEqual(['new', 'old'])
  expect(countStates(rows)).toEqual({
    failed: 1,
    worked: 1,
    other: 0,
    never: 2,
  })
})

it('takes the day a long load is on for its latest run, not a day that waits', () => {
  // DBOS creates the run of every day at once.
  const day = (id: string, status: ApiRun['status'], began: number | null) => ({
    ...run(id, 'one'),
    status,
    started_at:
      began === null ? null : new Date(began * 1000 + 1).toISOString(),
  })
  const [row] = jobRows(jobs.slice(0, 1), [
    day('day-4', 'QUEUED', null),
    day('day-3', 'STARTED', 6),
    day('day-2', 'SUCCESS', 3),
    day('day-1', 'SUCCESS', 0),
    run('newer', 'one', 5),
  ])
  expect(row.runs.map((one) => one.run_id)).toEqual([
    'newer',
    'day-3',
    'day-2',
    'day-1',
    'day-4',
  ])
})
