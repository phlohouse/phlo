// @vitest-environment jsdom
/** Checks what the page of a form offers while some of its workbooks do not fit. */
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { getTableAbout, readAgain } from '@phlo/observatory'
import * as React from 'react'
import { afterEach, expect, it, vi } from 'vitest'
import {
  getWorkbook,
  getWorkbookLayout,
  leaveWorkbooksOut,
  loadWorkbooks,
} from './api'
import { WorkbookPage } from './pages'
import type * as Kit from '@phlo/observatory'
import type { TableAbout } from '@phlo/observatory'
import type { WorkbookFile, WorkbookLayout } from './api'

const navigate = vi.hoisted(() => vi.fn(() => Promise.resolve()))
vi.mock('./api', () => ({
  excel: {},
  addWorkbook: vi.fn(),
  getWorkbook: vi.fn(),
  getWorkbookLayout: vi.fn(),
  getWorkbookLayouts: vi.fn(),
  leaveWorkbooksOut: vi.fn(),
  loadWorkbooks: vi.fn(),
  setWorkbookAside: vi.fn(),
  takeWorkbooksBack: vi.fn(),
  workbookFile: () => '/file',
}))
const operations = vi.hoisted(() => new Set<string | undefined>())
vi.mock('@phlo/observatory', async (original) => ({
  ...(await original<typeof Kit>()),
  getTableAbout: vi.fn(),
  useRefresh: vi.fn(),
  useTimeZone: () => 'UTC',
  useActionPermission: () => ({ allowed: true, reason: null }),
  PageHeader: ({ actions }: { actions: React.ReactNode }) => actions,
  ActionButton: ({
    operation,
    ...props
  }: React.ComponentProps<typeof Kit.ActionButton>) => {
    operations.add(operation)
    return React.createElement('button', { type: 'button', ...props })
  },
}))
vi.mock('@tanstack/react-router', async (original) => ({
  ...(await original()),
  Link: ({ children }: { children: React.ReactNode }) => (
    <a href="/">{children}</a>
  ),
  useNavigate: () => navigate,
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
async function show(...files: Array<WorkbookFile>) {
  vi.mocked(getWorkbook).mockResolvedValue({
    state: 'refused',
    status: 422,
    message: '-',
  })
  vi.mocked(getTableAbout).mockResolvedValue({
    runs: [],
    stopped_by: { run_id: 'r1', title: 'ValueError in files_visit' },
    table: { updated_at: null },
  } as unknown as TableAbout)
  const data: WorkbookLayout = {
    name: 'visit',
    description: '',
    workbook_count: files.length,
    loaded: true,
    problem: null,
    folder: 'inbox/visit',
    env: 'dev',
    text: '',
    files,
    tables: [{ table: 'raw.visit', asset_id: 'files_visit' }],
    written: [],
  }
  vi.mocked(getWorkbookLayout).mockResolvedValue({ state: 'ok', data })
  render(<WorkbookPage env="dev" path="/visit" search={{}} />)
  await screen.findByText('Tables')
}

afterEach(async () => {
  cleanup()
  await readAgain()
  operations.clear()
  vi.clearAllMocks()
})

it('loads the workbooks that fit without those that do not', async () => {
  vi.mocked(leaveWorkbooksOut).mockResolvedValue({
    state: 'ok',
    data: {} as WorkbookLayout,
  })
  vi.mocked(loadWorkbooks).mockResolvedValue({
    state: 'started',
    run_id: 'r2',
  })
  await show(file('good.xlsx'), file('bad.xlsx', { problems }))
  await waitFor(() => expect(getTableAbout).toHaveBeenCalled())
  // What to correct is said in words, and not with the error of the last load.
  expect(screen.getByText(/does not fit, so phlo is waiting/)).toBeTruthy()
  expect(screen.queryByText(/ValueError/)).toBeNull()

  await userEvent.click(
    screen.getByRole('button', { name: 'Load the 1 that fits' }),
  )
  expect(operations).toContain('v1_workbooks_leave_out')
  expect(leaveWorkbooksOut).toHaveBeenCalledWith({
    env: 'dev',
    name: 'visit',
    files: ['bad.xlsx'],
  })
  await waitFor(() => expect(loadWorkbooks).toHaveBeenCalled())
})

it('does not load when the workbooks could not be left out', async () => {
  vi.mocked(leaveWorkbooksOut).mockResolvedValue({
    state: 'refused',
    status: 409,
    message: 'bad.xlsx fits now',
  })
  await show(file('good.xlsx'), file('bad.xlsx', { problems }))
  await userEvent.click(screen.getByRole('button', { name: /Load the 1/ }))
  expect(await screen.findByText('bad.xlsx fits now')).toBeTruthy()
  expect(loadWorkbooks).not.toHaveBeenCalled()
})

it('loads them all when they fit, and says how the last load went', async () => {
  vi.mocked(loadWorkbooks).mockResolvedValue({
    state: 'started',
    run_id: 'r2',
  })
  await show(file('good.xlsx'), file('old.xlsx', { problems, left_out: true }))
  expect(await screen.findByText(/ValueError in files_visit/)).toBeTruthy()
  // What an earlier look brought was here first.
  operations.clear()

  await userEvent.click(screen.getByRole('button', { name: 'Load now' }))
  expect(operations).not.toContain('v1_workbooks_leave_out')
  expect(leaveWorkbooksOut).not.toHaveBeenCalled()
  expect(loadWorkbooks).toHaveBeenCalled()
})

it.each([
  ['/gone', /no workbooks with that layout/],
  ['/visit/other', /no workbooks with that layout/],
])('says so where there is no layout, at %s', async (path, says) => {
  vi.mocked(getWorkbookLayout).mockResolvedValue({
    state: 'refused',
    status: 404,
    message: 'There is no layout with that name.',
  })
  render(<WorkbookPage env="dev" path={path} search={{}} />)
  expect(await screen.findByRole('heading', { name: says })).toBeTruthy()
})

it('says why a layout could not be read', async () => {
  vi.mocked(getWorkbookLayout).mockRejectedValue(new Error('phlo is away'))
  render(<WorkbookPage env="dev" path="/visit/edit" search={{}} />)
  expect(await screen.findByText(/phlo is away/)).toBeTruthy()
})
