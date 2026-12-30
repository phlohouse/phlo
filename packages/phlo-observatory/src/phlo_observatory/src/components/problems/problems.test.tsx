// @vitest-environment jsdom
/** Who is on a problem and what they do about it, on the problem, its table and its run. */
import {
  cleanup,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import { problem, problemDetail } from '@/lib/problem.fixture'
import { forgetReads } from '@/lib/use-read'
import { ReportDialog, SolveDialog } from './dialogs'
import { ProblemsItHad } from './history'
import { OnIt } from './on-it'
import { WhoIsOnRun } from './on-run'
import { initialsOf } from './people'
import { ReportsAbout } from './reports-about'
import type { ProblemDetail } from '@/lib/data/api/problems'

const api = vi.hoisted(() => ({
  changeProblem: vi.fn(),
  getProblemOfReason: vi.fn(),
  getProblemPeople: vi.fn(),
  getProblemSchedules: vi.fn(),
  getProblemsOf: vi.fn(),
  reportProblem: vi.fn(),
  solveProblem: vi.fn(),
}))
const app = vi.hoisted(() => ({ problems: [] as Array<unknown> }))
vi.mock('@/lib/data/api/problems', async (original) => ({
  ...(await original()),
  ...api,
}))
vi.mock('@/lib/data/api/activity', async (original) => ({
  ...(await original()),
  getReason: () => Promise.resolve({ run_count: 9 }),
}))
vi.mock('@/components/phlo/action-availability', () => ({
  useActionPermission: () => ({ allowed: true, reason: null }),
}))
vi.mock('@/components/phlo/signing', () => ({
  SigningNote: () => null,
  useSigning: () => ({ allowed: true }),
}))
vi.mock('@tanstack/react-router', async (original) => ({
  ...(await original()),
  getRouteApi: () => ({ useLoaderData: () => app }),
  useRouter: () => ({ invalidate: () => Promise.resolve() }),
  useRouterState: () => 1,
  Link: ({ to, children }: { to: string; children: React.ReactNode }) => (
    <a href={to}>{children}</a>
  ),
}))

const now = '2026-12-22T09:00:00Z'
const sam = { id: 'sam', name: 'sam.ortiz@acme.example', you: false }
const you = { id: 'me', name: 'Maya Lin', you: true }
const schedule = (id: string, running = true) => ({
  schedule_id: id,
  job_id: id,
  running,
  next_at: null,
  tables: ['daily_sales'],
})

beforeEach(() => {
  vi.resetAllMocks()
  forgetReads()
  app.problems = []
  api.getProblemsOf.mockResolvedValue({ observed_at: now, items: [] })
  api.getProblemSchedules.mockResolvedValue({ items: [] })
  api.changeProblem.mockResolvedValue(problemDetail())
})
afterEach(cleanup)

const press = (name: string | RegExp) =>
  userEvent.click(screen.getByRole('button', { name }))
const asked = () => api.changeProblem.mock.calls.map(([{ data }]) => data)
const onIt = (more: Partial<ProblemDetail> = {}) =>
  render(<OnIt env="prod" problem={problemDetail(more)} now={now} />)

describe('who is on it', () => {
  it('takes a problem, and sends the same request again after an error', async () => {
    api.changeProblem.mockRejectedValueOnce(new Error('Sam took it just now.'))
    const { container } = onIt()
    expect((await axe(container)).violations).toHaveLength(0)
    await press('I’ll take it')
    expect(await screen.findByText('Sam took it just now.')).toBeTruthy()
    await press('I’ll take it')
    await waitFor(() => expect(asked()).toHaveLength(2))
    const [first, second] = asked()
    expect(first.change).toEqual({ do: 'take' })
    expect(second.key).toBe(first.key)
  })

  it('takes over from the one who is on it, and from nobody else', async () => {
    onIt({ taker: sam, taken_at: now })
    await press('Take over')
    expect(asked()[0].change).toEqual({ do: 'take', instead_of: 'sam' })
  })

  it('hands it over to somebody else who has signed in here', async () => {
    api.getProblemPeople.mockResolvedValue({ items: [you, sam] })
    onIt({ taker: you, taken_at: now })
    await press('Hand over')
    const dialog = await screen.findByRole('dialog')
    await userEvent.click(await within(dialog).findByRole('combobox'))
    await userEvent.click(await screen.findByRole('option', { name: sam.name }))
    await userEvent.click(
      within(dialog).getByRole('button', { name: 'Hand over' }),
    )
    await waitFor(() =>
      expect(asked()[0].change).toEqual({
        do: 'take',
        to: 'sam',
        instead_of: 'me',
      }),
    )
  })

  it('pauses only the schedules that run now', async () => {
    api.getProblemSchedules.mockResolvedValue({
      items: [schedule('nine'), schedule('six', false)],
    })
    onIt()
    await userEvent.click(await screen.findByRole('button', { name: /^Pause/ }))
    await press('Pause 1 schedule')
    expect(asked()[0].change).toEqual({ do: 'pause', schedule_ids: ['nine'] })
  })

  it('writes a note, and shows those of the times before', async () => {
    const note = { by: sam, by_assistant: false, at: now }
    onIt({
      earlier: [
        {
          id: 'p-0',
          began_at: '2026-11-22T09:00:00Z',
          ended_at: '2026-11-22T10:00:00Z',
          taker: sam,
          solved: null,
          notes: [{ ...note, id: 'n-0', text: 'The shop sent them twice.' }],
        },
      ],
    })
    expect(screen.getByText('The shop sent them twice.')).toBeTruthy()
    await userEvent.type(screen.getByRole('textbox'), 'Twice again.{Enter}')
    await waitFor(() =>
      expect(asked()[0].change).toEqual({ do: 'notes', text: 'Twice again.' }),
    )
  })

  it('says how it was solved once it is over', () => {
    onIt({
      taker: sam,
      ended_at: '2026-12-22T08:26:00Z',
      ended_by: you,
      solved: 'One order was refunded twice.',
    })
    expect(screen.getByText(/, in 26 min/)).toBeTruthy()
    expect(screen.getByText(/Solved by you/)).toBeTruthy()
    expect(screen.getByText('One order was refunded twice.')).toBeTruthy()
    expect(screen.queryByRole('button', { name: /take it/ })).toBeNull()
  })
})

describe('a report', () => {
  it('goes to the table that it is about', async () => {
    api.reportProblem.mockResolvedValue(problemDetail())
    const onClose = vi.fn()
    render(
      <ReportDialog
        env="prod"
        table="daily_sales"
        owner="Sales"
        open
        onClose={onClose}
      />,
    )
    const send = screen.getByRole<HTMLButtonElement>('button', {
      name: 'Report it',
    })
    expect(send.disabled).toBe(true)
    await userEvent.type(screen.getAllByRole('textbox')[0], 'Refunds doubled')
    await userEvent.click(send)
    await waitFor(() => expect(onClose).toHaveBeenCalled())
    expect(api.reportProblem.mock.lastCall?.[0].data).toMatchObject({
      asset_id: 'daily_sales',
      title: 'Refunds doubled',
      says: '',
    })
  })

  it('is signed with what it was, where that is asked for', async () => {
    api.solveProblem.mockResolvedValue(problemDetail())
    render(
      <SolveDialog
        env="prod"
        problem={problemDetail({ signature_needed: true, version: 'v7' })}
        open
        onClose={vi.fn()}
      />,
    )
    const close = screen.getByRole<HTMLButtonElement>('button', {
      name: 'Sign and close it',
    })
    expect(close.disabled).toBe(true)
    await userEvent.type(screen.getByRole('textbox'), 'Counted twice.')
    await userEvent.click(close)
    await waitFor(() =>
      expect(api.solveProblem.mock.lastCall?.[0].data).toMatchObject({
        what_it_was: 'Counted twice.',
        sign: 'v7',
      }),
    )
  })

  it('stands on its own table, where others can add what they see', async () => {
    app.problems = [
      problem(),
      problem({ id: 'p-2' }),
      problem({ id: 'p-3', kind: 'check' }),
      problem({ id: 'p-4', tables: ['orders'] }),
    ]
    render(<ReportsAbout env="prod" table="daily_sales" />)
    expect(screen.getByText(/Priya Shah reported it/)).toBeTruthy()
    expect(screen.getByText('Home has 1 more report about it.')).toBeTruthy()
    await press('Add a note')
    await userEvent.type(await screen.findByRole('textbox'), 'York too.')
    await press('Add the note')
    await waitFor(() =>
      expect(asked()[0]).toMatchObject({
        id: 'p-1',
        change: { do: 'notes', text: 'York too.' },
      }),
    )
  })
})

it('keeps what a table had, and says nothing where it had nothing', async () => {
  api.getProblemsOf.mockResolvedValueOnce({
    observed_at: now,
    next_cursor: null,
    items: [
      problem(),
      problem({ id: 'p-2', kind: 'late', ended_at: '2026-12-22T10:00:00Z' }),
    ],
  })
  render(<ProblemsItHad env="prod" table="daily_sales" />)
  const table = await screen.findByRole('table', { name: 'Problems it had' })
  expect(
    [...table.querySelectorAll('tbody tr')].map((row) => row.textContent),
  ).toEqual([
    expect.stringMatching(/Open.*Nobody.*Not yet/),
    expect.stringMatching(/2 h.*Nobody.*It worked again by itself/),
  ])
  cleanup()
  forgetReads()
  api.getProblemsOf.mockResolvedValueOnce({ observed_at: now, items: [] })
  render(<ProblemsItHad env="prod" table="orders" />)
  await waitFor(() => expect(screen.queryByText('Problems it had')).toBeNull())
})

it('says on a run who is on what stopped it', async () => {
  api.getProblemOfReason.mockResolvedValue(
    problemDetail({
      kind: 'load',
      reason_id: 'shop-db',
      taker: you,
      taken_at: '2026-12-22T08:30:00Z',
      notes: 1,
      paused: 3,
    }),
  )
  render(<WhoIsOnRun env="prod" reason="shop-db" now={now} />)
  expect(await screen.findByText(/You’re on it, since/)).toBeTruthy()
  expect(
    await screen.findByText(
      'The same problem stopped 8 other runs. 1 note, 3 schedules paused.',
    ),
  ).toBeTruthy()
})

it('makes initials of a name and of an address', () => {
  expect(['Maya Lin', 'maya.lin@acme.example', 'dev'].map(initialsOf)).toEqual([
    'ML',
    'ML',
    'D',
  ])
})
