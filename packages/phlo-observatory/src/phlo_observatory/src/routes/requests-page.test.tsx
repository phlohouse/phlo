// @vitest-environment jsdom
/** Verifies that a person sees what an agent asked for, and that their yes or no is what is sent. */
import {
  cleanup,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import { getHostJob } from '@/lib/data/api/host'
import {
  decideAgentRequest,
  getAgentRequest,
  saveAgentLevels,
  undoAgentRequest,
} from '@/lib/data/api/requests'
import { forgetReads } from '@/lib/use-read'
import { Route } from './_app/requests'
import type * as React from 'react'
import type {
  AgentAction,
  AgentRequest,
  RequestStep,
} from '@/lib/data/api/requests'
import type { AskedField } from '@/lib/data/api/host'

const now = '2026-10-10T12:00:00Z'
const field = (name: string, more: Partial<AskedField> = {}): AskedField => ({
  name,
  label: `The ${name}`,
  kind: 'password',
  required: true,
  default: '',
  placeholder: '',
  help: null,
  help_url: null,
  ...more,
})
const step = (more: Partial<RequestStep> = {}): RequestStep => ({
  number: 1,
  action: 'asset_run',
  title: 'Load a table',
  target: 'bronze/orders',
  area: 'Tables',
  arguments: { env: 'dev', asset_id: 'bronze/orders' },
  ends: false,
  sign_with: null,
  secrets: [],
  changes: [],
  foretold: null,
  state: 'waiting',
  said: null,
  result: null,
  ...more,
})
const request = (more: Partial<AgentRequest> = {}): AgentRequest => ({
  id: '1'.repeat(32),
  title: 'Load the missing day',
  why: 'Yesterday is missing.',
  asked_name: 'ada',
  through: 'mcp',
  asked_at: '2026-10-10T11:50:00Z',
  state: 'pending',
  by_itself: false,
  ahead: false,
  decided_name: null,
  decided_at: null,
  finished_at: null,
  reason: null,
  undoes: null,
  undone_by: null,
  interrupted: false,
  way_back: null,
  shown_once: {},
  steps: [step()],
  ...more,
})
const action = (more: Partial<AgentAction>): AgentAction => ({
  name: 'asset_run',
  title: 'Load a table',
  does: 'Loads a table.',
  area: 'Tables',
  level: 'ask',
  may_be_auto: true,
  ends: false,
  ...more,
})

type Shown = {
  requests: { items: Array<AgentRequest & { said: null }>; waiting: number }
  permissions: { actions: Array<AgentAction>; admin: boolean } | null
  now: string
}
const state: Shown = {
  requests: { items: [], waiting: 0 },
  permissions: null,
  now,
}
const { opened, invalidate } = vi.hoisted(() => ({
  opened: vi.fn(),
  invalidate: vi.fn(() => Promise.resolve()),
}))

vi.mock('@/lib/data/api/requests', () => ({
  decideAgentRequest: vi.fn(() => Promise.resolve()),
  getAgentActions: vi.fn(),
  getAgentRequest: vi.fn(),
  getAgentRequests: vi.fn(),
  saveAgentLevels: vi.fn(),
  undoAgentRequest: vi.fn(),
}))
vi.mock('@/lib/data/api/host', async (original) => ({
  ...(await original<object>()),
  getHostJob: vi.fn(),
  getHostJobs: vi.fn(),
}))
vi.mock('@/lib/use-pick', () => ({
  usePick: () => ({ open: opened, back: vi.fn() }),
}))
vi.mock('@tanstack/react-router', () => ({
  createFileRoute: () => (options: { component?: React.ComponentType }) => ({
    options,
    useLoaderData: () => state,
    useSearch: () => ({ env: 'dev' }),
  }),
  Link: ({ children }: { children: React.ReactNode }) => (
    <a href="/">{children}</a>
  ),
  useNavigate: () => vi.fn(),
  useRouter: () => ({ invalidate }),
  useRouterState: () => 0,
}))

const page = () => {
  const Page = Route.options.component as React.ComponentType
  return render(<Page />)
}
/** Opens the page with this one request in it. */
const asked = async (one: AgentRequest) => {
  state.requests = { items: [{ ...one, said: null }], waiting: 1 }
  vi.mocked(getAgentRequest).mockResolvedValue(one)
  const shown = page()
  await screen.findByRole('heading', { name: 'Why' })
  return shown
}
const button = (name: string | RegExp) => screen.getByRole('button', { name })
const sent = () => vi.mocked(decideAgentRequest).mock.lastCall?.[0].data

afterEach(() => {
  cleanup()
  forgetReads()
  vi.clearAllMocks()
  Object.assign(state, {
    requests: { items: [], waiting: 0 },
    permissions: null,
  })
})

describe('Agent requests', () => {
  it('says what comes here before anything did', () => {
    page()
    expect(screen.getByText('No agent asked for anything yet')).toBeTruthy()
  })

  it('names what it does on the button, and says who asked and why', async () => {
    const { container } = await asked(request())
    expect(screen.getByText(/ada asked through MCP at 11:50/)).toBeTruthy()
    expect(screen.getByText('Yesterday is missing.')).toBeTruthy()
    expect((await axe(container)).violations).toEqual([])
    await userEvent.click(button('Load a table'))
    expect(sent()).toMatchObject({ decision: 'approve', run_all: false })
    expect(sent()).not.toHaveProperty('words')
  })

  it('sends the reason for a no', async () => {
    await asked(request())
    await userEvent.click(button('Reject'))
    await userEvent.type(
      screen.getByRole('textbox', { name: /What should be different/ }),
      'Load both days',
    )
    await userEvent.click(button('Reject'))
    expect(sent()).toMatchObject({
      decision: 'reject',
      reason: 'Load both days',
    })
  })

  it('shows what changes in a text and in a field', async () => {
    await asked(
      request({
        steps: [
          step({
            changes: [
              { label: 'models/a.sql', before: 'a\nb\n', after: 'a\nc\n' },
              { label: 'keep days', before: '7', after: '30' },
            ],
          }),
        ],
      }),
    )
    const lines = screen.getByRole('list', { name: 'Lines of models/a.sql' })
    expect(lines.textContent).toContain('Gone: b')
    expect(lines.textContent).toContain('New: c')
    expect(screen.getByText('Keep days')).toBeTruthy()
    expect(screen.getByText('30')).toBeTruthy()
  })

  it('keeps the exact words behind one line, and says where it happens', async () => {
    const { container } = await asked(
      request({
        state: 'failed',
        steps: [
          step({
            arguments: { env: 'prod', job_id: 'daily' },
            changes: [{ label: 'Name', before: null, after: 'Every morning' }],
            foretold: { runs: 2 },
            state: 'failed',
            said: 'The job is gone.',
            result: 'no such job',
          }),
        ],
      }),
    )
    expect(screen.getByText('Every morning')).toBeTruthy()
    expect(screen.getByText('The job is gone.')).toBeTruthy()
    // The page is about dev.
    expect(screen.getByText('prod').closest('details')).toBeNull()
    const folds = container.querySelectorAll('details')
    expect(folds).toHaveLength(1)
    expect(folds[0].open).toBe(false)
    for (const text of [/"job_id": "daily"/, /"runs": 2/, 'no such job'])
      expect(within(folds[0]).getByText(text)).toBeTruthy()
  })

  it('waits for the secret, and sends it with the yes', async () => {
    await asked(request({ steps: [step({ secrets: [field('value')] })] }))
    const go = button('Load a table') as HTMLButtonElement
    expect(go.disabled).toBe(true)
    await userEvent.type(screen.getByLabelText('The value'), 'hunter2')
    await userEvent.click(go)
    expect(sent()).toMatchObject({ secrets: { value: 'hunter2' } })
  })

  it('does without a secret that it does not need', async () => {
    await asked(
      request({
        steps: [step({ secrets: [field('key', { required: false })] })],
      }),
    )
    await userEvent.click(button('Load a table'))
    expect(sent()).toMatchObject({ decision: 'approve' })
  })

  it('names each thing that a place for alerts needs', async () => {
    await asked(
      request({
        steps: [
          step({
            secrets: [
              field('values.server', { kind: 'text', label: 'Mail server' }),
              field('values.port', {
                kind: 'port',
                label: 'Port',
                default: '587',
              }),
            ],
          }),
        ],
      }),
    )
    const go = button('Load a table') as HTMLButtonElement
    await userEvent.type(screen.getByLabelText('Mail server'), 'mail.shop')
    await userEvent.clear(screen.getByLabelText('Port'))
    await userEvent.type(screen.getByLabelText('Port'), 'many')
    expect(go.disabled).toBe(true)
    await userEvent.clear(screen.getByLabelText('Port'))
    await userEvent.type(screen.getByLabelText('Port'), '25')
    await userEvent.click(go)
    expect(sent()).toMatchObject({
      secrets: { 'values.server': 'mail.shop', 'values.port': '25' },
    })
  })

  it('asks for nothing where nothing is needed', async () => {
    await asked(request({ steps: [step({ secrets: [] })] }))
    expect(screen.queryByRole('textbox')).toBeNull()
    expect(screen.queryByText(/never sees/)).toBeNull()
    expect((button('Load a table') as HTMLButtonElement).disabled).toBe(false)
  })

  it('signs with the words of the person', async () => {
    await asked(request({ steps: [step({ sign_with: 'The checks passed.' })] }))
    const words = screen.getByRole('textbox', { name: 'Why you sign this' })
    await userEvent.clear(words)
    expect((button('Load a table') as HTMLButtonElement).disabled).toBe(true)
    await userEvent.type(words, 'I looked at it.')
    await userEvent.click(button('Load a table'))
    expect(sent()).toMatchObject({ words: 'I looked at it.' })
  })

  it('goes on with a plan from the step where it stopped', async () => {
    await asked(
      request({
        state: 'paused',
        steps: [
          step({ state: 'done' }),
          step({ number: 2, title: 'Delete a branch', ends: true }),
        ],
      }),
    )
    expect(button('Stop here')).toBeTruthy()
    expect(screen.queryByRole('checkbox')).toBeNull()
    await userEvent.click(button('Go on with step 2'))
    expect(sent()).toMatchObject({ decision: 'approve' })
  })

  it('lets a person approve all of a plan at once', async () => {
    await asked(request({ steps: [step(), step({ number: 2, ends: true })] }))
    await userEvent.click(screen.getByRole('checkbox'))
    await userEvent.click(button('Do both steps'))
    expect(sent()).toMatchObject({ run_all: true })
  })

  it('undoes what it can, and shows what it did then', async () => {
    vi.mocked(undoAgentRequest).mockResolvedValue(
      request({ id: '2'.repeat(32) }),
    )
    await asked(
      request({
        state: 'done',
        decided_name: 'grace',
        decided_at: now,
        steps: [step({ state: 'done' })],
        way_back: ['Delete a branch'],
      }),
    )
    expect(
      screen.getAllByText(/Approved by grace, and done/).length,
    ).toBeGreaterThan(0)
    await userEvent.click(button('Undo it'))
    await waitFor(() => expect(opened).toHaveBeenCalledWith('2'.repeat(32)))
  })

  it('says that nobody looked at it first', async () => {
    await asked(request({ state: 'done', ahead: true, decided_name: 'grace' }))
    expect(
      screen.getAllByText(/Approved ahead by grace, and done/).length,
    ).toBeGreaterThan(0)
  })

  it('shows an answer that nobody can read again', async () => {
    await asked(
      request({
        state: 'done',
        steps: [step({ state: 'done' })],
        shown_once: { '1': 'token-abc' },
      }),
    )
    expect(screen.getByText('token-abc')).toBeTruthy()
    expect(screen.getByText(/Copy this now/)).toBeTruthy()
  })

  it('says why it was refused', async () => {
    vi.mocked(decideAgentRequest).mockRejectedValueOnce(
      new Error('Someone decided about this just now.'),
    )
    await asked(request())
    await userEvent.click(button('Load a table'))
    expect((await screen.findByRole('alert')).textContent).toBe(
      'Someone decided about this just now.',
    )
  })
})

describe('What agents may do', () => {
  const actions = [
    action({}),
    action({
      name: 'branch_merge',
      title: 'Merge a branch',
      area: 'Branches',
      may_be_auto: false,
    }),
  ]
  const level = (title: string) =>
    screen.getByRole('combobox', { name: `When an agent asks: ${title}` })

  it('offers no way to run at once what a person always approves', async () => {
    state.permissions = { actions, admin: true }
    const { container } = page()
    expect((await axe(container)).violations).toEqual([])
    await userEvent.click(level('Merge a branch'))
    const options = within(await screen.findByRole('listbox')).getAllByRole(
      'option',
    )
    expect(options.map(({ textContent }) => textContent)).toEqual([
      'A person approves',
      'Never',
    ])
  })

  it('saves what was chosen, and forgets it once it is saved', async () => {
    const job = { id: '3'.repeat(32), state: 'done', said: null, lines: [] }
    vi.mocked(saveAgentLevels).mockResolvedValue(job as never)
    vi.mocked(getHostJob).mockResolvedValue(job as never)
    state.permissions = { actions, admin: true }
    page()
    await userEvent.click(level('Load a table'))
    await userEvent.click(
      await screen.findByRole('option', { name: 'Runs at once' }),
    )
    await userEvent.click(button('Save'))
    expect(vi.mocked(saveAgentLevels).mock.lastCall?.[0].data).toEqual({
      env: 'dev',
      levels: { asset_run: 'auto' },
    })
    await waitFor(() => expect(screen.queryByText(/not saved/)).toBeNull())
    expect(invalidate).toHaveBeenCalled()
  })

  it('finds an action, and only shows others what an admin chose', async () => {
    state.permissions = { actions, admin: false }
    page()
    expect(screen.getByText('Only an admin can change this.')).toBeTruthy()
    await userEvent.type(
      screen.getByRole('searchbox', { name: 'Find an action' }),
      'merge',
    )
    expect(screen.queryByText('Load a table')).toBeNull()
    expect(screen.getByText('Merge a branch')).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Save' })).toBeNull()
  })
})
