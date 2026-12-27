// @vitest-environment jsdom
/** Checks what a load of many days says, and that all of it can be stopped. */
import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { stoppedLoad } from '@/lib/activity.fixture'
import { cancelBackfill } from '@/lib/data/api/activity'
import { BackfillView } from './backfill'
import type * as ActivityApi from '@/lib/data/api/activity'
import type { Backfill } from '@/lib/data/api/activity'
import type * as React from 'react'

const invalidate = vi.hoisted(() => vi.fn(() => Promise.resolve()))
vi.mock('@tanstack/react-router', async (original) => ({
  ...(await original()),
  Link: ({ children }: { children: React.ReactNode }) => (
    <a href="/">{children}</a>
  ),
  useRouter: () => ({
    invalidate,
    buildLocation: ({ params }: { params: { runId: string } }) => ({
      href: `/runs/${params.runId}`,
    }),
  }),
}))
vi.mock('@/lib/use-read', () => ({
  useRead: () => ({ value: null, error: null, pending: true }),
}))
vi.mock('@/components/phlo/action-availability', () => ({
  useActionPermission: () => ({ allowed: true }),
}))
vi.mock('@/lib/data/api/activity', async (original) => ({
  ...(await original<typeof ActivityApi>()),
  cancelBackfill: vi.fn(),
}))
afterEach(cleanup)
beforeEach(() => {
  vi.mocked(cancelBackfill).mockReset()
  invalidate.mockClear()
})

const stopped = stoppedLoad()
const going = (change: Partial<Backfill> = {}) =>
  stoppedLoad({
    run: { ...stopped.run, state: 'running', ended_at: null },
    progress: {
      ...stopped.progress,
      running: 1,
      waiting: 1,
      cancelled: 0,
      current: '2025-03-03',
      left_seconds: 480,
    },
    ...change,
  })
const open = (load: Backfill) => render(<BackfillView load={load} alone />)
const answer = (left: number, problem: string | null = null) => ({
  env: 'sandbox' as const,
  backfill_id: 'orders-load',
  stopped: 1,
  left,
  problem,
})
const stop = async () => {
  await userEvent.click(screen.getByRole('button', { name: 'Stop the load' }))
  const [confirm] = screen
    .getAllByRole('button', { name: 'Stop the load' })
    .slice(-1)
  await userEvent.click(confirm)
}

it('says how far a load is and how long is left', () => {
  open(going())
  expect(screen.getByText(/About 8 min left/)).toBeTruthy()
  expect(screen.getByText('3 Mar 2025')).toBeTruthy()
  expect(screen.queryByText('Load the rest')).toBeNull()
})

it('asks until all of it is stopped', async () => {
  vi.mocked(cancelBackfill)
    .mockResolvedValueOnce(answer(1))
    .mockResolvedValueOnce(answer(0))
  open(going())
  await stop()
  expect(cancelBackfill).toHaveBeenCalledTimes(2)
  expect(invalidate).toHaveBeenCalledOnce()
})

it('says why it could not be stopped', async () => {
  vi.mocked(cancelBackfill).mockResolvedValue(answer(2, 'DBOS is not there.'))
  open(going())
  await stop()
  expect(screen.getByText('DBOS is not there.')).toBeTruthy()
  expect(cancelBackfill).toHaveBeenCalledOnce()
})

it('does not end while runs are left, and says so when none of them stops', async () => {
  const none = { ...answer(2), stopped: 0 }
  vi.mocked(cancelBackfill)
    .mockResolvedValueOnce(none)
    .mockResolvedValue({ ...none })
  open(going())
  await stop()
  expect(screen.getByText(/2 runs could not be stopped yet/)).toBeTruthy()
  expect(cancelBackfill).toHaveBeenCalledTimes(2)
})

it('says that a load is being stopped, or that its command goes on', () => {
  open(going({ stopping: true }))
  expect(screen.queryByRole('button', { name: 'Stop the load' })).toBeNull()
  expect(screen.getByText(/It is being stopped/)).toBeTruthy()
  cleanup()
  open(going({ goes_on_regardless: true }))
  expect(screen.getByText(/Press Ctrl-C where it runs/)).toBeTruthy()
})

it('gives a stopped load the command for the rest', () => {
  open(stopped)
  expect(screen.getByText(/with 2 days not loaded/)).toBeTruthy()
  cleanup()
  // Some of it failing before that takes nothing away.
  open(stoppedLoad({ run: { ...stopped.run, state: 'failed' } }))
  expect(
    screen.getByText(/--start-date 2025-03-03 --end-date 2025-03-04/),
  ).toBeTruthy()
})

test('what failed after every day loaded is not called a day', () => {
  open(
    stoppedLoad({
      run: { ...stopped.run, state: 'failed' },
      retry_run_ids: ['after-the-days'],
      reasons: [
        { id: 'upstream', title: 'fct_sales: upstream failed', count: 1 },
      ],
    }),
  )
  expect(
    screen.getByRole('button', { name: 'Try what failed again' }),
  ).toBeTruthy()
})
