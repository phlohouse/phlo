// @vitest-environment jsdom
/** Checks that opening the Upgrades page looks for a newer phlo once, and says so. */
import {
  act,
  cleanup,
  renderHook,
  waitFor as wait,
} from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { useUpdateCheck } from './use-update-check'
import type { HostJobs } from '@/lib/data/api/host'
import type { UpgradesLook } from '@/lib/data/api/upgrades'

const api = vi.hoisted(() => ({ askHost: vi.fn(), getHostJob: vi.fn() }))
vi.mock('@/lib/data/api/host', async (original) => ({
  ...(await original()),
  ...api,
}))
vi.mock('@tanstack/react-router', () => ({
  useRouter: () => ({ invalidate: vi.fn() }),
}))

// It asks once a second how the check goes.
const waitFor = (seen: () => void) => wait(seen, { timeout: 5000 })

const now = '2026-12-27T16:00:00Z'
const job = {
  id: 'a'.repeat(32),
  kind: 'upgrades.plan',
  title: 'Look for a newer phlo',
  details: {},
  asked_by: 'sam',
  asked_at: now,
  state: 'running' as const,
  started_at: now,
  going: null,
  finished_at: null,
  left_alone: false,
  said: null,
  result: null,
}
const helper = { running: true, version: '1' }
const look = (checkedAt: string, seenAt = now): UpgradesLook => ({
  helper,
  seen_at: seenAt,
  looking: false,
  said: null,
  result: {
    release: '0.20.0',
    not_possible: 'It runs without containers.',
    command: 'phlo upgrade packages',
    looked: { at: checkedAt, newest: '0.20.0' },
    plan: null,
    newer: null,
    upgrades: [],
  },
})
const open = (seen: UpgradesLook | null, items: HostJobs['items'] = []) =>
  renderHook(
    (props: { look: UpgradesLook | null; items: HostJobs['items'] }) =>
      useUpdateCheck({
        env: 'prod',
        look: props.look,
        host: { helper, items: props.items },
        now,
        paused: false,
      }),
    { initialProps: { look: seen, items } },
  )

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true, advanceTimeDelta: 200 })
  vi.resetAllMocks()
  api.askHost.mockResolvedValue(job)
  api.getHostJob.mockResolvedValue({ ...job, lines: ['Looking'] })
})
afterEach(() => {
  cleanup()
  vi.useRealTimers()
})

const old = '2026-12-27T11:50:00Z'

it('checks once when the last answer is old', async () => {
  const later = '2026-12-27T16:00:05Z'
  const over = { ...job, state: 'done' as const, finished_at: later }
  const { result, rerender } = open(look(old))
  expect(result.current.checking).toBe(true)
  await waitFor(() => expect(result.current.job?.lines).toEqual(['Looking']))
  api.getHostJob.mockResolvedValue({ ...over, lines: [] })
  await waitFor(() => expect(result.current.job?.state).toBe('done'))
  // The page still has the answer of before.
  expect(result.current.checking).toBe(true)
  rerender({ look: look(later, '2026-12-27T16:00:07Z'), items: [over] })
  expect(result.current).toMatchObject({ checking: false, problem: null })
  expect(api.askHost).toHaveBeenCalledOnce()
})

it('leaves a fresh answer, and one that nobody can renew', () => {
  expect(open(look(now)).result.current.checking).toBe(false)
  expect(open(null).result.current.checking).toBe(false)
  const gone = { ...look(old), helper: { ...helper, running: false } }
  expect(open(gone).result.current.checking).toBe(false)
  expect(api.askHost).not.toHaveBeenCalled()
})

it('follows a check that goes on already, and waits for other work', async () => {
  const { result } = open(look(old), [job])
  await waitFor(() => expect(result.current.job?.lines).toEqual(['Looking']))
  expect(result.current.checking).toBe(true)
  const other = open(look(old), [{ ...job, kind: 'backups.create' }])
  expect(other.result.current.checking).toBe(false)
  expect(api.askHost).not.toHaveBeenCalled()
})

it('says why a check failed, and does not ask again and again', async () => {
  const later = '2026-12-27T16:00:05Z'
  const over = { ...job, state: 'failed' as const, finished_at: later }
  api.getHostJob.mockResolvedValue({ ...over, said: 'No network.', lines: [] })
  const { result, rerender } = open(look(old))
  await waitFor(() => expect(result.current.problem).toBe('No network.'))
  rerender({ look: look(old, '2026-12-27T16:00:07Z'), items: [over] })
  expect(result.current.checking).toBe(false)
  expect(api.askHost).toHaveBeenCalledOnce()
  act(() => result.current.again())
  await waitFor(() => expect(api.askHost).toHaveBeenCalledTimes(2))
})

it('checks again for someone who comes back much later', async () => {
  const { result } = open(look(now))
  expect(result.current.checking).toBe(false)
  vi.setSystemTime(new Date('2026-12-27T19:00:00Z'))
  act(() => void document.dispatchEvent(new Event('visibilitychange')))
  await waitFor(() => expect(api.askHost).toHaveBeenCalledOnce())
})
