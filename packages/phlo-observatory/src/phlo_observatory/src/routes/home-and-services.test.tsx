// @vitest-environment jsdom
/** Checks Home and Services: what needs someone in the list, and what was picked beside it. */
import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import { activity } from '@/lib/activity.fixture'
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
const never = vi.hoisted(() => () => new Promise(() => undefined))
vi.mock('@/lib/data/api/activity', async (original) => ({
  ...(await original()),
  getReason: never,
  getActivityLogs: () =>
    Promise.resolve({ entries: [], file_lines: ['first', 'second'] }),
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

beforeEach(() => {
  vi.clearAllMocks()
  localStorage.clear()
  state.search = { env: 'prod' }
  state.app = { env: 'prod', activity: activity(), services }
  state.data = {
    approvals: [],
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
})
