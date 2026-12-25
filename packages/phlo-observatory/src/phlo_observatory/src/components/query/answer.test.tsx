// @vitest-environment jsdom
/** Checks what the Query page says after SQL that changes a table. */
import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import { Answer, AnswerBar, KeepBar, answerWords } from './answer'
import type { SqlWriter } from '@/components/ask/ask-line'
import type { Queries } from './use-queries'
import type { QuerySession } from '@/lib/data/api/query'
import type { QueryTab } from '@/lib/query-workspace'

const { invalidate, versions, goBack, undrop } = vi.hoisted(() => ({
  undrop: vi.fn(),
  invalidate: vi.fn(),
  versions: vi.fn(),
  goBack: vi.fn(),
}))
vi.mock('@tanstack/react-router', async (original) => ({
  ...(await original()),
  useRouter: () => ({ invalidate }),
}))
vi.mock('@/lib/data/api/assets', async (original) => ({
  ...(await original()),
  getTableVersions: versions,
  rollbackAssetSnapshot: goBack,
}))
vi.mock('@/lib/data/api/dropped-tables', () => ({
  restoreDroppedTable: undrop,
}))
afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

const session: QuerySession = {
  id: 'q',
  env: 'prod',
  nessie_ref: 'main',
  engine: 'duckdb',
  evidence_available: false,
  status: 'completed',
  sql_hash: 'x',
  created_at: '2026-12-24T10:00:00Z',
  updated_at: '2026-12-24T10:00:02Z',
  result: { columns: [], rows: [], has_more: false },
  change: {
    kind: 'update',
    target: 'raw.orders',
    becomes: null,
    rows: 4,
    written_by: 'dlt_orders',
    version_before: '27',
    checks: [],
  },
  said: 'Changed 4 rows in raw.orders.',
  warning: 'dlt_orders writes this table.',
  error: null,
}
const version = (snapshot_id: string) => ({
  snapshot_id,
  timestamp_ms: Date.parse('2026-12-24T09:00:00Z'),
  operation: 'append',
  summary: {},
})
const show = (tab: Partial<QueryTab>, canWrite = true) =>
  render(
    <Answer
      queries={
        {
          tab: { id: 't', name: 'Query 1', sql: '', mode: 'results', ...tab },
          isPending: false,
        } as Queries
      }
      env="prod"
      canWrite={canWrite}
      writer={{ ready: false } as SqlWriter}
      picked={null}
      onPick={vi.fn()}
    />,
  )

describe('after SQL that changes a table', () => {
  it('says what it did, and who writes the table', async () => {
    const { container } = show({ session })
    expect(screen.getByText('Changed 4 rows in raw.orders.')).toBeTruthy()
    expect(screen.getByText('dlt_orders writes this table.')).toBeTruthy()
    expect(screen.queryByText('No rows')).toBeNull()
    expect(answerWords(session)).toBe('Done in 2.0 s')
    expect((await axe(container)).violations).toEqual([])
  })

  it('says how the table’s checks went', async () => {
    const check = (
      name: string,
      passed: boolean | null,
      rows: number | null,
    ) => ({
      name,
      about: `${name} is unique`,
      passed,
      rows,
      reason: passed === null ? 'There was no time left for it.' : null,
    })
    const change = {
      ...session.change!,
      checks: [
        check('id', true, 0),
        check('item', false, 2),
        check('day', null, null),
      ],
    }
    const { container } = show({ session: { ...session, change } })
    expect(screen.getByText('1 check passed.')).toBeTruthy()
    expect(screen.getByText(/1 of 3 checks failed/)).toBeTruthy()
    expect(screen.getByText('item is unique: 2 rows break this')).toBeTruthy()
    expect(screen.getByText(/1 check did not run.*no time left/)).toBeTruthy()
    expect((await axe(container)).violations).toEqual([])
  })

  it('offers a model for a table that nothing updates', async () => {
    const onTable = vi.fn()
    const change = {
      ...session.change!,
      kind: 'create_table',
      query: 'SELECT 1',
    }
    render(
      <KeepBar
        queries={
          {
            tab: {
              id: 't',
              name: 'Query 1',
              sql: '',
              mode: 'results',
              session: { ...session, change },
            },
          } as Queries
        }
        onTable={onTable}
      />,
    )
    await userEvent.click(
      screen.getByRole('button', { name: 'Make it a model' }),
    )
    expect(onTable).toHaveBeenCalled()
  })

  it('goes back to the version before', async () => {
    versions.mockResolvedValue({
      env: 'prod',
      nessie_ref: 'main',
      table_name: 'raw.orders',
      metadata_location: 'at-33',
      current_snapshot_id: '33',
      items: [version('33'), version('27')],
    })
    goBack.mockResolvedValue({})
    show({ session })
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: /version before/ }))
    expect(versions).toHaveBeenCalledWith({
      data: { env: 'prod', table: 'raw.orders' },
    })
    await user.click(await screen.findByRole('checkbox'))
    await user.click(screen.getByRole('button', { name: 'Go back' }))
    expect(goBack.mock.calls[0]?.[0].data).toMatchObject({
      table_name: 'raw.orders',
      snapshot_id: '27',
      expected_metadata_location: 'at-33',
    })
    await user.click(
      (await screen.findAllByRole('button', { name: 'Close' }))[0],
    )
    expect(invalidate).toHaveBeenCalled()
  })

  it('says so when the version before is gone', async () => {
    versions.mockResolvedValue({ items: [version('33')] })
    show({ session })
    await userEvent.click(screen.getByRole('button', { name: /before/ }))
    expect(await screen.findByText(/no longer kept/)).toBeTruthy()
  })

  it('brings a dropped table back', async () => {
    const change = { ...session.change!, kind: 'drop_table', drop_id: 'c4' }
    show({
      session: { ...session, change: { ...change, version_before: null } },
    })
    const user = userEvent.setup()
    const button = () =>
      screen.getByRole('button', { name: 'Bring the table back' })
    undrop.mockRejectedValueOnce(new Error('There is a table of that name.'))
    await user.click(button())
    expect(await screen.findByText(/table of that name/)).toBeTruthy()
    undrop.mockResolvedValueOnce({ env: 'prod', table: 'raw.orders' })
    await user.click(button())
    expect(undrop).toHaveBeenLastCalledWith({
      data: { env: 'prod', table: 'raw.orders', drop_id: 'c4' },
    })
    expect(await screen.findByText(/is back, with its rows/)).toBeTruthy()
    expect(screen.queryByRole('button')).toBeNull()
    expect(invalidate).toHaveBeenCalled()
  })

  it('offers no way back where there is none', () => {
    show({ session: { ...session, warning: null, change: null } })
    expect(screen.queryByRole('button')).toBeNull()
  })
})

it('says what is not in the rows', async () => {
  const { container } = show({
    session: {
      ...session,
      said: null,
      change: null,
      warning: '1 text has no answer, and NULL instead.',
      result: {
        columns: [{ name: 'topic', type: 'varchar' }],
        rows: [{ topic: null }],
        has_more: false,
      },
    },
  })
  expect(screen.getByText(/1 text has no answer/)).toBeTruthy()
  expect((await axe(container)).violations).toEqual([])
})

it('says whether SQL can change anything here', () => {
  const { unmount } = show({})
  expect(screen.getByText(/can also change the tables/)).toBeTruthy()
  unmount()
  show({}, false)
  expect(screen.getByText(/only reads/)).toBeTruthy()
  cleanup()
  const queries = {
    tab: { id: 't', name: 'Query 1', sql: '', mode: 'results' },
    isPending: false,
    show: vi.fn(),
  } as unknown as Queries
  const bar = (canWrite: boolean) => (
    <AnswerBar
      queries={queries}
      engine="Trino"
      canExplain={false}
      canWrite={canWrite}
    />
  )
  const { container, rerender } = render(bar(true))
  expect(container.textContent).not.toContain('only reads')
  rerender(bar(false))
  expect(container.textContent).toContain('only reads')
})
