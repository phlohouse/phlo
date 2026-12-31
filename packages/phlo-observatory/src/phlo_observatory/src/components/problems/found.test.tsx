// @vitest-environment jsdom
/** What Flo finds out about a problem, and the words it writes for people. */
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
import { CreateIssue } from './issues'
import { OnIt } from './on-it'
import type { ProblemDetail } from '@/lib/data/api/problems'

const api = vi.hoisted(() => ({
  changeProblem: vi.fn(),
  getChangesBefore: vi.fn(),
  getChangesOf: vi.fn(),
  getProblemSchedules: vi.fn(),
  getProblemsOf: vi.fn(),
  reportProblem: vi.fn(),
  solveProblem: vi.fn(),
}))
const issues = vi.hoisted(() => ({
  createIssue: vi.fn(),
  getIssueDraft: vi.fn(),
  getPlaces: vi.fn(),
  getTrackers: vi.fn(),
}))
const model = vi.hoisted(() => ({
  askAssistant: vi.fn(),
  dismissOffer: vi.fn(),
  doOffer: vi.fn(),
  getAsk: vi.fn(),
  stopAsk: vi.fn(),
}))
const changes = vi.hoisted(() => ({ getChange: vi.fn(), runChange: vi.fn() }))
const who = vi.hoisted(() => {
  const state: { chat: object | null } = { chat: {} }
  return { ready: true, shows: true, state, openChat: vi.fn() }
})
vi.mock('@/lib/data/api/problems', async (original) => ({
  ...(await original()),
  ...api,
}))
vi.mock('@/lib/data/api/issues', () => issues)
vi.mock('@/lib/data/api/assistant', async (original) => ({
  ...(await original()),
  ...model,
}))
vi.mock('@/lib/data/api/changes', async (original) => ({
  ...(await original()),
  ...changes,
}))
vi.mock('@/components/ask/assistant', () => ({ useAssistant: () => who }))
vi.mock('@/components/phlo/if-page', () => ({
  IfPage: ({ children }: { children: React.ReactNode }) => children,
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
  useRouter: () => ({ invalidate: () => Promise.resolve() }),
  useRouterState: () => 1,
  Link: ({ to, children }: { to: string; children: React.ReactNode }) => (
    <a href={to}>{children}</a>
  ),
}))

const now = '2026-12-22T09:00:00Z'
const you = { id: 'me', name: 'Maya Lin', you: true }
const found = {
  headline: 'Refunds count double.',
  why: 'The change joins them twice.',
  evidence: [
    { says: 'Sam changed it', source: { kind: 'change', of: 'abc' } },
    { says: 'It counts 366', source: { kind: 'query', of: 'select 1' } },
    { says: 'It just is', source: null },
  ],
  needs: '',
} satisfies Partial<ProblemDetail['finding']>
const finding = (
  more: Partial<NonNullable<ProblemDetail['finding']>> = {},
): NonNullable<ProblemDetail['finding']> => ({
  ...found,
  by: you,
  at: now,
  requests: [],
  from_assistant: true,
  ask: null,
  only_you: false,
  ...more,
})
const someId = expect.stringMatching(/^[0-9a-f]{32}$/)
const answer = (result: unknown, more: object = {}) => ({
  id: 'a1',
  state: 'done',
  doing: null,
  why: null,
  result,
  shown: [],
  ...more,
})
const offer = {
  kind: 'models',
  why: 'Take the second join out',
  dismissed: false,
  change: null,
  job: null,
  files: [
    {
      path: 'daily_sales.sql',
      before: 'select 1',
      content: 'select 2',
      added: 1,
      removed: 1,
    },
  ],
}
const change = (more: object = {}) => ({
  id: 'c9',
  job: null,
  live: null,
  review_required: false,
  tries: [],
  ...more,
})
const tried = {
  status: 'success',
  error: null,
  assets: [
    {
      key: 'daily_sales',
      status: 'success',
      duration_seconds: 2,
      error: null,
      reason: null,
      failed_checks: [],
      fix: null,
    },
  ],
  tables: [],
  left_out: [],
  warnings: [],
}

beforeEach(() => {
  vi.resetAllMocks()
  forgetReads()
  who.ready = true
  who.state = { chat: {} }
  api.getProblemSchedules.mockResolvedValue({ items: [] })
  api.getProblemsOf.mockResolvedValue({ observed_at: now, items: [] })
  api.changeProblem.mockResolvedValue(problemDetail())
  model.stopAsk.mockResolvedValue(answer(null))
})
afterEach(cleanup)

const press = async (name: string | RegExp) =>
  userEvent.click(await screen.findByRole('button', { name }))
const onIt = (more: Partial<ProblemDetail> = {}) =>
  render(<OnIt env="prod" problem={problemDetail(more)} now={now} />)
const asked = () =>
  model.askAssistant.mock.calls.map(([{ data }]) => data.ask as object)

describe('looking into a problem', () => {
  it('starts with a press, and shows what was found and where to see it', async () => {
    model.askAssistant.mockResolvedValue(answer({ finding: found }))
    model.getAsk.mockResolvedValue(answer({ offers: [] }))
    const { container } = onIt()
    expect(screen.getByText(/It changes nothing\./)).toBeTruthy()
    await press('Look into it')
    expect(await screen.findByText('Refunds count double.')).toBeTruthy()
    expect(asked()).toEqual([
      { id: someId, kind: 'look_into', problem_id: 'p-1' },
    ])
    expect(screen.getByRole('link', { name: 'Query' })).toBeTruthy()
    expect((await axe(container)).violations).toHaveLength(0)
  })

  it('says why there is no answer, and can be asked again', async () => {
    model.askAssistant.mockResolvedValue(
      answer(null, { state: 'failed', why: 'The limit is used up.' }),
    )
    onIt()
    await press('Look into it')
    expect(await screen.findByText('The limit is used up.')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Look into it' })).toBeTruthy()
  })

  it('is not there without a model, but what was found stays', () => {
    who.ready = false
    onIt()
    expect(screen.queryByText('Ask Flo')).toBeNull()
    cleanup()
    onIt({ finding: finding() })
    expect(screen.getByText('Refunds count double.')).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Look again' })).toBeNull()
  })

  it('goes on with what only a person can say', async () => {
    model.askAssistant.mockResolvedValue(answer({ finding: found }))
    onIt({ finding: finding({ needs: 'The new address of shop-db.' }) })
    await userEvent.type(
      screen.getByRole('textbox', { name: 'The new address of shop-db.' }),
      'It is db2{Enter}',
    )
    expect(asked()[0]).toMatchObject({
      text: 'The new address of shop-db. It is db2',
    })
  })

  it('is kept as a note once', async () => {
    onIt({ finding: finding({ only_you: true }) })
    expect(screen.getByText(/Only you see this/)).toBeTruthy()
    await press('Keep as a note')
    const { change: kept } = api.changeProblem.mock.calls[0][0].data
    expect(kept).toEqual({
      do: 'notes',
      by_assistant: true,
      text: 'Refunds count double. The change joins them twice.\n- Sam changed it\n- It counts 366\n- It just is',
    })
    cleanup()
    const note = { id: 'n', by: you, by_assistant: true, at: now }
    onIt({ finding: finding(), all_notes: [{ ...note, text: kept.text }] })
    expect(screen.getByText('Kept as a note.')).toBeTruthy()
  })

  it('takes the problem along to the chat, where there is one', async () => {
    onIt({ finding: finding() })
    await press('Ask more about this')
    expect(who.openChat).toHaveBeenCalledWith({ problem: 'p-1' })
    cleanup()
    who.state = { chat: null }
    onIt({ finding: finding() })
    expect(screen.queryByRole('button', { name: /Ask more/ })).toBeNull()
  })

  it('says who found it when that was not Flo', async () => {
    onIt({ finding: finding({ from_assistant: false }) })
    expect(screen.getByText('What was found')).toBeTruthy()
    expect(screen.queryByText('What Flo found')).toBeNull()
    await press('Keep as a note')
    expect(api.changeProblem.mock.calls[0][0].data.change).toMatchObject({
      by_assistant: false,
    })
  })

  it('shows the lines of a change', async () => {
    api.getChangesBefore.mockResolvedValue({
      items: [
        {
          commit: 'abc',
          path: 'daily_sales.sql',
          about: 'Add refunds',
          by: 'Sam',
          lines: '@@ -1 +1,2 @@\n from orders\n+left join refunds',
        },
      ],
    })
    onIt({ finding: finding() })
    await press('Change')
    expect(await screen.findByText('left join refunds')).toBeTruthy()
    expect(screen.getByText('New:', { exact: false })).toBeTruthy()
  })

  it('tries what it offers on a copy, and puts it live after that', async () => {
    model.getAsk.mockResolvedValue(answer({ offers: [offer] }))
    model.doOffer.mockResolvedValue(
      answer({ offers: [{ ...offer, change: 'c9' }] }),
    )
    changes.getChange
      .mockResolvedValueOnce(change())
      .mockResolvedValue(change({ tries: [tried] }))
    onIt({ finding: finding({ ask: 'a1' }) })
    await press('Try it first')
    expect(await screen.findByText('It builds')).toBeTruthy()
    expect(changes.runChange).toHaveBeenCalledTimes(1)
    await press('Put it live')
    expect(model.doOffer.mock.calls.map(([{ data }]) => data.keep)).toEqual([
      true,
      false,
    ])
  })

  it('says why a try did not work, and tries again', async () => {
    model.getAsk.mockResolvedValue(
      answer({ offers: [{ ...offer, change: 'c8' }] }),
    )
    const broken = {
      ...tried,
      status: 'failed',
      assets: [
        { ...tried.assets[0], status: 'failed', reason: 'No column cty.' },
      ],
    }
    changes.getChange.mockResolvedValue(change({ id: 'c8', tries: [broken] }))
    onIt({ finding: finding({ ask: 'a1' }) })
    expect(await screen.findByText('No column cty.')).toBeTruthy()
    changes.runChange.mockRejectedValue(new Error('Nobody is there.'))
    await press('Try it again')
    expect(await screen.findByText('Nobody is there.')).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Put it live' })).toBeNull()
  })
})

describe('the words it writes', () => {
  it('puts an issue in words, and leaves alone what someone typed', async () => {
    issues.getTrackers.mockResolvedValue({
      items: [
        {
          name: 'github',
          title: 'GitHub Issues',
          readers: 'All can read it.',
          needs: null,
          missing_secrets: [],
        },
      ],
    })
    issues.getPlaces.mockResolvedValue({ items: [{ id: 'a', label: 'a' }] })
    issues.getIssueDraft.mockResolvedValue({
      title: 'Plain title',
      text: 'Plain text',
      holds: 'It holds the error.',
    })
    let write: (words: unknown) => void = () => undefined
    model.askAssistant.mockReturnValue(
      new Promise((resolve) => {
        write = resolve
      }),
    )
    render(<CreateIssue env="prod" problem={problem()} />)
    await press('Create issue')
    const dialog = await screen.findByRole('dialog')
    const title = await within(dialog).findByDisplayValue('Plain title')
    await userEvent.clear(title)
    await userEvent.type(title, 'Mine')
    write(answer({ title: 'Its title', text: 'Its text' }))
    expect(await within(dialog).findByText(/Flo wrote this/)).toBeTruthy()
    expect(within(dialog).getByDisplayValue('Its text')).toBeTruthy()
    expect(within(dialog).getByDisplayValue('Mine')).toBeTruthy()
    expect(asked()).toEqual([
      { id: someId, kind: 'write_issue', problem_id: 'p-1' },
    ])
  })

  it('says what it was, for someone to correct', async () => {
    model.askAssistant.mockResolvedValue(answer({ text: 'A join too many.' }))
    api.solveProblem.mockResolvedValue(problemDetail())
    render(
      <SolveDialog
        env="prod"
        problem={problemDetail()}
        open
        onClose={vi.fn()}
      />,
    )
    const field = await screen.findByDisplayValue('A join too many.')
    await userEvent.type(field, ' Gone now.')
    await press('It’s solved')
    await waitFor(() =>
      expect(api.solveProblem.mock.lastCall?.[0].data.what_it_was).toBe(
        'A join too many. Gone now.',
      ),
    )
  })

  it('adds facts to a report, without those that are left out', async () => {
    api.getProblemsOf.mockResolvedValue({
      observed_at: now,
      items: [problem({ title: 'Glasgow is off' })],
    })
    api.reportProblem.mockResolvedValue(problemDetail())
    model.askAssistant.mockResolvedValue(
      answer({ facts: found.evidence.slice(0, 2) }),
    )
    render(
      <ReportDialog
        env="prod"
        table="daily_sales"
        owner="Sales"
        open
        onClose={vi.fn()}
      />,
    )
    expect(await screen.findByText('Glasgow is off')).toBeTruthy()
    const add = screen.getByRole<HTMLButtonElement>('button', {
      name: 'Add what phlo knows',
    })
    expect(add.disabled).toBe(true)
    await userEvent.type(screen.getAllByRole('textbox')[0], 'Refunds doubled')
    await userEvent.click(add)
    expect(await screen.findByText(/Flo adds this for/)).toBeTruthy()
    api.getChangesOf.mockResolvedValue({
      items: [
        {
          commit: 'abc',
          path: 'daily_sales.sql',
          about: 'Add refunds',
          by: 'Sam',
          lines: '@@ -1 +1,2 @@\n from orders\n+left join refunds',
        },
      ],
    })
    await press('Change')
    expect(await screen.findByText('left join refunds')).toBeTruthy()
    expect(api.getChangesOf).toHaveBeenCalledWith({
      data: { env: 'prod', asset: 'daily_sales' },
    })
    await press('Leave out: Sam changed it')
    expect(screen.queryByText('left join refunds')).toBeNull()
    await press('Report it')
    await waitFor(() =>
      expect(api.reportProblem.mock.lastCall?.[0].data.facts).toEqual([
        'It counts 366',
      ]),
    )
  })
})
