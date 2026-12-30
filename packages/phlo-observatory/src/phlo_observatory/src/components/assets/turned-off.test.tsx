// @vitest-environment jsdom
/** Checks that tables and jobs are turned off and on where they show, and what the pages then say. */
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import { about, detail, listed, onMap, page } from '@/lib/table.fixture'
import { freshness } from '@/lib/table-facts'
import { TurnedOff } from '@/components/jobs/turned-off'
import { JobView } from '@/components/jobs/job'
import { JobActions } from '@/components/jobs/job-actions'
import { LateAfterOf } from './late-after'
import { OldInputs } from './turned-off'
import { TableActions, TableBody, TableDialogs } from './view'
import type * as React from 'react'
import type { TableView } from './view'

const fakes = vi.hoisted(() => ({
  save: vi.fn(),
  invalidate: vi.fn(),
  navigate: vi.fn(),
  tables: vi.fn(),
  allowed: { value: true },
}))
vi.mock('@/lib/data/api/assistant', async (original) => ({
  ...(await original()),
  saveTurnedOff: fakes.save,
}))
vi.mock('@/lib/data/api/tables', async (original) => ({
  ...(await original()),
  getTables: fakes.tables,
}))
vi.mock('@/lib/data/api/issues', () => ({ getTrackers: () => null }))
vi.mock('@/lib/use-read', () => ({
  useRead: (_key: unknown, read: () => unknown) => ({
    value: read(),
    error: null,
    pending: false,
    failing: false,
  }),
}))
vi.mock('@/lib/use-started-runs', () => ({ useStartedRuns: () => vi.fn() }))
vi.mock('@/components/phlo/extension-slots', () => ({
  ExtensionSlots: () => null,
}))
vi.mock('@/components/tables/lists', () => ({ ListButton: () => null }))
vi.mock('@/components/assets/materialize-dialog', () => ({
  MaterializeDialog: () => null,
}))
vi.mock('@/components/assets/backfill-dialog', () => ({
  BackfillDialog: () => null,
}))
vi.mock('@/components/assets/add-audit-dialog', () => ({
  AddAuditDialog: () => null,
}))
vi.mock('@/components/phlo/action-availability', () => ({
  useActionPermission: () => ({ allowed: fakes.allowed.value, reason: null }),
}))
vi.mock('@tanstack/react-router', async (original) => ({
  ...(await original()),
  Link: ({ to, children }: { to: string; children: React.ReactNode }) => (
    <a href={to}>{children}</a>
  ),
  useNavigate: () => fakes.navigate,
  useRouter: () => ({ invalidate: fakes.invalidate }),
}))

beforeEach(() => {
  vi.resetAllMocks()
  fakes.allowed.value = true
  fakes.save.mockResolvedValue({ change: 'c-1', state: 'live' })
})
afterEach(cleanup)

const press = (name: string | RegExp) =>
  userEvent.click(screen.getByRole('button', { name }))
const sent = () => fakes.save.mock.lastCall?.[0].data
const closed = () =>
  waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())

const view = (off: boolean) =>
  ({
    kind: 'data',
    data: null,
    env: 'prod',
    jobs: [{ id: 'daily' }],
    asset: detail({ turned_off: off }),
  }) as unknown as TableView

it('asks before it turns a table off, and says what that means', async () => {
  const done = vi.fn()
  render(<TableDialogs page={view(false)} dialog="off" onClose={done} />)
  expect(screen.getByText('Turn this table off?')).toBeTruthy()
  expect(screen.getByText(/anyone can still read it/)).toBeTruthy()
  expect(await axe(document.body)).toHaveProperty('violations', [])
  await press('Turn off')
  await waitFor(() => expect(done).toHaveBeenCalledOnce())
  expect(sent()).toEqual({
    env: 'prod',
    asset_ids: ['dlt_sales_orders'],
    turned_off: true,
  })
  expect(fakes.invalidate).toHaveBeenCalledOnce()
})

it('offers no load of a table that is off, and the way back above it', async () => {
  render(
    <>
      <TableActions page={view(true)} onDialog={vi.fn()} />
      <TableBody page={view(true)} onTab={vi.fn()} onDialog={vi.fn()} />
    </>,
  )
  const load = screen.getByRole('button', { name: 'Update now' })
  expect([load.title, load.hasAttribute('disabled')]).toEqual([
    'It’s turned off.',
    true,
  ])
  expect(screen.getByText('It’s turned off.')).toBeTruthy()
  await press('Turn on: dlt_sales_orders')
  await press('Turn on')
  await closed()
  expect(sent()).toMatchObject({ turned_off: false })
})

it('shows the state and no button to someone who may not change it', () => {
  fakes.allowed.value = false
  render(<TableBody page={view(true)} onTab={vi.fn()} onDialog={vi.fn()} />)
  expect(screen.getByText('It’s turned off.')).toBeTruthy()
  expect(screen.queryByRole('button', { name: /Turn on/ })).toBeNull()
})

it('is not late, and nobody is asked when it would be', () => {
  const off = about({ table: listed({ state: 'off' }), next_at: null })
  expect(freshness(off, 'UTC', off.observed_at)).toMatchObject({
    tone: 'neutral',
    words: 'It’s turned off',
  })
  render(<LateAfterOf env="prod" about={off} />)
  expect(document.body.textContent).toBe('')
})

it('says so of a table that is built from one that is off', () => {
  const { rerender } = render(<OldInputs from={[onMap()]} />)
  expect(document.body.textContent).toBe('')
  rerender(<OldInputs from={[onMap({ state: 'off' })]} />)
  expect(document.body.textContent).toBe(
    'orders is turned off, so this table goes on with its last data.',
  )
})

const job = (off: Array<string>) =>
  ({
    env: 'prod',
    observed_at: '2026-12-22T12:00:00Z',
    schedules: [],
    runs: [],
    job: {
      id: 'daily',
      selected_assets: [['orders'], ['sales']],
      turned_off: off,
    },
  }) as unknown as React.ComponentProps<typeof JobActions>['page']

it('turns a whole job off and goes back to the list, since the job may be gone', async () => {
  render(<JobActions page={job(['sales'])} alone />)
  await press('Turn off')
  await userEvent.click(screen.getAllByRole('button', { name: 'Turn off' })[0])
  await closed()
  expect(sent()).toEqual({ env: 'prod', job_id: 'daily', turned_off: true })
  expect(fakes.navigate).toHaveBeenCalledWith({
    to: '/jobs',
    search: { env: 'prod' },
  })
})

it('does not run a job with nothing left in it', () => {
  render(<JobActions page={job(['orders', 'sales'])} alone />)
  expect(screen.getByRole('button', { name: 'Run' })).toHaveProperty(
    'disabled',
    true,
  )
  expect(screen.getByRole('button', { name: 'Turn on' })).toBeTruthy()
})

it('does not say that a schedule still starts a job that is off', () => {
  const off = job(['orders', 'sales'])
  const started = {
    ...off,
    schedules: [{ id: 'daily', kind: 'schedule', status: 'RUNNING' }],
    job: { ...off.job, name: 'Daily', owners: ['Sales'], domains: ['Sales'] },
  } as unknown as typeof off
  render(<JobView page={started} alone />)
  expect(screen.getByText('No, it’s turned off')).toBeTruthy()
  expect(
    screen.getByText('Nothing, while all that it updates is turned off.'),
  ).toBeTruthy()
  expect(screen.queryByRole('button', { name: /schedule/ })).toBeNull()
})

it('lists what is off below the jobs, to turn on together', async () => {
  fakes.tables.mockReturnValue(
    page({ items: [listed(), listed({ asset_id: 'raw/refunds' })] }),
  )
  render(<TurnedOff env="prod" seen="now" />)
  expect(screen.getByText('Turned off, 2')).toBeTruthy()
  await press('Turn all on: all 2')
  await press('Turn on')
  await closed()
  expect(sent()).toMatchObject({
    asset_ids: ['dlt_sales_orders', 'raw/refunds'],
    turned_off: false,
  })
})
