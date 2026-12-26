// @vitest-environment jsdom
/** Checks that a page left open is read again, but never before the last answers are in. */
import { cleanup, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { useRefresh } from './use-refresh'

const router = vi.hoisted(
  (): {
    invalidate: ReturnType<typeof vi.fn>
    state: { matches: Array<{ isFetching: false | 'loader' }> }
  } => ({
    invalidate: vi.fn(() => Promise.resolve()),
    state: { matches: [{ isFetching: false }] },
  }),
)
const answers = vi.hoisted(() => vi.fn(() => Promise.resolve(true)))
vi.mock('@tanstack/react-router', () => ({ useRouter: () => router }))
vi.mock('./reach', () => ({ answers }))

beforeEach(() => {
  router.invalidate.mockClear()
  vi.useFakeTimers()
})
afterEach(() => {
  cleanup()
  vi.useRealTimers()
})

it('waits for answers that take longer than the time between two reads', async () => {
  renderHook(() => useRefresh(2))
  router.state.matches = [{ isFetching: 'loader' }]
  await vi.advanceTimersByTimeAsync(6_000)
  expect(router.invalidate).not.toHaveBeenCalled()
  router.state.matches = [{ isFetching: false }]
  await vi.advanceTimersByTimeAsync(2_000)
  expect(router.invalidate).toHaveBeenCalledOnce()
})

it('keeps what the page shows while nothing answers', async () => {
  answers.mockResolvedValue(false)
  renderHook(() => useRefresh(2))
  await vi.advanceTimersByTimeAsync(6_000)
  expect(router.invalidate).not.toHaveBeenCalled()
  answers.mockResolvedValue(true)
  await vi.advanceTimersByTimeAsync(2_000)
  expect(router.invalidate).toHaveBeenCalledOnce()
})
