// @vitest-environment jsdom
/** Checks the parts of a table's page as people meet them. */
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import { about, detail, listed, tableMap } from '@/lib/table.fixture'
import { ChecksTab } from './checks'
import { HistoryTab } from './history'
import { OverviewTab, later } from './overview'
import { DataTab } from './rows'
import type * as React from 'react'
import type { AssetPreview, AssetSnapshots } from '@/lib/data/api/assets'

const api = vi.hoisted(() => ({
  getAssetPreview: vi.fn(),
  rollbackAssetSnapshot: vi.fn(),
}))
vi.mock('@/lib/data/api/assets', async (original) => ({
  ...(await original()),
  ...api,
}))
vi.mock('@tanstack/react-router', async (original) => ({
  ...(await original()),
  Link: ({ to, children }: { to: string; children: React.ReactNode }) => (
    <a href={to}>{children}</a>
  ),
}))

beforeEach(() => {
  sessionStorage.clear()
  vi.resetAllMocks()
})
afterEach(cleanup)

const rows = (more: Partial<AssetPreview> = {}): AssetPreview => ({
  env: 'prod',
  nessie_ref: 'main',
  sql: 'select 1',
  columns: [
    { name: 'id', type: 'bigint' },
    { name: 'name', type: 'varchar' },
    { name: 'amount', type: 'double' },
    { name: '_phlo_run_id', type: 'varchar' },
  ],
  rows: [
    { id: 1, name: 'first', amount: 5, _phlo_run_id: 'r' },
    { id: 2, name: 'second', amount: 10, _phlo_run_id: 'r' },
  ],
  has_more: false,
  ...more,
})

const noChecks = {
  env: 'prod',
  history: { status: 'complete' as const, unverifiable_checks: [] },
  definitions: [],
  executions: [],
}
const extras = (preview: Promise<AssetPreview> = Promise.resolve(rows())) => ({
  rows: later(preview),
  checks: later(Promise.resolve(noChecks)),
  files: later(Promise.resolve(null)),
  map: later(Promise.resolve(tableMap())),
  access: null,
})
async function overview(props: Partial<Parameters<typeof OverviewTab>[0]>) {
  // Awaited, so that the answers behind the page arrive.
  return act(() =>
    Promise.resolve(
      render(
        <OverviewTab
          asset={detail()}
          about={about()}
          extras={extras()}
          env="prod"
          jobs={[]}
          onAddCheck={null}
          {...props}
        />,
      ),
    ),
  )
}

describe('Overview', () => {
  it('shows the rows without the columns that tools keep, and as bars', async () => {
    const { container } = await overview({})
    const grid = await screen.findByRole('table')
    expect(within(grid).getByText('second')).toBeTruthy()
    expect(within(grid).queryByText('_phlo_run_id')).toBeNull()
    expect(screen.getByText(/1 more column/)).toBeTruthy()
    expect(await axe(container)).toHaveProperty('violations', [])
    await userEvent.click(
      screen.getByRole('button', { name: 'See as a chart' }),
    )
    expect(screen.getByRole('figure').textContent).toContain(
      'amount for each name',
    )
  })

  it('keeps the rest of the page when the rows cannot be read', async () => {
    await overview({
      extras: extras(
        Promise.reject(new Error('The query engine is starting.')),
      ),
    })
    expect(await screen.findByText(/The query engine is starting/)).toBeTruthy()
    expect(screen.getByText('Who looks after it?')).toBeTruthy()
  })

  it('explains an empty table that has never loaded', async () => {
    await overview({
      about: about({
        table: listed({ state: 'never_loaded', updated_at: null }),
      }),
    })
    expect(screen.getByText(/Its rows show up here once/)).toBeTruthy()
  })
})

describe('Data', () => {
  it('shows only the answer to the last search', async () => {
    const answers: Array<(value: AssetPreview) => void> = []
    api.getAssetPreview.mockImplementation(
      () => new Promise((resolve) => answers.push(resolve)),
    )
    render(<DataTab asset={detail()} first={rows()} hidden={null} />)
    const box = screen.getByPlaceholderText('Find a row')
    for (const [index, text] of ['f', 'fi'].entries()) {
      fireEvent.change(box, { target: { value: text } })
      await waitFor(() => expect(answers).toHaveLength(index + 1))
    }
    expect(api.getAssetPreview.mock.lastCall?.[0].data).toMatchObject({
      find: 'fi',
    })
    await act(() => {
      answers[1](rows({ rows: [{ id: 1, name: 'first', amount: 5 }] }))
      answers[0](rows())
    })
    expect(await screen.findByText(/1 row that match|1 row/)).toBeTruthy()
    expect(screen.queryByText('second')).toBeNull()
  })

  it('tells a hidden value from an empty one', () => {
    render(
      <DataTab
        asset={detail()}
        first={rows({ rows: [{ id: 1, name: null, amount: null }] })}
        hidden={{
          masks: new Map([['amount', 'NULL']]),
          rows: false,
          policy: {
            table: 't',
            catalog: null,
            users: ['a'],
            except_users: null,
            column_masks: [{ column: 'amount', mask: 'NULL' }],
            row_filter: null,
          },
        }}
      />,
    )
    const cells = screen.getAllByRole('cell').map((cell) => cell.textContent)
    expect(cells.filter((text) => text.trim() === 'Hidden')).toHaveLength(1)
    expect(cells).toContain('empty')
  })
})

const version = (id: string, at: string) => ({
  snapshot_id: id,
  timestamp_ms: Date.parse(at),
  operation: 'append',
  summary: { 'added-records': '40' },
})
const versions: AssetSnapshots = {
  env: 'prod',
  nessie_ref: 'main',
  table_name: 'raw.sales_orders',
  metadata_location: 's3://lake/metadata/2.json',
  current_snapshot_id: '2',
  items: [
    version('2', '2026-12-22T09:30:00Z'),
    version('1', '2026-12-21T09:30:00Z'),
  ],
}

describe('History', () => {
  it('goes back only after a yes, and tries again with the same key', async () => {
    api.rollbackAssetSnapshot.mockRejectedValueOnce(
      new Error('Someone loaded it meanwhile.'),
    )
    const onChanged = vi.fn()
    const { container } = render(
      <HistoryTab
        about={about()}
        versions={versions}
        env="prod"
        onChanged={onChanged}
      />,
    )
    expect(screen.getByText('In use now')).toBeTruthy()
    expect(await axe(container)).toHaveProperty('violations', [])
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Go back to this' }))
    const go = screen.getByRole('button', { name: 'Go back' })
    expect((go as HTMLButtonElement).disabled).toBe(true)
    await user.click(screen.getByRole('checkbox'))
    await user.click(go)
    expect((await screen.findByRole('alert')).textContent).toContain(
      'Someone loaded it meanwhile.',
    )
    api.rollbackAssetSnapshot.mockResolvedValueOnce({})
    await user.click(screen.getByRole('button', { name: 'Go back' }))
    expect(await screen.findByText(/^Done\./)).toBeTruthy()
    const [first, second] = api.rollbackAssetSnapshot.mock.calls.map(
      ([call]) => call.data,
    )
    expect(first).toMatchObject({
      snapshot_id: '1',
      expected_metadata_location: 's3://lake/metadata/2.json',
    })
    expect(second.idempotency_key).toBe(first.idempotency_key)
    await user.click(screen.getAllByRole('button', { name: 'Close' })[0])
    expect(onChanged).toHaveBeenCalledOnce()
  })

  it('offers no way back when the store keeps no versions', () => {
    render(
      <HistoryTab
        about={about()}
        versions={null}
        env="prod"
        onChanged={vi.fn()}
      />,
    )
    expect(screen.getByText('Nothing has happened to it yet')).toBeTruthy()
  })
})

describe('Checks', () => {
  it('shows a check that has not run as neither good nor bad', async () => {
    const { container } = render(
      <ChecksTab
        env="prod"
        addCheck={null}
        checks={{
          ...noChecks,
          definitions: [{ name: 'unique_id', description: null }],
        }}
      />,
    )
    expect(screen.getByText('Not run yet')).toBeTruthy()
    expect(await axe(container)).toHaveProperty('violations', [])
  })
})
