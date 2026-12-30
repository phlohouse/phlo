// @vitest-environment jsdom
/** Checks Home and Services: what needs someone in the list, and what was picked beside it. */
import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import { activity } from '@/lib/activity.fixture'
import { forgetReads } from '@/lib/use-read'
import { problem } from '@/lib/problem.fixture'
import { listed, page } from '@/lib/table.fixture'
import { Route as HomeRoute } from './_app/index'
import { Route as ServicesRoute } from './_app/services'
import type * as React from 'react'
import type { ObservatoryServiceList } from '@/lib/data/api/client'
import type { HostServices } from '@/lib/data/api/host'

const state = vi.hoisted(
  (): {
    navigate: ReturnType<typeof vi.fn>
    app: Record<string, unknown>
    data: Record<string, unknown>
    search: Record<string, unknown>
  } => ({ navigate: vi.fn(), app: {}, data: {}, search: {} }),
)
vi.mock('@tanstack/react-router', async (original) => ({
  ...(await original()),
  createFileRoute: () => (options: object) => ({
    options,
    useLoaderData: () => state.data,
    useSearch: () => state.search,
    useNavigate: () => state.navigate,
  }),
  getRouteApi: () => ({ useLoaderData: () => state.app }),
  useNavigate: () => state.navigate,
  useRouter: () => ({ invalidate: vi.fn() }),
  useRouterState: () => 1,
  Link: ({ to, children }: { to: string; children: React.ReactNode }) => (
    <a href={to}>{children}</a>
  ),
}))
const read = vi.hoisted(() => ({
  getSemanticByDay: vi.fn(),
  getTables: vi.fn(),
  getActivityRuns: vi.fn(),
  getAlerts: vi.fn(),
  getBackups: vi.fn(),
}))
const never = vi.hoisted(() => () => new Promise(() => undefined))
vi.mock('@/lib/data/api/activity', async (original) => ({
  ...(await original()),
  getReason: never,
  getActivityRuns: read.getActivityRuns,
  getActivityLogs: () =>
    Promise.resolve({ entries: [], file_lines: ['first', 'second'] }),
}))
vi.mock('@/lib/data/api/semantic', () => ({
  getSemanticByDay: read.getSemanticByDay,
}))
vi.mock('@/lib/data/api/tables', async (original) => ({
  ...(await original()),
  getTables: read.getTables,
}))
vi.mock('@/lib/data/api/host', async (original) => ({
  ...(await original()),
  getAlerts: read.getAlerts,
}))
vi.mock('@/lib/data/api/backups', async (original) => ({
  ...(await original()),
  getBackups: read.getBackups,
}))
vi.mock('@/components/phlo/action-availability', () => ({
  useActionPermission: () => ({ allowed: true }),
}))

const service = (
  id: string,
  more: Partial<ObservatoryServiceList['items'][number]> = {},
): ObservatoryServiceList['items'][number] => ({
  id,
  status: 'healthy',
  observed_at: new Date().toISOString(),
  response_time_seconds: 0.01,
  ...more,
})
const onHost = (
  name: string,
  more: Partial<HostServices['items'][number]> = {},
): HostServices['items'][number] => ({
  service: name,
  running: true,
  mark: 'ok',
  about: null,
  since: null,
  memory_bytes: 100,
  memory_limit_bytes: 1000,
  close_to_limit: false,
  cpu_percent: null,
  needs: [],
  stopped: false,
  can_stop: true,
  carries_pages: false,
  history: [],
  ...more,
})
const services = [
  service('trino'),
  service('postgres', {
    status: 'unhealthy',
    detail: 'connection refused',
  }),
  service('minio'),
]
const seen = {
  seen_at: null,
  items: [
    onHost('trino', { needs: ['postgres'] }),
    onHost('minio', { memory_bytes: 950, close_to_limit: true }),
  ],
}

const load = (rows: number, checks_failed = 0) => ({
  run_id: `run-${rows}`,
  state: 'worked' as const,
  at: '2026-12-22T06:00:00Z',
  rows,
  rows_after: null,
  usual_rows: rows === 12 ? { low: 90, high: 92 } : { low: rows, high: rows },
  unusual: rows === 12,
  checks_passed: 3,
  checks_failed,
})
const metric = (name: string, values: Array<number>, said?: string) => ({
  name,
  label: name,
  description: null,
  days: values.map((value, index) => ({ day: `2026-12-2${index}`, value })),
  said: said ?? null,
})
const byDay = (metrics: Array<ReturnType<typeof metric>>, total = 6) => ({
  found: {
    env: 'prod',
    total,
    today: '2026-12-25',
    counted_at: '2026-12-25T06:00:00Z',
    metrics,
    splits: metrics.length
      ? [
          {
            metric: 'Revenue',
            label: 'Revenue',
            dimension: 'customers__city',
            dimension_label: null,
            since: '2026-12-15',
            until: '2026-12-21',
            parts: [
              { name: 'Leeds', value: 30.5 },
              { name: 'York', value: 20 },
              { name: 'Hull', value: 10 },
            ],
          },
        ]
      : [],
  },
})

beforeEach(() => {
  vi.clearAllMocks()
  forgetReads()
  vi.stubGlobal('matchMedia', () => ({
    matches: false,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }))
  read.getSemanticByDay.mockResolvedValue(
    byDay([
      metric('Revenue', [100.5, 50.25]),
      metric('Orders', [], 'There is no such column.'),
    ]),
  )
  read.getTables.mockResolvedValue(
    page({
      items: [
        listed({ asset_id: 'steady', loads: [9, 9, 9, 9].map((n) => load(n)) }),
        listed({
          asset_id: 'short',
          loads: [load(90), load(91), load(92), load(12, 1)],
        }),
      ],
    }),
  )
  read.getActivityRuns.mockResolvedValue({
    env: 'prod',
    total: 1,
    items: [
      {
        run_id: 'run-1',
        job_id: 'orders',
        state: 'worked',
        created_at: '2026-12-22T06:00:00Z',
        started_at: null,
        duration_seconds: 38,
        tables: ['steady'],
        table_count: 1,
        domains: ['Sales'],
      },
    ],
    next_cursor: null,
  })
  read.getAlerts.mockResolvedValue({
    on: false,
    to: null,
    by_hand: false,
    away: false,
    observatory: false,
  })
  read.getBackups.mockResolvedValue({
    result: { backups: [], schedule: { state: 'off' } },
  })
  localStorage.clear()
  state.search = { env: 'prod' }
  state.app = { env: 'prod', activity: activity(), services }
  state.data = {
    approvals: [],
    solved: [],
    upcoming: null,
    seen,
    host: null,
    now: new Date().toISOString(),
  }
})
afterEach(cleanup)

const show = (route: { options: { component?: React.ComponentType } }) => {
  const Page = route.options.component
  if (!Page) throw new Error('The page is missing')
  return render(
    <main>
      <Page />
    </main>,
  )
}
const wentTo = () =>
  state.navigate.mock.lastCall?.[0].search(state.search) as {
    pick?: string
  }

describe('Home', () => {
  it('lists each problem once, with the services that need someone', async () => {
    const { container } = show(HomeRoute)
    const list = screen.getByRole('list', { name: 'Needs someone' })
    expect(
      [...list.children].map((line) => line.querySelector('button')?.title),
    ).toEqual([
      'shop-db did not answer',
      'The column clicks is missing',
      expect.stringContaining('postgres'),
      expect.stringContaining('minio'),
    ])
    expect(await axe(container)).toHaveProperty('violations', [])
    await userEvent.click(
      screen.getByRole('button', { name: 'The column clicks is missing' }),
    )
    expect(wentTo().pick).toBe('reason:clicks')
  })

  it('lists what else needs someone once, with who is on it', () => {
    const maya = { id: 'maya', name: 'Maya Lin', you: false }
    state.app = {
      ...state.app,
      problems: [
        // Its reason is in the list already, and says more.
        problem({
          id: 'load',
          kind: 'load',
          reason_id: 'shop-db',
          taker: maya,
        }),
        problem(),
        ...Array.from({ length: 24 }, (_, index) =>
          problem({ id: `check-${index}`, kind: 'check', title: 'Is null' }),
        ),
      ],
    }
    show(HomeRoute)
    const list = screen.getByRole('list', { name: 'Needs someone' })
    const [first] = list.children
    expect(first.textContent).toContain('shop-db did not answer')
    expect(first.textContent).toContain('ML')
    expect(screen.getAllByText('Refunds look doubled')).toHaveLength(1)
    expect(screen.getAllByText('Is null')).toHaveLength(19)
    expect(screen.getByRole('button', { name: 'Show 5 more' })).toBeTruthy()
  })

  it('says so when nothing needs anyone', () => {
    state.app = {
      env: 'prod',
      services: [service('trino')],
      activity: activity({
        reasons: [],
        tables: { ...activity().tables, stopped: 0, late: 0 },
      }),
    }
    state.data = { ...state.data, seen: { seen_at: null, items: [] } }
    show(HomeRoute)
    expect(screen.queryByRole('list', { name: 'Needs someone' })).toBeNull()
  })

  it('shows the metrics, the loads and the runs of the last day', async () => {
    state.search = { env: 'prod', pick: 'day' }
    const { container } = show(HomeRoute)
    expect(await screen.findByText('50.25')).toBeTruthy()
    expect(screen.getByText('Down 50% on the day before')).toBeTruthy()
    expect(screen.getByText(/There is no such column/)).toBeTruthy()
    expect(screen.getByRole('link', { name: 'All 6' })).toBeTruthy()
    expect(screen.getByRole('list', { name: 'Revenue by city' })).toBeTruthy()
    const loads = await screen.findByRole('table', { name: 'What was loaded' })
    expect(
      [...loads.querySelectorAll('tbody tr')].map((row) => row.textContent),
    ).toEqual([
      expect.stringMatching(/short.*12 rows, usually 90 to 92.*1 failed/),
      expect.stringMatching(/steady.*9 rows, as always.*3 passed/),
    ])
    expect(await screen.findByText('38 s')).toBeTruthy()
    expect(await axe(container)).toHaveProperty('violations', [])
  })

  /** A computer whose disk is nearly full. */
  const nearlyFull = (mark: 'warn' | 'bad') => {
    const fine = { mark: 'ok' as const }
    return {
      seen_at: null,
      mark,
      machines: [
        {
          id: 'computer',
          mark,
          cores: 8,
          memory: { ...fine, used_bytes: null, total_bytes: null },
          processor: { ...fine, percent: 7 },
          disks: [
            {
              id: 'project',
              mark,
              total_bytes: 1e12,
              free_bytes: 4e10,
            },
          ],
          history: [
            {
              at: '2026-12-22T11:00:00Z',
              memory_bytes: null,
              cpu_percent: 6,
              free_bytes: {},
            },
          ],
        },
      ],
    }
  }

  it('says what the computer is running out of', async () => {
    state.app = {
      ...state.app,
      activity: activity({ reasons: [] }),
      services: [service('trino')],
      health: nearlyFull('warn'),
    }
    state.data = { ...state.data, seen: { seen_at: null, items: [] } }
    const { container } = show(HomeRoute)
    const title = 'The disk of the lakehouse’s computer is nearly full'
    // It needs someone, so what to do about it is beside the list already.
    expect(
      screen.getByRole('button', { name: title }).getAttribute('aria-current'),
    ).toBe('true')
    expect(screen.getByText(/Loads fail when nothing is left/)).toBeTruthy()
    const lines = screen.getByRole('list', { name: 'The lakehouse’s computer' })
    expect(lines.textContent).toMatch(/Memory.*Not known.*Processor.*Disk/)
    expect(await axe(container)).toHaveProperty('violations', [])
  })

  it('says so in a new project too', () => {
    const none = activity({ reasons: [], running: [] })
    state.app = {
      ...state.app,
      activity: { ...none, tables: { ...none.tables, total: 0 } },
      services: [service('trino')],
      health: nearlyFull('bad'),
    }
    show(HomeRoute)
    expect(screen.getByText('New project')).toBeTruthy()
    expect(screen.getByText('All services running')).toBeTruthy()
    expect(
      screen.getByText('The disk of the lakehouse’s computer is nearly full'),
    ).toBeTruthy()
  })

  it('does not say that all services run when someone stopped one', () => {
    const none = activity({ reasons: [], running: [] })
    state.app = {
      ...state.app,
      activity: { ...none, tables: { ...none.tables, total: 0 } },
      services: [
        service('trino'),
        service('minio', { status: 'inactive', reason: 'stopped' }),
      ],
    }
    show(HomeRoute)
    expect(screen.getByText('1 service stopped')).toBeTruthy()
  })

  it('leaves the metrics out for someone who may not query', async () => {
    state.search = { env: 'prod', pick: 'day' }
    read.getSemanticByDay.mockResolvedValue({ found: null })
    show(HomeRoute)
    await screen.findByRole('table', { name: 'What was loaded' })
    expect(screen.queryByText('Your metrics')).toBeNull()
  })

  it('suggests what a project still lacks, and turns alerts on', async () => {
    const { tables } = activity()
    state.app = {
      ...state.app,
      activity: activity({ tables: { ...tables, without_description: 7 } }),
    }
    show(HomeRoute)
    expect(await screen.findByText('There is no backup yet')).toBeTruthy()
    expect(screen.getByText('7 tables have no description')).toBeTruthy()
    await userEvent.click(
      await screen.findByRole('button', { name: 'Turn alerts on' }),
    )
    expect(screen.getByRole('dialog')).toBeTruthy()
  })

  it.each([
    ['a project with tables', 3],
    ['a new project', 0],
  ])('opens what turns alerts on for a link, in %s', async (_name, total) => {
    const now = activity(total ? {} : { reasons: [], running: [] })
    state.app = {
      ...state.app,
      activity: { ...now, tables: { ...now.tables, total } },
    }
    state.search = { env: 'prod', ask: 'alerts' }
    show(HomeRoute)
    expect(screen.queryByText('New project') === null).toBe(total > 0)
    expect(
      await screen.findByRole('dialog', {
        name: 'Tell me when something goes wrong',
      }),
    ).toBeTruthy()
  })
})

describe('Services', () => {
  it('starts with the one that needs someone', async () => {
    const { container } = show(ServicesRoute)
    expect(screen.getByText('1 of 3 working')).toBeTruthy()
    const names = screen
      .getAllByRole('row')
      .slice(1)
      .map((row) => row.querySelector('button')?.textContent)
    expect(names).toEqual(['postgres', 'trino', 'minio'])
    expect(
      screen
        .getByRole('button', { name: 'postgres' })
        .getAttribute('aria-current'),
    ).toBe('true')
    expect(screen.getByText('Low on memory')).toBeTruthy()
    expect(screen.getByText('95%')).toBeTruthy()
    expect(await axe(container)).toHaveProperty('violations', [])
  })

  it('shows the end of the file of a service whose lines nothing learns', async () => {
    state.search = { env: 'prod', pick: 'trino' }
    show(ServicesRoute)
    const log = await screen.findByRole('list', { name: 'Log of trino' })
    expect([...log.children].map((line) => line.textContent)).toEqual([
      'second',
      'first',
    ])
  })
  /** A lake where someone stopped the query engine and the store it needs. */
  const lake = () => {
    state.app = {
      ...state.app,
      services: [
        service('dagster'),
        service('postgres'),
        // Its check has not run since.
        service('trino', { status: 'unhealthy', detail: 'connection refused' }),
        service('minio', { status: 'inactive', reason: 'stopped' }),
        service('dashboards'),
        service('elsewhere', { status: 'inactive', reason: 'stopped' }),
      ],
    }
    state.data = {
      ...state.data,
      host: { helper: { running: true, version: '1' }, items: [] },
      seen: {
        seen_at: null,
        items: [
          onHost('dagster', { needs: ['postgres'] }),
          onHost('postgres', { can_stop: false, carries_pages: true }),
          onHost('trino', {
            running: false,
            mark: 'off',
            stopped: true,
            can_stop: false,
            needs: ['minio'],
          }),
          onHost('minio', {
            running: false,
            mark: 'off',
            stopped: true,
            can_stop: false,
          }),
          onHost('dashboards', { needs: ['dagster'] }),
        ],
      },
    }
  }
  const buttons = () =>
    ['Start', 'Stop', 'Restart'].filter((name) =>
      screen.queryByRole('button', { name }),
    )

  it('stops a service once it said what needs it', async () => {
    lake()
    state.search = { env: 'prod', pick: 'dagster' }
    show(ServicesRoute)
    expect(screen.getByText('3 of 6 working, 3 stopped')).toBeTruthy()
    expect(buttons()).toEqual(['Stop', 'Restart'])
    await userEvent.click(screen.getByRole('button', { name: 'Stop' }))
    const dialog = screen.getByRole('dialog')
    expect(dialog.textContent).toMatch(/stays stopped until someone starts it/)
    expect(dialog.textContent).toMatch(
      /dashboards needs it\. What it does with it waits/,
    )
    expect(dialog.textContent).toMatch(/phlo services stop --service dagster/)
    expect(screen.getByRole('button', { name: 'Stop dagster' })).toBeTruthy()
    expect(await axe(dialog)).toHaveProperty('violations', [])
  })

  it('starts a stopped one with what it needs, and calls it stopped', async () => {
    lake()
    state.search = { env: 'prod', pick: 'trino' }
    show(ServicesRoute)
    expect(screen.queryByText(/onnection refused/)).toBeNull()
    expect(screen.getAllByText('Stopped').length).toBeGreaterThan(2)
    expect(buttons()).toEqual(['Start'])
    await userEvent.click(screen.getByRole('button', { name: 'Start' }))
    const dialog = screen.getByRole('dialog')
    expect(dialog.textContent).toMatch(/minio starts too, because trino needs/)
    expect(dialog.textContent).toMatch(/phlo services start --service trino/)
  })

  it('does not stop what the pages need', () => {
    lake()
    state.search = { env: 'prod', pick: 'postgres' }
    show(ServicesRoute)
    expect(buttons()).toEqual(['Restart'])
    expect(screen.getByText(/These pages need it/)).toBeTruthy()
  })

  it('trusts the computer when a stopped one runs again', () => {
    state.app = {
      ...state.app,
      services: [service('trino', { status: 'inactive', reason: 'stopped' })],
    }
    state.data = {
      ...state.data,
      seen: { seen_at: null, items: [onHost('trino', { mark: 'warn' })] },
    }
    show(ServicesRoute)
    expect(screen.getAllByText('Starting').length).toBeGreaterThan(0)
    expect(screen.queryByText('Stopped')).toBeNull()
  })

  it('changes nothing for someone who may not', () => {
    lake()
    state.data = { ...state.data, host: null }
    state.search = { env: 'prod', pick: 'dagster' }
    show(ServicesRoute)
    expect(buttons()).toEqual([])
  })
})
