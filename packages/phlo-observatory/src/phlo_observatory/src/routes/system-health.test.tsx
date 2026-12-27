// @vitest-environment jsdom
/** Checks the System health page: every machine in the list, and what was picked beside it. */
import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import { navBadges } from '@/components/phlo/nav-badges'
import { Route } from './_app/system-health'
import type * as React from 'react'
import type { HostHealth, HostServices } from '@/lib/data/api/host'

const state = vi.hoisted(
  (): {
    navigate: ReturnType<typeof vi.fn>
    data: Record<string, unknown>
    search: Record<string, unknown>
  } => ({ navigate: vi.fn(), data: {}, search: {} }),
)
vi.mock('@tanstack/react-router', async (original) => ({
  ...(await original()),
  createFileRoute: () => (options: object) => ({
    options,
    useLoaderData: () => state.data,
    useSearch: () => state.search,
  }),
  getRouteApi: () => ({ useRouteContext: () => ({}), useLoaderData: vi.fn() }),
  useNavigate: () => state.navigate,
  useRouter: () => ({ invalidate: vi.fn() }),
  useRouterState: () => 1,
  useRouteContext: () => ({}),
  Link: ({ to, children }: { to: string; children: React.ReactNode }) => (
    <a href={to}>{children}</a>
  ),
}))

const GB = 1024 ** 3
const now = '2026-12-25T09:10:00Z'
const health: HostHealth = {
  seen_at: now,
  mark: 'bad',
  machines: [
    {
      id: 'computer',
      mark: 'ok',
      cores: 8,
      memory: { total_bytes: 16 * GB, used_bytes: 6 * GB, mark: 'ok' },
      processor: { percent: 25, mark: 'ok' },
      disks: [
        { id: 'project', total_bytes: 500e9, free_bytes: 200e9, mark: 'ok' },
      ],
      history: [],
    },
    {
      id: 'containers',
      mark: 'bad',
      cores: 4,
      memory: { total_bytes: 8 * GB, used_bytes: 6 * GB, mark: 'ok' },
      processor: { percent: 40, mark: 'ok' },
      disks: [
        { id: 'containers', total_bytes: 60e9, free_bytes: 1e9, mark: 'bad' },
      ],
      history: [
        {
          at: '2026-12-25T08:00:00Z',
          memory_bytes: 7 * GB,
          cpu_percent: 80,
          free_bytes: { containers: 9e9 },
        },
        {
          at: '2026-12-25T09:00:00Z',
          memory_bytes: 6 * GB,
          cpu_percent: null,
          free_bytes: { containers: 1e9 },
        },
      ],
    },
  ],
}
const service = (name: string, memory: number, cpu: number | null) => ({
  service: name,
  running: true,
  mark: 'ok' as const,
  about: null,
  since: null,
  memory_bytes: memory,
  memory_limit_bytes: null,
  close_to_limit: false,
  cpu_percent: cpu,
  needs: [],
  stopped: false,
  can_stop: true,
  carries_pages: false,
  history: [],
})
const services: HostServices = {
  seen_at: now,
  items: [service('postgres', GB, null), service('trino', 3 * GB, 120)],
}

const Page = Route.options.component as React.ComponentType
const show = (search: object = {}, data: object = {}) => {
  state.search = { env: 'dev', ...search }
  state.data = {
    health,
    services,
    host: { helper: { running: true, version: '1' }, items: [] },
    now,
    ...data,
  }
  return render(<Page />)
}
beforeEach(() => state.navigate.mockReset())
afterEach(cleanup)

const uses = () =>
  within(screen.getByRole('list', { name: 'What uses it now' }))
    .getAllByRole('listitem')
    .map((row) => row.textContent)

it('shows both machines, and opens at what runs short', async () => {
  const { container } = show()
  expect(
    screen.getByRole('list', { name: 'The lakehouse’s computer' }),
  ).toBeTruthy()
  expect(screen.getByRole('alert').textContent).toContain('nearly full')
  expect(screen.getByText('8 GB more in use')).toBeTruthy()
  expect((await axe(container)).violations).toEqual([])
  await userEvent.click(screen.getAllByRole('button', { name: 'Memory' })[1])
  expect(state.navigate).toHaveBeenCalledOnce()
})

it('says which services use the memory, and what is not theirs', () => {
  show({ pick: 'containers.memory' })
  expect(uses()).toEqual([
    'trino3.0 GB',
    'postgres1.0 GB',
    'Everything else2.0 GB',
  ])
  expect(screen.getByText('7.0 GB')).toBeTruthy()
})

it('counts a service in shares of the whole processor', () => {
  show({ pick: 'containers.processor' })
  expect(uses()).toEqual(['trino30%', 'Everything else10%'])
})

it('says that the services are not on the computer itself', () => {
  show({ pick: 'computer.memory' })
  expect(screen.getByText(/are on the containers’ machine/)).toBeTruthy()
})

it('says how to start the helper when nobody looks', () => {
  const nothing = { seen_at: null, mark: 'unknown', machines: [] }
  show({}, { health: nothing, host: { helper: { running: false }, items: [] } })
  expect(screen.getByText(/phlo helper start/)).toBeTruthy()
  cleanup()
  show({}, { health: nothing, host: null })
  expect(screen.getByText('Nothing is known yet')).toBeTruthy()
})

it('puts a number beside the page in the menu', () => {
  expect(navBadges(null, [], health, 0).lakehouse).toEqual([
    {
      count: 1,
      tone: 'bad',
      says: 'The disk of the containers is nearly full',
      page: '/system-health',
    },
  ])
  expect(navBadges(null, null, null, 0)).toEqual({
    home: [],
    runs: [],
    lakehouse: [],
  })
  expect(navBadges(null, null, null, 2).home).toEqual([
    {
      count: 2,
      tone: 'warn',
      says: '2 agent requests to decide about',
      page: '/requests',
    },
  ])
})
