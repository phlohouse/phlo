// @vitest-environment jsdom
/** Checks that SQL runs only when someone asks for it. */
import { act, renderHook, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useQueries } from './use-queries'
import type { QuerySession } from '@/lib/data/api/query'

const { submit, explain, invalidate } = vi.hoisted(() => ({
  submit: vi.fn(),
  explain: vi.fn(),
  invalidate: vi.fn(),
}))
vi.mock('@tanstack/react-router', async (original) => ({
  ...(await original()),
  useRouter: () => ({ invalidate }),
}))
vi.mock('@/lib/data/api/query', async (original) => ({
  ...(await original()),
  submitQuery: submit,
  explainQuery: explain,
}))

const done = {
  id: 'q',
  env: 'prod',
  status: 'completed',
  result: { columns: [], rows: [], has_more: false },
  error: null,
} as unknown as QuerySession
// The same list each time, as a page gets it from its loader.
const none: Array<never> = []
const open = (sql: string) =>
  renderHook(() =>
    useQueries({
      env: 'prod',
      actor: 'me',
      cacheKey: sql,
      sql,
      tables: none,
      saved: none,
      can: { run: true, explain: true },
    }),
  ).result

describe('looking at the rows after the plan', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    submit.mockResolvedValue(done)
  })

  it('asks the query again', async () => {
    explain.mockResolvedValue(done)
    const queries = open('select 1')
    act(() => queries.current.show('plan'))
    await waitFor(() => expect(queries.current.tab.session).toBe(done))
    act(() => queries.current.show('results'))
    await waitFor(() => expect(submit).toHaveBeenCalledOnce())
  })

  it('does not run SQL that has no plan, because it may change a table', async () => {
    explain.mockRejectedValue(new Error('Only a query has a plan.'))
    const queries = open('delete from raw.orders')
    act(() => queries.current.show('plan'))
    await waitFor(() => expect(queries.current.tab.error).toBeTruthy())
    act(() => queries.current.show('results'))
    expect(queries.current.tab).toMatchObject({ mode: 'results' })
    expect(queries.current.tab.error).toBeUndefined()
    expect(submit).not.toHaveBeenCalled()
  })

  it('does not run what was written since', async () => {
    explain.mockResolvedValue(done)
    const queries = open('select 1')
    act(() => queries.current.show('plan'))
    await waitFor(() => expect(queries.current.tab.session).toBe(done))
    act(() => queries.current.write('drop table raw.orders'))
    act(() => queries.current.show('results'))
    expect(submit).not.toHaveBeenCalled()
  })
})
