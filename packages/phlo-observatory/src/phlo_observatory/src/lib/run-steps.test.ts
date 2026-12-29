/** The steps of a run: the parts of its only table, or each of its tables. */
import { expect, it } from 'vitest'
import { runSteps } from './run-steps'
import type { RunStory } from './data/api/activity'

type Table = RunStory['tables'][number]
const table = (asset: string, more: Partial<Table> = {}): Table => ({
  asset_id: asset,
  in_project: true,
  kind: 'table',
  domain: 'Shop',
  state: 'worked',
  duration_seconds: 2,
  attempts: 1,
  finished_at: null,
  rows: null,
  checks_passed: 0,
  checks_failed: 0,
  stages: [],
  reason: null,
  ...more,
})
const story = (tables: Array<Table>, ended: string | null = null) =>
  ({ run: { ended_at: ended }, tables }) as RunStory
const lines = (run: RunStory) =>
  runSteps(run).map(({ name, about, state }) =>
    [state, name, about].filter(Boolean).join(': '),
  )

it('has a step for each part of the only table', () => {
  const only = table('orders', {
    state: 'failed',
    reason: 'the disk is full',
    stages: [
      { name: 'extract', state: 'worked', duration_seconds: 1 },
      { name: 'write', state: 'failed', duration_seconds: 1 },
      { name: 'publish', state: 'not_run', duration_seconds: null },
    ],
  })
  expect(lines(story([only]))).toEqual([
    'worked: Read the source',
    'failed: Write the table: The disk is full. phlo tries it again',
    'coming: Publish',
  ])
  expect(lines(story([only], '2026-12-28T10:00:00Z'))).toEqual([
    'worked: Read the source',
    'failed: Write the table: The disk is full',
    'not_reached: Publish',
  ])
})

it('lists tables in the order that they were built', () => {
  const steps = lines(
    story([
      table('sales', { state: 'waiting' }),
      table('orders', {
        finished_at: '2026-12-28T10:00:09Z',
        rows: 12,
        checks_passed: 2,
      }),
      table('customers', { finished_at: '2026-12-28T10:00:03Z' }),
      table('stock', {
        state: 'running',
        stages: [
          { name: 'validate', state: 'running', duration_seconds: null },
        ],
      }),
      table('returns', { state: 'held' }),
    ]),
  )
  expect(steps).toEqual([
    'worked: customers',
    'worked: orders: 12 rows, 2 of 2 checks passed',
    'running: stock: Check the rows',
    'coming: sales',
    'not_reached: returns: It keeps the data it had',
  ])
})
