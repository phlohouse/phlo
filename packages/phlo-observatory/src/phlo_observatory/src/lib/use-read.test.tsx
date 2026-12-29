// @vitest-environment jsdom
/** Checks that a part of a page reads itself again only while there is something to follow. */
import { cleanup, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { forgetReads, useRead } from './use-read'

vi.mock('@tanstack/react-router', async (original) => ({
  ...(await original()),
  useRouterState: () => undefined,
}))

beforeEach(() => forgetReads())
afterEach(cleanup)

it('reads what goes on again, until it is over', async () => {
  const answers = ['running', 'running', 'done']
  const read = vi.fn(() => Promise.resolve(answers.shift() ?? 'too often'))
  const { result } = renderHook(() =>
    useRead(['one'], read, true, {
      every: (state) => (state === 'done' ? undefined : 5),
    }),
  )
  await waitFor(() => expect(result.current.value).toBe('done'))
  await new Promise((resolve) => setTimeout(resolve, 60))
  expect(read).toHaveBeenCalledTimes(3)
})
