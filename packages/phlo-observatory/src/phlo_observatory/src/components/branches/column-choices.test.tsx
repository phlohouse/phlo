// @vitest-environment jsdom
/** Whose columns a merge takes: chosen for each table that both branches changed, and kept. */
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import { decideColumns, getBranchSchemaDiff } from '@/lib/data/api/branches'
import { forgetReads } from '@/lib/use-read'
import { ColumnChoices } from './column-choices'

vi.mock('@/lib/data/api/branches', () => ({
  decideColumns: vi.fn(),
  getBranchSchemaDiff: vi.fn(),
}))
vi.mock('@tanstack/react-router', () => ({ useRouterState: () => 1 }))
vi.mock('@/components/phlo/action-availability', () => ({
  useActionPermission: () => ({ allowed: true, reason: null }),
}))
afterEach(cleanup)

const field = (type: string) => ({
  field_id: 2,
  name: 'total',
  type,
  required: false,
  doc: null,
})
const differs = {
  name: 'total',
  source: field('double'),
  target: field('decimal(10, 2)'),
}
const columnsOf = (
  tables: Record<string, Array<unknown>>,
  loaded: Array<string> = [],
) =>
  vi.mocked(getBranchSchemaDiff).mockImplementation(({ data }) =>
    Promise.resolve({
      table_key: data.tableKey,
      columns: tables[data.tableKey],
      same_rows: !loaded.includes(data.tableKey),
    } as never),
  )
const ref = (name: string, hash: string) => ({
  env: 'prod',
  name,
  hash,
  type: 'BRANCH' as const,
  protected: name === 'main',
})
const decided = vi.fn()
const show = (tables: Array<string>) =>
  render(
    <ColumnChoices
      branch={ref('prod-fix', 'aaa')}
      target={ref('main', 'bbb')}
      tables={tables}
      onDecided={decided}
    />,
  )

beforeEach(() => {
  vi.resetAllMocks()
  forgetReads()
})

it('keeps a choice for every table, for these versions of the branches', async () => {
  columnsOf({ 'gold.sales': [differs], 'gold.orders': [differs] })
  const { container } = show(['gold.sales', 'gold.orders'])
  const mine = await screen.findAllByRole('radio', { name: /As in prod-fix/ })
  expect((await axe(container)).violations).toHaveLength(0)
  const keep = screen.getByRole<HTMLButtonElement>('button', { name: /Keep/ })
  await userEvent.type(screen.getByRole('textbox'), 'The shop sends doubles.')
  await userEvent.click(mine[0])
  expect(keep.disabled).toBe(true)
  await userEvent.click(screen.getAllByRole('radio', { name: /in main/ })[1])
  await userEvent.click(keep)
  await waitFor(() => expect(decided).toHaveBeenCalledOnce())
  expect(vi.mocked(decideColumns).mock.calls.map(([{ data }]) => data)).toEqual(
    [
      ['gold.sales', 'source'],
      ['gold.orders', 'target'],
    ].map(([tableKey, side]) =>
      expect.objectContaining({
        branch: 'prod-fix',
        target: 'main',
        sourceHash: 'aaa',
        targetHash: 'bbb',
        tableKey,
        columns: { total: side },
        reason: 'The shop sends doubles.',
      }),
    ),
  )
})

it('says why a choice did not count, and does not try the merge', async () => {
  columnsOf({ 'gold.sales': [differs] })
  vi.mocked(decideColumns).mockRejectedValue(new Error('A branch changed.'))
  show(['gold.sales'])
  await userEvent.click(await screen.findByRole('radio', { name: /in main/ }))
  await userEvent.type(screen.getByRole('textbox'), 'Main is right.')
  await userEvent.click(screen.getByRole('button', { name: /Keep/ }))
  expect(await screen.findByText('A branch changed.')).toBeTruthy()
  expect(decided).not.toHaveBeenCalled()
})

it('offers no choice of columns where both branches loaded rows', async () => {
  columnsOf({ 'gold.sales': [differs], 'gold.orders': [differs] }, [
    'gold.orders',
  ])
  show(['gold.sales', 'gold.orders'])
  expect(
    await screen.findByText(/have loaded rows into gold.orders since/),
  ).toBeTruthy()
  expect(screen.queryByRole('button', { name: /Keep/ })).toBeNull()
})
