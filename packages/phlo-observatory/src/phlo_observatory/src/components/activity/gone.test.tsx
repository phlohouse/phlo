// @vitest-environment jsdom
/** Checks a run of something that is no longer in the project, which has no page to open. */
import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { reason } from '@/lib/activity.fixture'
import { overWords } from '@/lib/reasons'
import { RunView } from './run'
import type * as React from 'react'
import type { RunStory } from '@/lib/data/api/activity'

const reads = vi.hoisted(() => vi.fn())
vi.mock('@/lib/use-read', () => ({
  useRead: (key: Array<string>, _: unknown, wanted = true) => {
    if (wanted) reads(key[0])
    return { value: null, error: null, pending: true }
  },
}))
vi.mock('@tanstack/react-router', async (original) => ({
  ...(await original()),
  Link: ({ children }: { children: React.ReactNode }) => (
    <a href="/">{children}</a>
  ),
}))
vi.mock('@/components/activity/retry', () => ({
  RetryRunButton: () => <button>Run it again</button>,
}))
afterEach(() => {
  cleanup()
  reads.mockClear()
})

const at = '2026-12-22T20:10:00Z'
const story = (kept: boolean): RunStory => ({
  env: 'sandbox',
  run: {
    run_id: 'run-1',
    job_id: '__ASSET_JOB',
    state: 'failed',
    created_at: at,
    started_at: at,
    ended_at: at,
    duration_seconds: 1,
    tables: ['products_sent'],
    table_count: 1,
    file_count: 0,
    domains: ['No domain'],
    partition: null,
    reason_id: 'shop-db',
    reason: 'shop-db did not answer',
    backfill: null,
  },
  part_of: null,
  status: 'FAILURE',
  launched_by: null,
  tags: {},
  tables: [
    {
      asset_id: 'products_sent',
      in_project: kept,
      kind: 'table',
      domain: 'No domain',
      state: 'failed',
      duration_seconds: 1,
      finished_at: at,
      rows: null,
      checks_passed: 0,
      checks_failed: 0,
      attempts: 1,
      stages: [],
      reason: null,
    },
  ],
  reason: { ...reason(), attempts: 1 },
  probably: [],
  effect: [],
  failing_since: at,
  last_worked_at: null,
  usual_seconds: null,
  recorded: true,
})
const open = (kept: boolean) =>
  render(
    <RunView
      page={{
        env: 'sandbox',
        story: story(kept),
        maintenance: [],
        observed_at: '2026-12-22T20:30:00Z',
      }}
      alone
    />,
  )

it('offers nothing that needs what was deleted, and does not ask about it', () => {
  open(false)
  expect(screen.getByText(/is no longer in the project/)).toBeTruthy()
  expect(screen.queryByText('Open the table')).toBeNull()
  expect(screen.queryByText('Run it again')).toBeNull()
  expect(reads).not.toHaveBeenCalledWith('about')
})

it('still offers all of it for what is there', () => {
  open(true)
  expect(screen.getByText('Open the table')).toBeTruthy()
  expect(screen.getByText('Run it again')).toBeTruthy()
  expect(reads).toHaveBeenCalledWith('about')
})

it('does not call something fixed that was deleted', () => {
  const over = { stopped_count: 0, recovered_count: 0 }
  expect(overWords(reason({ ...over, gone_count: 1 }))).toBe(
    'What it stopped is no longer in the project.',
  )
  expect(overWords(reason({ ...over, recovered_count: 1 }))).toMatch(
    /worked since/,
  )
  expect(overWords(reason({ ...over, replaced_count: 1 }))).toBe(
    'What it stopped fails for another reason now.',
  )
})
