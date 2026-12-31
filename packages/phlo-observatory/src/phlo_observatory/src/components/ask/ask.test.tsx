// @vitest-environment jsdom
/** Checks what someone sees while the model writes, and that nothing is saved without them. */
import * as React from 'react'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import { WithInstalled } from '@/lib/installed-pages.fixture'
import { keepChat } from '@/lib/kept-chat'
import { onePane } from '@/lib/panes/arrangement'
import { PanesContext } from '@/lib/panes/context'
import { forgetReads } from '@/lib/use-read'
import { AskLine, FixButton, useSqlWriter } from './ask-line'
import { AskedDetail } from './asked-detail'
import { AskButton, ChatPanel } from './chat'
import { SuggestedMetrics } from './suggested-metrics'
import { SuggestedModels, useModelIdeas } from './suggested-models'
import type { Panes } from '@/lib/panes/context'
import type {
  Ask,
  Offer,
  RecordedAsk,
  ShownPage,
  Suggestions,
} from '@/lib/data/api/assistant'
import type { HostJob } from '@/lib/data/api/host'
import type { AgentRequest, RequestStep } from '@/lib/data/api/requests'

const { api, navigate, assistant } = vi.hoisted(() => ({
  api: {
    askAssistant: vi.fn(),
    getAsk: vi.fn(),
    stopAsk: vi.fn(),
    addMetrics: vi.fn(),
    getSuggestions: vi.fn(),
    settleSuggestions: vi.fn(),
    startModel: vi.fn(),
    getChats: vi.fn(),
    getChat: vi.fn(),
    deleteChat: vi.fn(),
    doOffer: vi.fn(),
    dismissOffer: vi.fn(),
    getHostJob: vi.fn(),
    getChange: vi.fn(),
    getChanges: vi.fn(),
    runChange: vi.fn(),
    getAgentRequest: vi.fn(),
    decideAgentRequest: vi.fn(),
    undoAgentRequest: vi.fn(),
    getToolChange: vi.fn(),
    getPackagesChange: vi.fn(),
  },
  navigate: vi.fn(),
  assistant: {
    env: 'prod',
    owner: 'ada',
    ready: true,
    shows: true,
    open: true,
    setOpen: vi.fn(),
    full: false,
    fill: vi.fn(),
    leave: vi.fn(),
    chosen: { table: 'sales' },
    state: {
      model: 'small',
      stays_here: true,
      shows_rows: false,
      chat: { ready: true, why: null, model: 'large', where: 'Claude' },
    },
    sql: { current: '' },
  },
}))
const router = vi.hoisted(() => ({
  invalidate: vi.fn(),
  buildLocation: ({ to }: { to: string }) => ({ href: to }),
}))
vi.mock('@tanstack/react-router', async (original) => ({
  ...(await original()),
  useNavigate: () => navigate,
  useRouter: () => router,
  useRouterState: ({ select }: { select: (state: unknown) => unknown }) =>
    select({
      matches: [{ search: address }],
      location: { pathname: page, href: `${page}?env=prod&show=all` },
    }),
  Link: ({
    children,
    to,
    params,
    search,
    'aria-label': label,
  }: {
    children: React.ReactNode
    to: string
    params?: Record<string, string>
    search?: Record<string, string>
    'aria-label'?: string
  }) => (
    <a
      aria-label={label}
      href={`${to.replace(/\$(\w+)/g, (_, key: string) => params?.[key] ?? '')}?${new URLSearchParams(search)}`}
    >
      {children}
    </a>
  ),
}))
vi.mock('@/lib/data/api/assistant', async (original) => ({
  ...(await original()),
  ...api,
}))
vi.mock('@/lib/data/api/host', async (original) => ({
  ...(await original()),
  getHostJob: api.getHostJob,
}))
vi.mock('@/lib/data/api/requests', async (original) => ({
  ...(await original()),
  ...api,
}))
vi.mock('@/lib/data/api/tools', async (original) => ({
  ...(await original()),
  ...api,
}))
vi.mock('@/lib/data/api/changes', async (original) => ({
  ...(await original()),
  getChange: api.getChange,
  getChanges: api.getChanges,
  runChange: api.runChange,
  startModel: api.startModel,
}))
vi.mock('@/components/ask/assistant', async (original) => ({
  ...(await original()),
  useAssistant: () => assistant,
}))
vi.mock('@/components/phlo/action-availability', () => ({
  useActionPermission: () => ({ allowed: true, reason: null }),
}))
vi.mock('@/components/phlo/action-button', () => ({
  ActionButton: ({
    children,
    operation: _,
    ...props
  }: React.ComponentProps<'button'> & { operation: string }) => (
    <button {...props}>{children}</button>
  ),
}))

/** Where someone is, and whether their screen has room for the chat beside it. */
let page = '/'
let address: { chat?: string } = {}
let wide = true

const ask = (more: Partial<Ask>): Ask => ({
  id: 'a1',
  kind: 'sql',
  chat: null,
  text: null,
  goes_on: false,
  approve_all: false,
  asked_at: '2026-12-24T10:00:00Z',
  finished_at: '2026-12-24T10:00:03Z',
  state: 'done',
  doing: null,
  said: '',
  result: null,
  why: null,
  model: 'small',
  shown: [],
  ...more,
})

beforeEach(() => {
  vi.stubGlobal(
    'ResizeObserver',
    class {
      observe = vi.fn()
      disconnect = vi.fn()
    },
  )
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: query.includes('max-width') ? !wide : wide,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }))
  wide = true
  page = '/'
  address = {}
  window.sessionStorage.clear()
  assistant.full = false
  assistant.ready = true
  api.stopAsk.mockResolvedValue(undefined)
  forgetReads()
  api.getSuggestions.mockResolvedValue({ items: [] })
  api.settleSuggestions.mockResolvedValue('')
})
afterEach(() => {
  cleanup()
  vi.resetAllMocks()
  vi.unstubAllGlobals()
})

function Editor({ first }: { first: string }) {
  const [sql, setSql] = React.useState(first)
  const writer = useSqlWriter({ of: 'tab', sql, onWrite: setSql })
  return (
    <>
      <AskLine writer={writer} run="press Run" />
      <output aria-label="SQL">{sql}</output>
      <FixButton writer={writer} error="no column cty" />
    </>
  )
}
const sql = () => screen.getByLabelText('SQL').textContent
const written = (more = {}) =>
  ask({
    result: {
      sql: 'select city from sales',
      note: '',
      problem: null,
      tables: ['sales'],
      ...more,
    },
  })

const someId = expect.stringMatching(/^[0-9a-f]{32}$/)

describe('SQL from plain words', () => {
  it('writes it in the editor, says from what, and undoes it', async () => {
    api.askAssistant.mockResolvedValue(written())
    const { container } = render(<Editor first="select 1" />)
    await userEvent.type(
      screen.getByLabelText('Say what you want to know'),
      'cities{Enter}',
    )
    expect(
      await screen.findByText(/Changed, from sales\. Check it, then press Run/),
    ).toBeTruthy()
    expect(api.askAssistant).toHaveBeenCalledWith({
      data: {
        env: 'prod',
        ask: { id: someId, kind: 'sql', text: 'cities', sql: 'select 1' },
      },
    })
    expect(sql()).toBe('select city from sales')
    expect((await axe(container)).violations).toEqual([])
    await userEvent.click(screen.getByRole('button', { name: 'Undo' }))
    expect(sql()).toBe('select 1')
  })

  it('says what the engine still finds wrong', async () => {
    api.askAssistant.mockResolvedValue(written({ problem: 'no table sales' }))
    render(<Editor first="select cty" />)
    await userEvent.click(screen.getByRole('button', { name: 'Fix it' }))
    expect(await screen.findByText(/no table sales/)).toBeTruthy()
    expect(api.askAssistant.mock.calls[0][0].data.ask).toEqual({
      id: someId,
      kind: 'fix',
      sql: 'select cty',
      error: 'no column cty',
    })
  })

  it('leaves the SQL alone when it fails', async () => {
    api.askAssistant.mockResolvedValue(
      ask({ state: 'failed', why: 'This month’s limit is used up.' }),
    )
    render(<Editor first="select cty" />)
    await userEvent.click(screen.getByRole('button', { name: 'Fix it' }))
    expect(
      await screen.findByText('This month’s limit is used up.'),
    ).toBeTruthy()
    expect(sql()).toBe('select cty')
  })

  it('tells the model to stop when someone presses Stop', async () => {
    api.askAssistant.mockResolvedValue(ask({ state: 'working' }))
    api.getAsk.mockResolvedValue(ask({ state: 'working' }))
    render(<Editor first="select cty" />)
    await userEvent.click(screen.getByRole('button', { name: 'Fix it' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Stop' }))
    await waitFor(() =>
      expect(api.stopAsk).toHaveBeenCalledWith({
        data: { env: 'prod', id: 'a1' },
      }),
    )
    expect(sql()).toBe('select cty')
  })

  it('is not there without a model', () => {
    assistant.ready = false
    render(<Editor first="select cty" />)
    expect(screen.queryByLabelText('Say what you want to know')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Fix it' })).toBeNull()
  })
})

const idea = (name: string, needs: Array<string> = [], problem = '') => ({
  name,
  label: name,
  description: `About ${name}`,
  how: `sum(${name})`,
  problem: problem || null,
  needs,
  measure: { name, expr: name },
  metric: { name, measure: name },
})

function Metrics() {
  const [shown, show] = React.useState<string>()
  return (
    <SuggestedMetrics
      sources={[{ id: 'sales', relation: 'gold.sales' }]}
      shown={shown}
      onShow={show}
      onClose={vi.fn()}
    />
  )
}
const kept = (more: Partial<Suggestions>): Suggestions => ({
  ...ask({}),
  asset_id: null,
  settled: [],
  ...more,
})

describe('suggested models', () => {
  const model = (name: string) => ({
    name,
    why: `Why ${name}`,
    times: 0,
    people: 0,
    sql: 'select 1 as one',
    problem: null,
    columns: [],
    checks: [],
    built_from: ['sales'],
  })
  const round = (more: Partial<Suggestions> = {}) =>
    kept({
      kind: 'models',
      result: { items: ['a', 'b', 'c'].map(model), asked: 0, days: 30 },
      ...more,
    })
  function Models() {
    return <SuggestedModels ideas={useModelIdeas(true, vi.fn())} />
  }
  const line = (name: RegExp) => screen.findByRole('button', { name })
  const open = {
    id: 'sales-1',
    note: '',
    mine: true,
    builds: true,
    state: 'draft',
    tried: null,
    models: [{ model: 'sales', new: false }],
  }
  beforeEach(() => {
    api.getChanges.mockResolvedValue({ items: [], total: 0 })
    api.runChange.mockResolvedValue({})
  })

  it('puts the ticked ones in one change, which keeps the others', async () => {
    api.getSuggestions.mockResolvedValue({ items: [round()] })
    api.startModel.mockResolvedValue({ id: 'a-1', left_out: [{ model: 'b' }] })
    const { container } = render(<Models />)
    const together = await screen.findByRole('button', {
      name: 'Tick what you want in a change',
    })
    expect(together).toHaveProperty('disabled', true)
    await userEvent.click(screen.getByRole('checkbox', { name: 'a' }))
    await userEvent.click(screen.getByRole('checkbox', { name: 'c' }))
    expect((await axe(container)).violations).toEqual([])
    await userEvent.click(
      screen.getByRole('button', { name: 'Put these 2 in one change' }),
    )
    await waitFor(() => expect(navigate).toHaveBeenCalled())
    const text = (name: string) => ({
      name,
      sql: 'select 1 as one',
      note: `Why ${name}`,
      columns: {},
    })
    expect(api.startModel).toHaveBeenCalledWith({
      data: {
        env: 'prod',
        ...text('a'),
        origin: 'a suggestion',
        also: [text('c')],
        left_out: [text('b')],
        into: undefined,
      },
    })
    expect(api.settleSuggestions).toHaveBeenCalledWith({
      data: { env: 'prod', id: 'a1', items: ['a', 'b', 'c'], change: 'a-1' },
    })
    expect(api.runChange).toHaveBeenCalledWith({
      data: { env: 'prod', id: 'a-1', what: 'try' },
    })
  })

  it('adds one to a change that is open', async () => {
    api.getSuggestions.mockResolvedValue({ items: [round()] })
    api.startModel.mockResolvedValue({ id: 'sales-1', left_out: [] })
    api.getChanges.mockResolvedValue({ items: [open], total: 1 })
    render(<Models />)
    await userEvent.click(
      await screen.findByRole('checkbox', {
        name: 'Together with A change to sales',
      }),
    )
    await userEvent.click(screen.getByRole('checkbox', { name: 'a' }))
    await userEvent.click(screen.getByRole('button', { name: /change$/ }))
    await waitFor(() => expect(navigate).toHaveBeenCalled())
    expect(api.startModel.mock.calls[0][0].data).toMatchObject({
      name: 'a',
      into: 'sales-1',
    })
  })

  it('leads to the change that one is in', async () => {
    const settled = [{ item: 'b', change: 'b-1', live: false }]
    api.getSuggestions.mockResolvedValue({ items: [round({ settled })] })
    render(<Models />)
    expect(await screen.findByText('In a change')).toBeTruthy()
    await userEvent.click(await line(/^b/))
    expect(
      screen
        .getByRole('link', { name: 'Open its change' })
        .getAttribute('href'),
    ).toBe('/changes/b-1?env=prod')
    expect(screen.queryByRole('checkbox', { name: 'b' })).toBeNull()
  })

  it('puts one aside for good', async () => {
    api.getSuggestions.mockResolvedValue({ items: [round()] })
    render(<Models />)
    await userEvent.click(await line(/^a/))
    api.getSuggestions.mockResolvedValue({
      items: [round({ settled: [{ item: 'a', change: null, live: false }] })],
    })
    await userEvent.click(screen.getByRole('button', { name: 'Not useful' }))
    expect(screen.queryByRole('button', { name: /^a/ })).toBeNull()
    expect(api.settleSuggestions.mock.calls[0][0].data).toMatchObject({
      items: ['a'],
      change: null,
    })
  })

  it('goes on with an answer that someone left', async () => {
    api.getSuggestions.mockResolvedValue({
      items: [
        round({ state: 'working', result: null, doing: 'Drafting 2 of 3' }),
      ],
    })
    api.getAsk.mockResolvedValue(round({ state: 'working' }))
    const { unmount } = render(<Models />)
    expect(await screen.findByText('Drafting 2 of 3…')).toBeTruthy()
    expect(await line(/^a/)).toBeTruthy()
    unmount()
    expect(api.stopAsk).not.toHaveBeenCalled()
  })

  it('leaves out an answer of which nothing is open', async () => {
    const settled = ['a', 'b', 'c'].map((item) => ({
      item,
      change: null,
      live: false,
    }))
    const older = round({ id: 'a0' })
    api.getSuggestions.mockResolvedValue({
      items: [round({ settled }), older],
    })
    render(<Models />)
    await waitFor(() => expect(api.getSuggestions).toHaveBeenCalled())
    expect(screen.queryByRole('button', { name: /^a/ })).toBeNull()
  })
})

describe('suggested metrics', () => {
  it('offers what was left before, and waits for what it needs', async () => {
    api.getSuggestions.mockResolvedValue({
      items: [
        kept({
          kind: 'metrics',
          asset_id: 'sales',
          result: {
            items: [idea('units'), idea('per_order', ['units']), idea('days')],
            splits: [],
          },
          settled: [{ item: 'units', change: 'sales-1', live: false }],
        }),
      ],
    })
    const { container } = render(<Metrics />)
    await userEvent.click(
      await screen.findByRole('button', { name: 'gold.sales' }),
    )
    expect(
      screen.getByRole('link', { name: 'In a change' }).getAttribute('href'),
    ).toBe('/changes/sales-1?env=prod')
    expect(screen.getByText(/It needs units\. Put the change/)).toBeTruthy()
    expect((await axe(container)).violations).toEqual([])
    await userEvent.click(
      screen.getByRole('button', { name: 'Discard the others' }),
    )
    expect(api.settleSuggestions.mock.calls[0][0].data).toMatchObject({
      items: ['per_order', 'days'],
      change: null,
    })
  })

  it('adds only what is ticked, with what it needs', async () => {
    api.askAssistant.mockResolvedValue(
      ask({
        kind: 'metrics',
        result: {
          items: [
            idea('units'),
            idea('per_order', ['units']),
            idea('broken', [], 'There is no column broken.'),
          ],
          splits: [],
        },
      }),
    )
    api.addMetrics.mockResolvedValue({ id: 'c1' })
    render(<Metrics />)
    await userEvent.click(screen.getByLabelText('Table to count from'))
    await userEvent.click(screen.getByRole('option', { name: 'gold.sales' }))
    await userEvent.click(screen.getByRole('button', { name: /Suggest/ }))
    expect(await screen.findByText('There is no column broken.')).toBeTruthy()
    const add = () => screen.getByRole('button', { name: /to a change/ })
    expect(add().textContent).toBe('Add 2 to a change')

    const [units, perOrder] = screen.getAllByRole('checkbox')
    await userEvent.click(units)
    expect(add()).toHaveProperty('disabled', true)
    await userEvent.click(perOrder)
    expect(units.getAttribute('aria-checked')).toBe('true')

    await userEvent.click(add())
    expect(api.addMetrics).toHaveBeenCalledWith({
      data: {
        env: 'prod',
        asset_id: 'sales',
        dimensions: [],
        measures: [idea('units').measure, idea('per_order').measure],
        metrics: [idea('units').metric, idea('per_order').metric],
      },
    })
    await waitFor(() =>
      expect(navigate).toHaveBeenCalledWith(
        expect.objectContaining({ params: { changeId: 'c1' } }),
      ),
    )
  })
})

describe('what an admin sees of a question', () => {
  it('has what went out, word for word', async () => {
    const recorded: RecordedAsk = {
      ...ask({ text: 'cities', shown: ['the names of tables'] }),
      person: 'sam@example.com',
      role: 'analyst',
      provider: 'own',
      read: 1200,
      wrote: 34,
      sent: [
        {
          model: 'small',
          task: 'Write one query.',
          turns: [
            { who: 'person', text: 'cities, please' },
            {
              who: 'model',
              text: '',
              calls: [{ name: 'find_tables', given: { words: 'city' } }],
            },
          ],
        },
      ],
    }
    const { container } = render(
      <AskedDetail ask={recorded} zone="UTC" onBack={vi.fn()} />,
    )
    expect(screen.getByText('sam@example.com, as analyst')).toBeTruthy()
    expect(screen.getByText('cities, please')).toBeTruthy()
    expect(screen.getByText('find_tables {"words":"city"}')).toBeTruthy()
    expect(screen.getByText('The names of tables.')).toBeTruthy()
    expect((await axe(container)).violations).toEqual([])
  })
})

describe('the chat', () => {
  const answer = ask({
    id: 'q1',
    kind: 'chat',
    chat: 'c1',
    text: 'Who uses it?',
    said: 'gold.daily is made from it.',
    result: {
      steps: [{ kind: 'lineage', text: 'What sales feeds' }],
      queries: [{ sql: 'select 1', problem: null }],
      tables: [{ name: 'gold.daily', asset_id: 'daily' }],
    },
  })
  const say = (words: string) =>
    userEvent.type(
      screen.getByLabelText('Ask Flo', { selector: 'textarea' }),
      words,
    )

  it('takes the page along, and links what it names', async () => {
    api.askAssistant.mockResolvedValue(answer)
    const { container } = render(<ChatPanel />, { wrapper: WithInstalled })
    await say('Who uses it?{Enter}')
    const link = await screen.findByRole('link', { name: 'gold.daily' })
    expect(link.getAttribute('href')).toBe('/assets/daily?env=prod')
    expect(
      screen.getByRole('link', { name: 'Open in Query' }).getAttribute('href'),
    ).toBe('/query?env=prod&sql=select+1')
    expect(api.askAssistant.mock.calls[0][0].data.ask).toEqual({
      id: someId,
      kind: 'chat',
      text: 'Who uses it?',
      chat: undefined,
      about: { table: 'sales', open: ['/?show=all'] },
      approve_all: false,
    })
    expect((await axe(container)).violations).toEqual([])

    await userEvent.click(
      screen.getByRole('button', { name: 'Leave out sales' }),
    )
    await say('And then?{Enter}')
    await waitFor(() => expect(api.askAssistant).toHaveBeenCalledTimes(2))
    expect(api.askAssistant.mock.calls[1][0].data.ask).toMatchObject({
      chat: 'c1',
      about: {},
    })
  })

  it('gives the words back when they never arrived', async () => {
    api.askAssistant.mockRejectedValue(new Error('No connection.'))
    render(<ChatPanel />)
    await say('Who uses it?{Enter}')
    expect(await screen.findByText('No connection.')).toBeTruthy()
    expect(screen.getByDisplayValue('Who uses it?')).toBeTruthy()
  })

  describe('approving all actions', () => {
    const picker = () =>
      screen.getByRole('combobox', { name: 'Before it does something' })
    const sent = () =>
      api.askAssistant.mock.calls.map(([{ data }]) => data.ask.approve_all)

    it('is a choice for one chat', async () => {
      api.askAssistant.mockResolvedValue(answer)
      const { container } = render(<ChatPanel />)
      expect(picker().textContent).toBe('Ask for every action')
      await userEvent.click(picker())
      await userEvent.click(
        await screen.findByRole('option', { name: 'Approve all actions' }),
      )
      expect(
        screen.getByText(/A web page or file that it reads could mislead it/),
      ).toBeTruthy()
      expect((await axe(container)).violations).toEqual([])
      await say('Fix it{Enter}')
      await screen.findByText(/is made from it/)
      await userEvent.click(screen.getByRole('button', { name: 'New chat' }))
      expect(picker().textContent).toBe('Ask for every action')
      await say('Fix it{Enter}')
      await waitFor(() => expect(sent()).toEqual([true, false]))
    })

    it('is as it was in an earlier chat', async () => {
      api.getChats.mockResolvedValue({
        items: [{ id: 'c1', title: 'Fix it', last_at: answer.asked_at }],
      })
      api.getChat.mockResolvedValue({
        items: [{ ...answer, approve_all: true, shown: ['pages on the web'] }],
      })
      render(<ChatPanel />)
      await userEvent.click(
        screen.getByRole('button', { name: 'Earlier chats' }),
      )
      await userEvent.click(
        await screen.findByRole('button', { name: /^Fix it/ }),
      )
      await waitFor(() =>
        expect(picker().textContent).toBe('Approve all actions'),
      )
    })
  })

  it('opens and deletes earlier chats', async () => {
    api.getChats.mockResolvedValue({
      items: [{ id: 'c1', title: 'Who uses it?', last_at: answer.asked_at }],
    })
    api.getChat.mockResolvedValue({ items: [answer] })
    api.deleteChat.mockResolvedValue(undefined)
    render(<ChatPanel />)
    const list = () =>
      userEvent.click(screen.getByRole('button', { name: 'Earlier chats' }))
    await list()
    await userEvent.click(
      await screen.findByRole('button', { name: /^Who uses it/ }),
    )
    expect(await screen.findByText(/is made from it/)).toBeTruthy()
    await list()
    await userEvent.click(
      await screen.findByRole('button', { name: /^Delete the chat/ }),
    )
    // The chat that was open is gone with it.
    expect(await screen.findByText('Ask about your lakehouse')).toBeTruthy()
  })

  it('is still there after the page is loaded again, until a new one begins', async () => {
    api.askAssistant.mockResolvedValue(answer)
    api.getChat.mockResolvedValue({ items: [answer] })
    const first = render(<ChatPanel />)
    await userEvent.type(
      screen.getByRole('textbox', { name: 'Ask Flo' }),
      'Who?{Enter}',
    )
    await screen.findByText(/is made from it/)
    first.unmount()

    const second = render(<ChatPanel />)
    expect(await screen.findByText(/is made from it/)).toBeTruthy()
    expect(api.getChat).toHaveBeenCalledWith({
      data: { env: 'prod', id: answer.chat },
    })
    // Whoever loads a page again goes on there, and not in the chat.
    expect(document.activeElement).toBe(document.body)
    await userEvent.click(screen.getByRole('button', { name: 'New chat' }))
    second.unmount()

    render(<ChatPanel />)
    expect(await screen.findByText('Ask about your lakehouse')).toBeTruthy()
    expect(api.getChat).toHaveBeenCalledTimes(1)
  })

  it('opens from the menu beside the page, or as a page', async () => {
    const { rerender } = render(<AskButton env="prod" />)
    const beside = () => screen.getByRole('button', { name: /Ask Flo/ })
    const whole = () => screen.getByRole('link', { name: /whole page/ })
    expect(beside().getAttribute('aria-pressed')).toBe('true')
    expect(whole().getAttribute('href')).toBe('/ask?env=prod')
    assistant.full = true
    rerender(<AskButton env="prod" />)
    expect(beside().getAttribute('aria-pressed')).toBe('false')
    await userEvent.click(beside())
    expect(assistant.leave).toHaveBeenCalledWith(true)
  })

  it('says why the chat from before did not open', async () => {
    keepChat('ada', { chat: 'c9' })
    api.getChat.mockRejectedValue(new Error('It is gone.'))
    render(<ChatPanel />)
    expect(await screen.findByText(/did not open: It is gone/)).toBeTruthy()
    await userEvent.click(screen.getByRole('button', { name: 'New chat' }))
    expect(screen.queryByText(/did not open/)).toBeNull()
  })

  describe('what it offers', () => {
    const notDone = {
      why: 'It helps.',
      dismissed: false,
      change: null,
      job: null,
    }
    const offered = {
      kind: 'request' as const,
      title: 'Run a command',
      why: 'It helps.',
      request: '1'.repeat(32),
    }
    const step = (more: Partial<RequestStep> = {}): RequestStep => ({
      number: 1,
      action: 'command_run',
      title: 'Run a command',
      target: 'python shop.py trade 2026-12-20',
      area: 'This computer',
      arguments: { command: 'python shop.py trade 2026-12-20' },
      ends: false,
      sign_with: null,
      secrets: [],
      optional: [],
      changes: [],
      foretold: null,
      state: 'waiting',
      said: null,
      result: null,
      ...more,
    })
    const request = (more: Partial<AgentRequest> = {}): AgentRequest => ({
      id: offered.request,
      title: 'Run a command',
      why: 'It helps.',
      asked_name: 'ada',
      through: 'chat',
      asked_at: answer.asked_at,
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
    const decided = { decided_name: 'ada', decided_at: answer.asked_at }
    const goingOn = (text: string, said: string) =>
      ask({ ...answer, id: 'q2', goes_on: true, text, said, result: null })
    const models = {
      ...notDone,
      kind: 'models' as const,
      files: [
        {
          path: 'models/shop.sql',
          before: 'import a\nimport b\n',
          content: 'import a\nimport c\n',
          added: 1,
          removed: 1,
        },
      ],
    }
    const offering = (...offers: Array<Offer>) =>
      ask({
        ...answer,
        id: 'q1',
        said: 'Here.',
        result: { steps: [], queries: [], tables: [], offers },
      })
    const job = (state: HostJob['state'], said: string | null = null) => ({
      id: 'j1',
      kind: 'commands.run',
      title: 'Run a command',
      details: {},
      asked_by: 'ada',
      asked_at: answer.asked_at,
      state,
      started_at: null,
      finished_at: null,
      left_alone: false,
      said,
      result: null,
      lines: [],
    })
    const press = (name: string) =>
      userEvent.click(screen.getByRole('button', { name }))

    it('asks for what a person can approve, and goes on once it was done', async () => {
      api.askAssistant.mockResolvedValueOnce(offering(offered))
      api.askAssistant.mockResolvedValueOnce(
        goingOn('Run a command: done', 'All is well.'),
      )
      api.getAgentRequest.mockResolvedValueOnce(request())
      api.getAgentRequest.mockResolvedValue(
        request({
          ...decided,
          state: 'done',
          steps: [step({ state: 'done' })],
        }),
      )
      const { container } = render(<ChatPanel />)
      await say('Fix it{Enter}')
      expect(await screen.findByText(step().target ?? '')).toBeTruthy()
      expect((await axe(container)).violations).toEqual([])
      expect(api.decideAgentRequest).not.toHaveBeenCalled()

      await press('Run a command')
      expect(api.decideAgentRequest.mock.calls[0][0].data).toMatchObject({
        id: offered.request,
        decision: 'approve',
      })
      expect(await screen.findByText('Approved by ada, and done.')).toBeTruthy()
      expect(await screen.findByText('All is well.')).toBeTruthy()
      expect(api.askAssistant.mock.calls[1][0].data.ask).toMatchObject({
        chat: 'c1',
        after: { ask: 'q1', number: 0 },
      })
      expect(screen.queryByRole('button', { name: 'Dismiss' })).toBeNull()
    })

    const away = new Error('phlo API is unreachable.')
    const isStarting = /phlo is starting again/

    it('shows what installing something changes', async () => {
      api.askAssistant.mockResolvedValue(offering(offered))
      const install = {
        action: 'tools.add',
        target: 'reports',
        arguments: { name: 'reports' },
      }
      api.getAgentRequest.mockResolvedValue(request({ steps: [step(install)] }))
      api.getToolChange.mockResolvedValue({
        looking: false,
        said: null,
        result: {
          starts: [],
          stops: [],
          restarts: [{ name: 'phlo-api', description: '' }],
          packages: ['phlo-reports'],
          removes_packages: [],
          moves_packages: ['pandas 2.1 to 2.3'],
          passwords: [],
          needs: [],
          taken_ports: [],
          no_containers: null,
          settings: [],
          complete: true,
        },
      })
      const { container } = render(<ChatPanel />)
      await say('A report{Enter}')
      expect(
        await screen.findByText('The project gets the package phlo-reports'),
      ).toBeTruthy()
      expect(screen.getByText('pandas 2.1 to 2.3.')).toBeTruthy()
      expect(screen.getByText(/These pages come back/)).toBeTruthy()
      expect(api.getToolChange.mock.calls[0][0].data).toEqual({
        env: 'prod',
        name: 'reports',
        way: 'add',
      })
      expect((await axe(container)).violations).toEqual([])
    })

    it('waits while what was approved starts phlo again', async () => {
      api.askAssistant.mockResolvedValueOnce(offering(offered))
      api.askAssistant.mockResolvedValueOnce(goingOn('Added', 'It is in.'))
      const left = step({ number: 2, title: 'Load it', target: 'orders' })
      const steps = [step({ state: 'done' }), left]
      api.getAgentRequest
        .mockResolvedValueOnce(request({ ...decided, state: 'running' }))
        .mockRejectedValueOnce(away)
        .mockResolvedValueOnce(
          request({ ...decided, state: 'paused', interrupted: true, steps }),
        )
      // What is left was approved already, so nobody is asked about it.
      api.decideAgentRequest.mockResolvedValue(
        request({ ...decided, state: 'done', steps }),
      )
      render(<ChatPanel />)
      await say('Add it{Enter}')
      expect(
        await screen.findByText(isStarting, {}, { timeout: 3000 }),
      ).toBeTruthy()
      expect(
        await screen.findByText('It is in.', {}, { timeout: 4000 }),
      ).toBeTruthy()
      expect(screen.queryByText(isStarting)).toBeNull()
      expect(screen.queryByText('phlo API is unreachable.')).toBeNull()
      expect(api.decideAgentRequest.mock.calls[0][0].data).toEqual({
        env: 'prod',
        id: offered.request,
        decision: 'go_on',
      })
    }, 10_000)

    it('goes on once after a restart that cut the answer off', async () => {
      const working = ask({ ...offering(), state: 'working', result: null })
      const last = { ...decided, state: 'done' as const, ahead: true }
      api.askAssistant.mockResolvedValueOnce(working)
      api.getAsk.mockRejectedValueOnce(away).mockResolvedValue({
        ...offering(offered, { ...models, kind: 'models' }),
        said: '',
        state: 'cut_off',
      })
      api.askAssistant.mockResolvedValueOnce(
        goingOn('phlo started again, and Flo goes on', 'All is well.'),
      )
      api.getAgentRequest
        .mockResolvedValueOnce(request({ ...last, state: 'running' }))
        .mockResolvedValue(request(last))
      render(<ChatPanel />)
      await say('Restart it{Enter}')
      expect(await screen.findByText(isStarting)).toBeTruthy()
      expect(
        await screen.findByText('All is well.', {}, { timeout: 4000 }),
      ).toBeTruthy()
      expect(
        await screen.findByText(
          'Approved ahead by ada, and done.',
          {},
          {
            timeout: 3000,
          },
        ),
      ).toBeTruthy()
      expect(api.askAssistant.mock.calls[1][0].data.ask).toEqual({
        kind: 'chat',
        chat: 'c1',
        after_restart: 'q1',
      })
      // The end of what it did by itself is no second reason to go on.
      expect(api.askAssistant).toHaveBeenCalledTimes(2)
      // The next answer has what nobody could press yet.
      expect(screen.queryByRole('button', { name: 'Put it live' })).toBeNull()
    }, 10_000)

    it('asks before it goes on with something old', async () => {
      const old = { ...offering(), state: 'cut_off' as const }
      api.getChats.mockResolvedValue({
        items: [{ id: 'c1', title: 'Fix it', last_at: old.asked_at }],
      })
      api.getChat.mockResolvedValue({ items: [old] })
      api.askAssistant.mockResolvedValue(goingOn('Back', 'All is well.'))
      render(<ChatPanel />)
      await press('Earlier chats')
      await userEvent.click(
        await screen.findByRole('button', { name: /^Fix it/ }),
      )
      expect(await screen.findByText(/before this was finished/)).toBeTruthy()
      expect(api.askAssistant).not.toHaveBeenCalled()
      await press('Go on')
      expect(await screen.findByText('All is well.')).toBeTruthy()
      expect(screen.queryByText(/before this was finished/)).toBeNull()
    })

    it.each([
      ['Load both days', 2],
      ['', 1],
    ])('goes on after a no only with a reason: “%s”', async (reason, asks) => {
      api.askAssistant.mockResolvedValueOnce(offering(offered))
      api.askAssistant.mockResolvedValueOnce(
        goingOn('Run a command: they said no', 'Then so.'),
      )
      api.getAgentRequest.mockResolvedValueOnce(request())
      api.getAgentRequest.mockResolvedValue(
        request({ ...decided, state: 'rejected', reason: reason || null }),
      )
      render(<ChatPanel />)
      await say('Fix it{Enter}')
      await screen.findByText(step().target ?? '')
      await press('Dismiss')
      if (reason)
        await userEvent.type(
          screen.getByRole('textbox', { name: /What should be different/ }),
          reason,
        )
      await press('Dismiss')
      expect(await screen.findByText('Dismissed by ada.')).toBeTruthy()
      expect(api.askAssistant).toHaveBeenCalledTimes(asks)
    })

    it('shows each step of a plan, and undoes what it can', async () => {
      const done = request({
        ...decided,
        title: 'Load the missing day',
        state: 'done',
        steps: [
          step({ state: 'done' }),
          step({ number: 2, title: 'Load tables', state: 'done' }),
        ],
        way_back: ['Change a file of the project'],
      })
      const back = request({
        ...decided,
        id: '2'.repeat(32),
        title: 'Undo: Load the missing day',
        state: 'done',
        undoes: done.id,
      })
      api.askAssistant.mockResolvedValue(offering(offered))
      api.getAgentRequest.mockImplementation(({ data: { id } }) =>
        Promise.resolve(id === back.id ? back : done),
      )
      api.undoAgentRequest.mockResolvedValue(back)
      render(<ChatPanel />)
      await say('Fix it{Enter}')
      expect(await screen.findByText('2. Load tables')).toBeTruthy()
      await press('Undo it')
      expect(
        await screen.findByText(/^Undo: Load the missing day\./),
      ).toBeTruthy()
      // The pages beside the chat show it too.
      expect(router.invalidate).toHaveBeenCalled()
      // It was over before this page saw it, so there is nothing to go on from.
      expect(api.askAssistant).toHaveBeenCalledTimes(1)
    })

    it('puts a change to a model away', async () => {
      api.askAssistant.mockResolvedValue(offering(models))
      api.dismissOffer.mockResolvedValue(
        offering({ ...models, dismissed: true }),
      )
      render(<ChatPanel />)
      await say('Fix it{Enter}')
      const lines = await screen.findByRole('list', {
        name: 'Lines of models/shop.sql',
      })
      expect(lines.textContent).toContain('Gone: import b')
      expect(lines.textContent).toContain('New: import c')
      await press('Dismiss')
      expect(await screen.findByText('You dismissed it.')).toBeTruthy()
      expect(screen.queryByRole('button', { name: 'Put it live' })).toBeNull()
    })

    it('says why it did not work, and can try again', async () => {
      api.askAssistant.mockResolvedValue(offering({ ...models, job: 'j1' }))
      api.getHostJob.mockResolvedValue(job('failed', 'It does not load.'))
      render(<ChatPanel />)
      await say('Fix it{Enter}')
      expect(await screen.findByText('It does not load.')).toBeTruthy()
      expect(screen.getByRole('button', { name: 'Try again' })).toBeTruthy()
    })

    it('keeps a change to a model to try first', async () => {
      api.askAssistant.mockResolvedValueOnce(offering(models))
      api.askAssistant.mockResolvedValueOnce(
        ask({
          ...answer,
          id: 'q2',
          goes_on: true,
          text: 'Change shop.sql: kept as a change',
          said: 'Try it on a copy next.',
          result: null,
        }),
      )
      api.doOffer.mockResolvedValue(offering({ ...models, change: 'c9' }))
      render(<ChatPanel />)
      await say('Fix it{Enter}')
      await screen.findByRole('button', { name: 'Put it live' })
      await press('Keep it to try first')
      const link = await screen.findByRole('link', { name: 'Open the change' })
      expect(link.getAttribute('href')).toBe('/changes/c9?env=prod')
      expect(api.doOffer.mock.calls[0][0].data.keep).toBe(true)
      expect(await screen.findByText('Try it on a copy next.')).toBeTruthy()
      expect(api.askAssistant).toHaveBeenCalledTimes(2)
    })

    describe('descriptions', () => {
      const draft = { unsure: '', before: null }
      const drafts = {
        ...notDone,
        kind: 'descriptions' as const,
        tables: [
          {
            asset_id: 'sales',
            table: 'gold.sales',
            description: { ...draft, text: 'One row per day.' },
            columns: [
              { ...draft, name: 'city', text: 'The city.' },
              { ...draft, name: 'amount', text: 'Paid.', unsure: 'In euros?' },
            ],
          },
          {
            asset_id: 'orders',
            table: 'raw.orders',
            description: null,
            columns: [{ ...draft, name: 'id', text: 'Its number.' }],
          },
        ],
      }
      const show = async () => {
        api.askAssistant.mockResolvedValueOnce(offering(drafts))
        api.askAssistant.mockResolvedValue(
          ask({ ...answer, id: 'q2', goes_on: true, result: null }),
        )
        render(<ChatPanel />)
        await say('Describe everything{Enter}')
        await screen.findByText('Describe 2 tables, 3 columns')
      }

      it('saves them as someone left them', async () => {
        await show()
        await press('Change the draft for city')
        const field = screen.getByRole('textbox', {
          name: 'Description of city',
        })
        await userEvent.clear(field)
        await userEvent.type(field, 'Where they live.{Enter}')
        await press('Leave out id')
        api.doOffer.mockResolvedValue(offering({ ...drafts, change: 'c9' }))
        await press('Save 3 descriptions')
        expect(api.doOffer.mock.calls[0][0].data.words).toEqual([
          { asset_id: 'sales', column: 'city', text: 'Where they live.' },
          { asset_id: 'orders', column: 'id', text: '' },
        ])
        await screen.findByRole('link', { name: 'Open the change' })
        expect(screen.queryByRole('button', { name: /^Save/ })).toBeNull()
        expect(
          screen.queryByRole('button', { name: /^Change the draft/ }),
        ).toBeNull()
      })

      it('shows only those to check, and puts one back', async () => {
        await show()
        await press('Show only those')
        expect(screen.getByText('Not sure. In euros?')).toBeTruthy()
        expect(screen.queryByText('The city.')).toBeNull()
        await press('Leave out amount')
        expect(
          screen.getByRole('button', { name: 'Save 3 descriptions' }),
        ).toBeTruthy()
        await press('Put amount back')
        await press('Show all')
        expect(screen.getByText('The city.')).toBeTruthy()
        expect(
          screen.getByRole('button', { name: 'Save 4 descriptions' }),
        ).toBeTruthy()
      })
    })

    it.each([
      ['j1', 'live'],
      ['a-newer-one', 'undone'],
    ])(
      'follows a model that goes live without being an admin, with %s there',
      async (id, state) => {
        const live = {
          ...models,
          change: 'c9',
          job: 'j1',
        }
        api.askAssistant.mockResolvedValue(offering(live))
        api.getHostJob.mockRejectedValue(new Error('Only for admins.'))
        api.getChange.mockResolvedValue({ state, job: { ...job('done'), id } })
        render(<ChatPanel />)
        await say('Fix it{Enter}')
        expect(
          await screen.findByText('It is live, and the tables are built.'),
        ).toBeTruthy()
        expect(api.getHostJob).not.toHaveBeenCalled()
      },
    )

    it('says so when it is refused', async () => {
      api.askAssistant.mockResolvedValue(offering(models))
      api.doOffer.mockRejectedValue(new Error('This was done already.'))
      render(<ChatPanel />)
      await say('Fix it{Enter}')
      await screen.findByRole('button', { name: 'Put it live' })
      await press('Put it live')
      expect(await screen.findByText('This was done already.')).toBeTruthy()
    })
  })

  describe('pages', () => {
    const orders = {
      page: 'tables' as const,
      of: 'orders_by_city',
      title: 'gold.orders_by_city',
      now: true,
      beside: false,
      show: {},
    }
    const showing = (...pages: Array<ShownPage>) =>
      ask({
        id: 'q1',
        kind: 'chat',
        chat: 'c1',
        text: 'Take me there',
        said: 'It has one row for each city.',
        result: { pages },
      })
    const button = () =>
      screen.findByRole('link', { name: 'Open gold.orders_by_city' })

    it('takes someone to the page that they asked for', async () => {
      api.askAssistant.mockResolvedValue(showing(orders))
      render(<ChatPanel />)
      await say('Take me there{Enter}')
      expect((await button()).getAttribute('href')).toBe(
        '/assets/orders_by_city?env=prod',
      )
      expect(navigate).toHaveBeenCalledExactlyOnceWith({
        to: '/assets/$assetId',
        params: { assetId: 'orders_by_city' },
        search: { env: 'prod' },
      })
      expect(assistant.setOpen).not.toHaveBeenCalled()
    })

    it('only has a button when nobody asked to be taken there', async () => {
      api.askAssistant.mockResolvedValue(showing({ ...orders, now: false }))
      render(<ChatPanel />)
      await say('Make it{Enter}')
      await button()
      expect(navigate).not.toHaveBeenCalled()
    })

    it.each([
      ['a field', '/people', <input key="1" aria-label="Name" />, true],
      ['a search', '/people', <input key="2" type="search" />, false],
      ['a query', '/query', <input key="3" aria-label="SQL" />, false],
    ])(
      'looks out for what was typed in %s of the page',
      async (_, path, field, stays) => {
        page = path
        api.askAssistant.mockResolvedValue(showing(orders))
        render(
          <>
            <main id="main-content">{field}</main>
            <ChatPanel />
          </>,
        )
        await userEvent.type(
          screen.getByRole('main').firstElementChild!,
          'something',
        )
        await say('Take me there{Enter}')
        await button()
        expect(navigate).toHaveBeenCalledTimes(stays ? 0 : 1)
        expect(
          screen.queryAllByText(/something on this page that you may not/),
        ).toHaveLength(stays ? 1 : 0)
        // It is about this moment, so the next question takes it away.
        api.askAssistant.mockResolvedValue({
          ...ask({ id: 'q2', kind: 'chat', chat: 'c1', text: 'Thanks' }),
          said: 'You are welcome.',
        })
        await say('Thanks{Enter}')
        await screen.findByText('You are welcome.')
        expect(
          screen.queryByText(/something on this page that you may not/),
        ).toBeNull()
      },
    )

    it('opens as many beside each other as there is room for', async () => {
      const opened: Array<string> = []
      const panes = {
        now: onePane,
        openBeside: (href: string) => {
          opened.push(href)
          return opened.length < 3
        },
        routerOf: () => undefined,
        change: vi.fn(),
      } as unknown as Panes
      const failed = { ...orders, page: 'runs' as const, of: null }
      const runs = { ...failed, beside: true, show: { state: 'failed' } }
      const others = ['logs', 'map'] as const
      api.askAssistant.mockResolvedValue(
        showing(
          orders,
          { ...runs, title: 'All runs, failed' },
          ...others.map((name) => ({ ...runs, page: name, title: name })),
        ),
      )
      render(
        <PanesContext value={panes}>
          <ChatPanel />
        </PanesContext>,
      )
      await say('Show me all of it{Enter}')
      expect(
        (
          await screen.findByRole('link', { name: 'Open All runs, failed' })
        ).getAttribute('href'),
      ).toBe('/runs?state=failed&env=prod')
      expect(navigate).toHaveBeenCalledOnce()
      expect(opened).toEqual(['/runs', '/logs', '/map'])
      expect(screen.getByText(/no room for all of them/)).toBeTruthy()
    })

    it('leaves someone who went elsewhere where they are', async () => {
      let reply = (_: Ask) => {}
      api.askAssistant.mockReturnValue(
        new Promise<Ask>((resolve) => {
          reply = resolve
        }),
      )
      const { rerender } = render(<ChatPanel />)
      await say('Take me there{Enter}')
      page = '/runs'
      rerender(<ChatPanel />)
      reply(showing(orders))
      await button()
      expect(navigate).not.toHaveBeenCalled()
    })

    it('makes room for the page on a phone', async () => {
      wide = false
      api.askAssistant.mockResolvedValue(showing(orders))
      render(<ChatPanel />)
      await say('Take me there{Enter}')
      await button()
      expect(assistant.setOpen).toHaveBeenCalledWith(false)
      expect(navigate).toHaveBeenCalledOnce()
    })
  })

  describe('as a page', () => {
    const earlier = {
      items: [{ id: 'c1', title: 'Who uses it?', last_at: answer.asked_at }],
    }
    beforeEach(() => {
      page = '/ask'
      assistant.full = true
      api.getChats.mockResolvedValue(earlier)
    })

    it('makes way for the pages before it opens them beside each other', async () => {
      const steps: Array<string> = []
      navigate.mockImplementationOnce(async () => {
        await Promise.resolve()
        steps.push('there')
      })
      const panes = {
        now: onePane,
        openBeside: (href: string) => {
          steps.push(href)
          return true
        },
        routerOf: () => undefined,
        change: vi.fn(),
      } as unknown as Panes
      const runs = {
        page: 'runs' as const,
        of: null,
        title: 'All runs',
        now: true,
        beside: true,
        show: {},
      }
      api.askAssistant.mockResolvedValue({
        ...answer,
        result: {
          pages: [runs, { ...runs, page: 'logs' as const, title: 'Logs' }],
        },
      })
      render(
        <PanesContext value={panes}>
          <ChatPanel />
        </PanesContext>,
      )
      await say('What went wrong?{Enter}')
      await waitFor(() => expect(steps).toEqual(['there', '/logs']))
    })

    it('is what the page is about, with the earlier chats beside it', async () => {
      const { container } = render(<ChatPanel />)
      expect(screen.getByRole('main').id).toBe('main-content')
      expect(
        screen.getByRole('heading', { level: 1, name: 'Flo' }),
      ).toBeTruthy()
      await screen.findByRole('button', { name: /^Who uses it/ })
      expect(screen.queryByRole('button', { name: 'Earlier chats' })).toBeNull()
      expect((await axe(container)).violations).toEqual([])
      await userEvent.click(
        screen.getByRole('button', { name: 'Put it beside a page' }),
      )
      expect(assistant.leave).toHaveBeenLastCalledWith(true)
      await userEvent.click(screen.getByRole('button', { name: 'Close' }))
      expect(assistant.leave).toHaveBeenLastCalledWith(false)
    })

    it('has the earlier chats behind a button on a phone', async () => {
      wide = false
      render(<ChatPanel />)
      expect(screen.queryByRole('button', { name: /^Who uses it/ })).toBeNull()
      await userEvent.click(
        screen.getByRole('button', { name: 'Earlier chats' }),
      )
      await screen.findByRole('button', { name: /^Who uses it/ })
    })

    it('goes on with the same chat, and has it in its address', async () => {
      page = '/'
      assistant.full = false
      api.askAssistant.mockResolvedValue(answer)
      const { rerender } = render(<ChatPanel />)
      await say('Who uses it?{Enter}')
      await screen.findByText(/is made from it/)
      await say('And then')
      await userEvent.click(
        screen.getByRole('button', { name: 'Open as a page' }),
      )
      expect(assistant.fill).toHaveBeenCalledWith({ table: 'sales' })
      page = '/ask'
      assistant.full = true
      rerender(<ChatPanel />)
      expect(screen.getByText(/is made from it/)).toBeTruthy()
      expect(screen.getByDisplayValue('And then')).toBeTruthy()
      expect(navigate).toHaveBeenCalledExactlyOnceWith({
        to: '/ask',
        search: { env: 'prod', chat: 'c1' },
        replace: true,
      })
    })

    it('leaves the keyboard to the page that someone goes on to', () => {
      const { rerender } = render(<ChatPanel />)
      const field = screen.getByLabelText('Ask Flo', { selector: 'textarea' })
      expect(document.activeElement).toBe(field)
      field.blur()
      page = '/runs'
      assistant.full = false
      rerender(<ChatPanel />)
      expect(document.activeElement).not.toBe(field)
    })

    it('opens the chat in its address, and waits for an answer that is on its way', async () => {
      address = { chat: 'c1' }
      api.getChat.mockResolvedValue({
        items: [{ ...answer, state: 'working', said: '' }],
      })
      api.getAsk.mockResolvedValue(answer)
      render(<ChatPanel />)
      expect(await screen.findByText(/is made from it/)).toBeTruthy()
      expect(api.getChat).toHaveBeenCalledOnce()
      expect(navigate).not.toHaveBeenCalled()
    })

    it('says so when the chat in its address is gone', async () => {
      address = { chat: 'c9' }
      api.getChat.mockRejectedValue(new Error('No such chat.'))
      render(<ChatPanel />)
      expect(await screen.findByText(/No such chat/)).toBeTruthy()
      expect(screen.getByText('Ask about your lakehouse')).toBeTruthy()
      expect(navigate).toHaveBeenCalledExactlyOnceWith({
        to: '/ask',
        search: { env: 'prod', chat: undefined },
        replace: true,
      })
    })
  })

  describe('the web', () => {
    const wants = {
      kind: 'web' as const,
      question: 'How does the Nightscout API page its answers?',
      done: false,
      dismissed: false,
    }
    const asks = () =>
      ask({
        id: 'q1',
        kind: 'chat',
        chat: 'c1',
        text: 'Build it',
        said: 'I need its documentation.',
        result: { offers: [wants] },
      })

    it('shows the pages that an answer is from', async () => {
      api.askAssistant.mockResolvedValue(
        ask({
          id: 'q1',
          kind: 'chat',
          chat: 'c1',
          text: 'How?',
          said: 'With a count.',
          result: {
            sources: [
              { address: 'https://docs.example.com/api', title: 'API v3' },
            ],
          },
        }),
      )
      render(<ChatPanel />)
      await say('How?{Enter}')
      const source = await screen.findByRole('link', { name: 'API v3' })
      expect(source.getAttribute('href')).toBe('https://docs.example.com/api')
      expect(source.getAttribute('rel')).toBe('noreferrer')
    })

    it('sends a question out only when someone read it', async () => {
      api.askAssistant.mockResolvedValue(asks())
      render(<ChatPanel />)
      await say('Build it{Enter}')
      await screen.findByText(wants.question)
      expect(api.askAssistant).toHaveBeenCalledOnce()
      await userEvent.click(screen.getByRole('button', { name: 'Look it up' }))
      await waitFor(() =>
        expect(api.askAssistant).toHaveBeenLastCalledWith({
          data: {
            env: 'prod',
            ask: {
              id: someId,
              kind: 'chat',
              chat: 'c1',
              after: { ask: 'q1', number: 0 },
              approve_all: false,
            },
          },
        }),
      )
    })

    it('can be pressed again when phlo could not send it', async () => {
      api.askAssistant.mockResolvedValue(asks())
      render(<ChatPanel />)
      await say('Build it{Enter}')
      const button = () => screen.findByRole('button', { name: 'Look it up' })
      api.askAssistant.mockRejectedValueOnce(new Error('Wait for one of them.'))
      await userEvent.click(await button())
      await screen.findByText('Wait for one of them.')
      await userEvent.click(await button())
      await waitFor(() => expect(api.askAssistant).toHaveBeenCalledTimes(3))
    })

    it('takes a no', async () => {
      api.askAssistant.mockResolvedValue(asks())
      api.dismissOffer.mockResolvedValue(asks())
      render(<ChatPanel />)
      await say('Build it{Enter}')
      await userEvent.click(
        await screen.findByRole('button', { name: 'Dismiss' }),
      )
      await screen.findByText('You dismissed it.')
      expect(api.askAssistant).toHaveBeenCalledOnce()
    })
  })
})
