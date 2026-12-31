// @vitest-environment jsdom
/** Checks that an answer is still followed after phlo started again. */
import { act, cleanup, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { useAsk } from './use-ask'

const api = vi.hoisted(() => ({
  askAssistant: vi.fn(),
  getAsk: vi.fn(),
  stopAsk: vi.fn(),
}))
vi.mock('./data/api/assistant', () => api)

const away = new Error('phlo API is unreachable.')
const working = { id: 'a1', state: 'working', doing: 'Saving' }

beforeEach(() => {
  vi.useFakeTimers()
  api.askAssistant.mockResolvedValue(working)
  api.stopAsk.mockResolvedValue(undefined)
})
afterEach(() => {
  // The page stops its question when it closes, so it has to close before the mocks are reset.
  cleanup()
  vi.useRealTimers()
  vi.resetAllMocks()
})

const asking = async () => {
  const { result } = renderHook(() => useAsk('dev'))
  await act(async () => {
    void result.current.ask({ kind: 'chat', text: 'Turn it on' })
    await vi.advanceTimersByTimeAsync(0)
  })
  return result
}
const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))

it('waits while phlo starts again', async () => {
  api.getAsk.mockRejectedValue(away)
  const result = await asking()
  await wait(60_000)
  expect(result.current.busy).toBe(true)
  expect(result.current.trouble).toBeNull()

  api.getAsk.mockResolvedValue({ ...working, state: 'done' })
  await wait(2000)
  expect(result.current.asked?.state).toBe('done')
  expect(result.current.busy).toBe(false)
})

it('says that phlo is away, and asks the same question again', async () => {
  api.askAssistant.mockRejectedValueOnce(new TypeError('Failed to fetch'))
  const result = await asking()
  expect(result.current.away).toBe(true)
  expect(result.current.busy).toBe(true)

  api.getAsk.mockResolvedValue({ ...working, state: 'done' })
  await wait(5000)
  expect(result.current.away).toBe(false)
  expect(result.current.asked?.state).toBe('done')
  const [first, second] = api.askAssistant.mock.calls.map(
    ([{ data }]) => data.ask.id,
  )
  expect(first).toMatch(/^[0-9a-f]{32}$/)
  expect(second).toBe(first)
})

it('stops an answer once phlo is back to hear it', async () => {
  api.getAsk.mockRejectedValue(away)
  api.stopAsk.mockRejectedValueOnce(away)
  const result = await asking()
  await act(async () => {
    void result.current.stop()
    await vi.advanceTimersByTimeAsync(5000)
  })
  expect(result.current.busy).toBe(false)
  expect(api.stopAsk).toHaveBeenCalledTimes(2)
})

it('lets people ask again when phlo stays away', async () => {
  api.getAsk.mockRejectedValue(away)
  const result = await asking()
  await wait(610_000)
  expect(result.current.trouble).toBe('phlo API is unreachable.')
  expect(result.current.busy).toBe(false)
  expect(result.current.asked?.state).toBe('failed')
})

it('does not wait that long for another error', async () => {
  api.getAsk.mockRejectedValue(new Error('It is gone.'))
  const result = await asking()
  await wait(10_000)
  expect(result.current.trouble).toBe('It is gone.')
})
