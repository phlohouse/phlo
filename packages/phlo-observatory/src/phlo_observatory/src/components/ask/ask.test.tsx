// @vitest-environment jsdom
/** Checks what someone sees while the model writes, and that nothing is saved without them. */
import * as React from 'react'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import { AskLine, FixButton, useSqlWriter } from './ask-line'
import { AskedDetail } from './asked-detail'
import { ChatPanel } from './chat'
import { SuggestedMetrics } from './suggested-metrics'
import type { Ask, RecordedAsk } from '@/lib/data/api/assistant'

const { api, navigate, assistant } = vi.hoisted(() => ({
  api: {
    askAssistant: vi.fn(),
    getAsk: vi.fn(),
    stopAsk: vi.fn(),
    addMetrics: vi.fn(),
    getChats: vi.fn(),
    getChat: vi.fn(),
    deleteChat: vi.fn(),
  },
  navigate: vi.fn(),
  assistant: {
    env: 'prod',
    ready: true,
    shows: true,
    open: true,
    setOpen: vi.fn(),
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
vi.mock('@tanstack/react-router', async (original) => ({
  ...(await original()),
  useNavigate: () => navigate,
  useRouterState: ({ select }: { select: (state: unknown) => unknown }) =>
    select({ matches: [], location: { pathname: '/' } }),
  Link: ({
    children,
    to,
    params,
    search,
  }: {
    children: React.ReactNode
    to: string
    params?: Record<string, string>
    search?: Record<string, string>
  }) => (
    <a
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
vi.mock('@/components/ask/assistant', async (original) => ({
  ...(await original()),
  useAssistant: () => assistant,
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

const ask = (more: Partial<Ask>): Ask => ({
  id: 'a1',
  kind: 'sql',
  chat: null,
  text: null,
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
  assistant.ready = true
  api.stopAsk.mockResolvedValue(undefined)
})
afterEach(() => {
  cleanup()
  vi.resetAllMocks()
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
        ask: { kind: 'sql', text: 'cities', sql: 'select 1' },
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

describe('suggested metrics', () => {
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
    render(
      <SuggestedMetrics
        sources={[{ id: 'sales', relation: 'gold.sales' }]}
        onClose={vi.fn()}
      />,
    )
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
      screen.getByLabelText('Ask phlo', { selector: 'textarea' }),
      words,
    )

  it('takes the page along, and links what it names', async () => {
    api.askAssistant.mockResolvedValue(answer)
    const { container } = render(<ChatPanel />)
    await say('Who uses it?{Enter}')
    const link = await screen.findByRole('link', { name: 'gold.daily' })
    expect(link.getAttribute('href')).toBe('/assets/daily?env=prod')
    expect(
      screen.getByRole('link', { name: 'Open in Query' }).getAttribute('href'),
    ).toBe('/query?env=prod&sql=select+1')
    expect(api.askAssistant.mock.calls[0][0].data.ask).toEqual({
      kind: 'chat',
      text: 'Who uses it?',
      chat: undefined,
      about: { table: 'sales' },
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
})
