// @vitest-environment jsdom
/** Checks what the page of a form offers while some of its workbooks do not fit. */
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import {
  getWorkbook,
  leaveWorkbooksOut,
  loadWorkbooks,
} from '@/lib/data/api/workbooks'
import { getTableAbout } from '@/lib/data/api/tables'
import { forgetReads } from '@/lib/use-read'
import { Route } from './_app/workbooks/$name.index'
import type { TableAbout } from '@/lib/data/api/tables'
import type { WorkbookFile, WorkbookLayout } from '@/lib/data/api/workbooks'
import type * as React from 'react'

const { state, navigate } = vi.hoisted(() => ({
  state: { layout: {}, now: '2026-12-01T10:00:00Z' },
  navigate: vi.fn(() => Promise.resolve()),
}))
vi.mock('@/lib/data/api/workbooks', () => ({
  MAX_WORKBOOK_BYTES: 10_000_000,
  addWorkbook: vi.fn(),
  getWorkbook: vi.fn(),
  getWorkbookLayout: vi.fn(),
  leaveWorkbooksOut: vi.fn(),
  loadWorkbooks: vi.fn(),
  setWorkbookAside: vi.fn(),
  takeWorkbooksBack: vi.fn(),
}))
vi.mock('@/lib/data/api/tables', () => ({ getTableAbout: vi.fn() }))
vi.mock('@/lib/use-refresh', () => ({ useRefresh: vi.fn() }))
vi.mock('@/lib/time', async (original) => ({
  ...(await original()),
  useTimeZone: () => 'UTC',
}))
const operations = vi.hoisted(() => new Set<string | undefined>())
vi.mock('@/components/phlo/action-availability', () => ({
  useActionPermission: (operation?: string) => {
    operations.add(operation)
    return { allowed: true, reason: null }
  },
}))
vi.mock('@/components/phlo/page', () => ({
  PageHeader: ({ actions }: { actions: React.ReactNode }) => actions,
}))
vi.mock('@tanstack/react-router', () => ({
  createFileRoute: () => (options: { component?: React.ComponentType }) => ({
    options,
    useLoaderData: () => state,
    useSearch: () => ({ env: 'dev' }),
    useNavigate: () => navigate,
  }),
  Link: ({ children }: { children: React.ReactNode }) => (
    <a href="/">{children}</a>
  ),
  useNavigate: () => navigate,
  useRouter: () => ({ invalidate: vi.fn() }),
  useRouterState: () => 0,
}))

const file = (name: string, change: Partial<WorkbookFile> = {}) => ({
  name,
  byte_count: 10,
  modified_at: '2026-12-01T09:00:00Z',
  problems: [],
  left_out: false,
  ...change,
})
const problems = [{ field: 'site', ref: 'B2', message: 'It is empty' }]

/** Draws the page after a load that failed. */
function show(...files: Array<WorkbookFile>) {
  vi.mocked(getWorkbook).mockResolvedValue({ state: 'refused', message: '-' })
  vi.mocked(getTableAbout).mockResolvedValue({
    runs: [],
    stopped_by: { run_id: 'r1', title: 'ValueError in files_visit' },
    table: { updated_at: null },
  } as unknown as TableAbout)
  state.layout = {
    name: 'visit',
    loaded: true,
    problem: null,
    folder: 'inbox/visit',
    env: 'dev',
    text: '',
    files,
    tables: [{ table: 'raw.visit', asset_id: 'files_visit' }],
    written: [],
  }
  const Page = Route.options.component as React.ComponentType
  render(<Page />)
}

afterEach(() => {
  cleanup()
  forgetReads()
  operations.clear()
  vi.clearAllMocks()
})

it('loads the workbooks that fit without those that do not', async () => {
  vi.mocked(leaveWorkbooksOut).mockResolvedValue({
    state: 'ok',
    data: {} as WorkbookLayout,
  })
  vi.mocked(loadWorkbooks).mockResolvedValue({ state: 'started', run_id: 'r2' })
  show(file('good.xlsx'), file('bad.xlsx', { problems }))
  await waitFor(() => expect(getTableAbout).toHaveBeenCalled())
  // What to correct is said in words, and not with the error of the last load.
  expect(screen.getByText(/does not fit, so phlo is waiting/)).toBeTruthy()
  expect(screen.queryByText(/ValueError/)).toBeNull()

  await userEvent.click(
    screen.getByRole('button', { name: 'Load the 1 that fits' }),
  )
  expect(operations).toContain('v1_workbooks_leave_out')
  expect(leaveWorkbooksOut).toHaveBeenCalledWith({
    data: { env: 'dev', name: 'visit', files: ['bad.xlsx'] },
  })
  await waitFor(() => expect(loadWorkbooks).toHaveBeenCalled())
})

it('does not load when the workbooks could not be left out', async () => {
  vi.mocked(leaveWorkbooksOut).mockResolvedValue({
    state: 'refused',
    message: 'bad.xlsx fits now',
  })
  show(file('good.xlsx'), file('bad.xlsx', { problems }))
  await userEvent.click(screen.getByRole('button', { name: /Load the 1/ }))
  expect(await screen.findByText('bad.xlsx fits now')).toBeTruthy()
  expect(loadWorkbooks).not.toHaveBeenCalled()
})

it('loads them all when they fit, and says how the last load went', async () => {
  vi.mocked(loadWorkbooks).mockResolvedValue({ state: 'started', run_id: 'r2' })
  show(file('good.xlsx'), file('old.xlsx', { problems, left_out: true }))
  expect(await screen.findByText(/ValueError in files_visit/)).toBeTruthy()

  await userEvent.click(screen.getByRole('button', { name: 'Load now' }))
  expect(operations).not.toContain('v1_workbooks_leave_out')
  expect(leaveWorkbooksOut).not.toHaveBeenCalled()
  expect(loadWorkbooks).toHaveBeenCalled()
})
