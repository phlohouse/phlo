// @vitest-environment jsdom
/** Checks that SQL runs only when someone asks for it. */
import { act, renderHook, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useQueries } from './use-queries'
import type {
  QuerySession,
  SavedQuery,
  SavingRights,
} from '@/lib/data/api/query'

const { submit, explain, invalidate, follow, keep, list } = vi.hoisted(() => ({
  follow: vi.fn(),
  keep: vi.fn(),
  list: vi.fn(),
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
  followQuery: follow,
  keepQuery: keep,
  getSavedQueries: list,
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
const open = (
  sql?: string,
  {
    key = sql,
    saved = none,
    savedId,
    saving = { personal: true, canShare: true },
  }: {
    key?: string
    saved?: Array<SavedQuery>
    savedId?: string
    saving?: SavingRights
  } = {},
) =>
  renderHook(() =>
    useQueries({
      env: 'prod',
      actor: 'me',
      cacheKey: key ?? '',
      sql,
      savedId,
      tables: none,
      saved,
      saving,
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

const query = (more: Partial<SavedQuery> = {}): SavedQuery => ({
  id: 's1',
  scope: 'workspace',
  owner: 'ada',
  env: 'prod',
  nessie_ref: 'main',
  name: 'Orders',
  sql: 'select 1',
  version: 1,
  created_at: '',
  updated_at: '',
  metadata: {},
  ...more,
})
const running = { ...done, status: 'running', result: null } as QuerySession

describe('a running query', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    submit.mockResolvedValue(running)
  })

  it('ends when the API does not know it any more', async () => {
    follow.mockResolvedValue(null)
    const queries = open('select 2')
    act(() => void queries.current.run())
    await waitFor(() =>
      expect(queries.current.tab.session?.status).toBe('failed'),
    )
    expect(queries.current.tab.error).toContain('Run it again')
  })

  it('is given up after a few answers that cannot be read', async () => {
    vi.useFakeTimers()
    follow.mockRejectedValue(new Error('invalid'))
    const queries = open('select 3')
    await act(() => queries.current.run())
    await act(() => vi.advanceTimersByTimeAsync(20_000))
    vi.useRealTimers()
    expect(follow).toHaveBeenCalledTimes(5)
    expect(queries.current.tab.session?.status).toBe('failed')
  })
})

describe('saving', () => {
  const two = [query(), query({ id: 's2', name: 'Other' })]
  beforeEach(() => {
    vi.clearAllMocks()
    submit.mockResolvedValue(done)
  })

  it('keeps the answer when someone else saved first, and opens theirs beside mine', async () => {
    keep.mockResolvedValue({ state: 'changed' })
    const queries = open(undefined, { key: 'a', saved: two, savedId: 's1' })
    await act(() => queries.current.run())
    act(() => queries.current.write('select 1, 2'))
    await act(() => queries.current.save('Orders'))
    expect(queries.current.tab.trouble?.saved).toBe('changed')
    expect(queries.current.tab.error).toBeUndefined()
    expect(queries.current.tab.session).toBe(done)
    list.mockResolvedValue([query({ sql: 'select 9', version: 2 })])
    await act(() => queries.current.openTheirs())
    expect(queries.current.tab.sql).toBe('select 9')
    expect(queries.current.tabs.map(({ sql }) => sql)).toContain('select 1, 2')
  })

  it('renames without saving what was typed since', async () => {
    keep.mockResolvedValue({
      state: 'saved',
      query: query({ name: 'Orders by day', version: 2 }),
    })
    const queries = open(undefined, { key: 'b', saved: two, savedId: 's1' })
    act(() => queries.current.write('select 5'))
    await act(() => queries.current.rename('Orders by day'))
    expect(keep.mock.calls[0][0].data).toMatchObject({
      sql: 'select 1',
      name: 'Orders by day',
      version: 1,
    })
    expect(queries.current.tab).toMatchObject({
      name: 'Orders by day',
      sql: 'select 5',
      dirty: true,
    })
  })

  it('shares what was saved, and not what was typed since', async () => {
    const mine = query({ scope: 'user' })
    keep.mockResolvedValue({
      state: 'saved',
      query: query({ version: 2 }),
    })
    const queries = open(undefined, { key: 'c', saved: [mine], savedId: 's1' })
    act(() => queries.current.write('select secret'))
    await act(() => queries.current.share('workspace'))
    expect(keep.mock.calls[0][0].data).toMatchObject({
      id: 's1',
      sql: 'select 1',
      name: 'Orders',
      scope: 'workspace',
    })
    expect(queries.current.saved).toMatchObject([{ scope: 'workspace' }])
    expect(queries.current.tab).toMatchObject({
      sql: 'select secret',
      dirty: true,
    })
  })

  it('knows whose saved queries someone may change', () => {
    const mine = query({ id: 'mine', scope: 'user' })
    const canChange = (savedId: string, canShare: boolean) =>
      open(undefined, {
        key: `${savedId} ${canShare}`,
        saved: [mine, ...two],
        savedId,
        saving: { personal: true, canShare },
      }).current.canChange
    expect(canChange('mine', false)).toBe(true)
    expect(canChange('s1', false)).toBe(false)
    expect(canChange('s1', true)).toBe(true)
  })

  it('says to write something before it asks an empty question', () => {
    const queries = open('  ')
    act(() => void queries.current.run())
    expect(queries.current.tab.error).toBe('Write some SQL first.')
    expect(submit).not.toHaveBeenCalled()
  })
})
