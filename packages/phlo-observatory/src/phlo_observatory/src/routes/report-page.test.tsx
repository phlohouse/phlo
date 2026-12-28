// @vitest-environment jsdom
/** Checks what a reader of a report gets, and what only its author does. */
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import {
  buildReport,
  deleteReport,
  getReportPage,
} from '@/lib/data/api/reports'
import { getTableAbout } from '@/lib/data/api/tables'
import { report } from '@/lib/report.fixture'
import { forgetReads } from '@/lib/use-read'
import { Route } from './_app/reports/$name.index'
import type { TableAbout } from '@/lib/data/api/tables'
import type * as React from 'react'

const { state, navigate, invalidate } = vi.hoisted(() => ({
  state: { report: {}, now: '2026-06-14T10:00:00Z', search: {} },
  navigate: vi.fn(() => Promise.resolve()),
  invalidate: vi.fn(() => Promise.resolve()),
}))
vi.mock('@/lib/data/api/reports', () => ({
  buildReport: vi.fn(),
  deleteReport: vi.fn(),
  getReport: vi.fn(),
  getReportChoices: vi.fn(() =>
    Promise.resolve({ users: [], roles: [], destinations: [] }),
  ),
  getReportPage: vi.fn(),
  saveReport: vi.fn(),
}))
vi.mock('@/lib/data/api/tables', () => ({ getTableAbout: vi.fn() }))
vi.mock('@/lib/use-refresh', () => ({ useRefresh: vi.fn() }))
vi.mock('@/lib/time', async (original) => ({
  ...(await original()),
  useTimeZone: () => 'UTC',
}))
vi.mock('@/components/phlo/action-availability', () => ({
  useActionPermission: () => ({ allowed: true, reason: null }),
}))
vi.mock('@/components/phlo/page', () => ({
  PageHeader: (
    props: Record<'title' | 'meta' | 'actions', React.ReactNode>,
  ) => (
    <header>
      <h1>{props.title}</h1>
      {props.meta}
      {props.actions}
    </header>
  ),
  PageBody: ({ children }: { children: React.ReactNode }) => children,
}))
vi.mock('@tanstack/react-router', () => ({
  createFileRoute: () => (options: { component?: React.ComponentType }) => ({
    options,
    useLoaderData: () => state,
    useSearch: () => ({ env: 'prod', ...state.search }),
    useNavigate: () => navigate,
  }),
  Link: ({ children }: { children: React.ReactNode }) => (
    <a href="/">{children}</a>
  ),
  useRouter: () => ({ invalidate }),
  useRouterState: () => 0,
}))

const show = (...changes: Parameters<typeof report>) => {
  state.report = report(...changes)
  const Page = Route.options.component as React.ComponentType
  return render(<Page />)
}
const more = async (item: string) => {
  await userEvent.click(
    screen.getByRole('button', { name: 'More for this report' }),
  )
  await userEvent.click(await screen.findByRole('menuitem', { name: item }))
}

beforeEach(() => {
  vi.mocked(getReportPage).mockResolvedValue('<p>42</p>')
  vi.mocked(getTableAbout).mockResolvedValue({
    runs: [],
  } as Partial<TableAbout> as TableAbout)
})
afterEach(() => {
  cleanup()
  forgetReads()
  vi.clearAllMocks()
  state.search = {}
})

it('gives a reader the page and its PDF, and nothing to change', async () => {
  const { container } = show({
    text: null,
    digest: null,
    settings: null,
    summary: { can_edit: false, can_manage: false },
  })
  expect(await screen.findByTitle('Sales')).toHaveProperty(
    'srcdoc',
    '<p>42</p>',
  )
  expect(screen.getByRole('button', { name: 'PDF' })).toBeTruthy()
  expect(screen.queryByRole('button', { name: 'Share' })).toBeNull()
  expect(screen.queryByText('Edit')).toBeNull()
  expect(screen.queryByRole('button', { name: /More/ })).toBeNull()
  expect(getTableAbout).not.toHaveBeenCalled()
  // The page in the frame is the report's own.
  expect((await axe(container, { iframes: false })).violations).toEqual([])
})

it('does not tell a reader what is wrong with the file', () => {
  const problem = 'No table marts.secret'
  show({ summary: { can_edit: false, can_manage: false, problem } })
  expect(screen.queryByText(/marts.secret/)).toBeNull()
  expect(screen.getByText(/Its author can see why/)).toBeTruthy()
})

it('tells the author what is wrong with the file', () => {
  show({ summary: { problem: 'No table marts.secret' } })
  expect(screen.getByText(/marts.secret/)).toBeTruthy()
})

it('lets someone who may change it do so, but not share or delete it', async () => {
  show({ summary: { can_manage: false } })
  expect(screen.getByText('Edit')).toBeTruthy()
  expect(screen.queryByRole('button', { name: 'Share' })).toBeNull()
  await userEvent.click(
    screen.getByRole('button', { name: 'More for this report' }),
  )
  await screen.findByRole('menuitem', { name: 'Build it now' })
  expect(screen.queryByRole('menuitem', { name: 'Delete it' })).toBeNull()
})

it('builds it now, and says why it cannot', async () => {
  vi.mocked(buildReport).mockResolvedValue({
    state: 'refused',
    message: 'It is being built already.',
  })
  show()
  await more('Build it now')
  await screen.findByText('It is being built already.')
})

it('deletes it only after a second yes, and stays when that fails', async () => {
  vi.mocked(deleteReport).mockResolvedValueOnce({
    state: 'refused',
    message: 'Somebody else changed it.',
  })
  show()
  await more('Delete it')
  expect(deleteReport).not.toHaveBeenCalled()
  const yes = await screen.findByRole('button', { name: 'Delete it' })
  await userEvent.click(yes)
  await screen.findByText('Somebody else changed it.')
  expect(navigate).not.toHaveBeenCalled()
  vi.mocked(deleteReport).mockResolvedValueOnce({ state: 'ok', data: '' })
  await userEvent.click(yes)
  await waitFor(() =>
    expect(navigate).toHaveBeenCalledWith({
      to: '/reports',
      search: { env: 'prod' },
    }),
  )
  expect(deleteReport).toHaveBeenLastCalledWith({
    data: { env: 'prod', name: 'sales', digest: 'd-1' },
  })
})

it('shows an older build when asked, and says how old it is', async () => {
  const [now] = report().builds
  state.search = { build: 'b-0' }
  show({
    builds: [
      now,
      { ...now, id: 'b-0', current: false, built_at: '2026-06-13T09:00:00Z' },
    ],
  })
  await waitFor(() =>
    expect(getReportPage).toHaveBeenCalledWith({
      data: { env: 'prod', name: 'sales', build: 'b-0' },
    }),
  )
  expect(screen.getByText(/As it was/)).toBeTruthy()
})

it.each([
  [{ waiting_for_build: true, builds: [] }, /Its first build follows/],
  [{ waiting_for_build: true }, /still the build from before/],
  [{ changed_elsewhere: true }, /changed outside Observatory/],
  [{ warnings: ['It shows 50 of 90 rows.'] }, /50 of 90/],
])('tells the author how the build stands', (changes, words) => {
  show(changes)
  expect(screen.getByText(words)).toBeTruthy()
})
