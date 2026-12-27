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
import type { Ask, Offer, RecordedAsk } from '@/lib/data/api/assistant'
import type { HostJob } from '@/lib/data/api/host'

const { api, navigate, assistant } = vi.hoisted(() => ({
  api: {
    askAssistant: vi.fn(),
    getAsk: vi.fn(),
    stopAsk: vi.fn(),
    addMetrics: vi.fn(),
    getChats: vi.fn(),
    getChat: vi.fn(),
    deleteChat: vi.fn(),
    doOffer: vi.fn(),
    undoOffer: vi.fn(),
    getHostJob: vi.fn(),
    getChange: vi.fn(),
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
  useRouter: () => ({ invalidate: vi.fn() }),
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
vi.mock('@/lib/data/api/host', async (original) => ({
  ...(await original()),
  getHostJob: api.getHostJob,
}))
vi.mock('@/lib/data/api/changes', async (original) => ({
  ...(await original()),
  getChange: api.getChange,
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
  goes_on: false,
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

  describe('what it offers', () => {
    const notDone = {
      why: 'It helps.',
      change: null,
      job: null,
      undo_job: null,
    }
    const command = {
      ...notDone,
      kind: 'command' as const,
      command: 'python shop.py trade 2026-12-20',
    }
    const file = {
      ...notDone,
      kind: 'file' as const,
      files: [
        {
          path: 'workflows/shop.py',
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

    it('shows all of a command, runs it on a click, and goes on from there', async () => {
      api.askAssistant.mockResolvedValueOnce(offering(command))
      api.askAssistant.mockResolvedValueOnce(
        ask({
          ...answer,
          id: 'q2',
          goes_on: true,
          text: 'Run it: done',
          said: 'All is well.',
          result: null,
        }),
      )
      api.doOffer.mockResolvedValue(offering({ ...command, job: 'j1' }))
      api.getHostJob.mockResolvedValue(job('done'))
      const { container } = render(<ChatPanel />)
      await say('Fix it{Enter}')
      expect(await screen.findByText(command.command)).toBeTruthy()
      expect((await axe(container)).violations).toEqual([])
      expect(api.doOffer).not.toHaveBeenCalled()

      await press('Run it')
      expect(await screen.findByText('It ran.')).toBeTruthy()
      expect(api.doOffer).toHaveBeenCalledWith({
        data: { env: 'prod', id: 'q1', number: 0, keep: false, words: [] },
      })
      expect(await screen.findByText('All is well.')).toBeTruthy()
      expect(api.askAssistant.mock.calls[1][0].data.ask).toMatchObject({
        chat: 'c1',
        after: { ask: 'q1', number: 0 },
      })
      expect(screen.queryByRole('button', { name: 'Run it' })).toBeNull()
    })

    it('shows what changes in a file, and changes it back', async () => {
      api.askAssistant.mockResolvedValue(offering({ ...file, job: 'j1' }))
      api.undoOffer.mockResolvedValue(
        offering({ ...file, job: 'j1', undo_job: 'j1' }),
      )
      api.getHostJob.mockResolvedValue(job('done'))
      render(<ChatPanel />)
      await say('Fix it{Enter}')
      const lines = await screen.findByRole('list', {
        name: 'Lines of workflows/shop.py',
      })
      expect(lines.textContent).toContain('Gone: import b')
      expect(lines.textContent).toContain('New: import c')
      await screen.findByRole('button', { name: 'Undo' })
      // It was over before this page saw it, so there is nothing to go on from.
      expect(api.askAssistant).toHaveBeenCalledTimes(1)
      await press('Undo')
      expect(
        await screen.findByText('Undone. The file is as it was.'),
      ).toBeTruthy()
      expect(screen.queryByRole('button', { name: 'Undo' })).toBeNull()
    })

    it('says why it did not work, and can try again', async () => {
      api.askAssistant.mockResolvedValue(offering({ ...file, job: 'j1' }))
      api.getHostJob.mockResolvedValue(job('failed', 'It does not load.'))
      render(<ChatPanel />)
      await say('Fix it{Enter}')
      expect(await screen.findByText('It does not load.')).toBeTruthy()
      expect(screen.getByRole('button', { name: 'Try again' })).toBeTruthy()
    })

    it('keeps a change to a model to try first', async () => {
      const models = { ...file, kind: 'models' as const }
      api.askAssistant.mockResolvedValueOnce(offering(models))
      api.askAssistant.mockResolvedValueOnce(
        ask({
          ...answer,
          id: 'q2',
          goes_on: true,
          text: 'Change shop.py: kept as a change',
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
          ...file,
          kind: 'models' as const,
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
      api.askAssistant.mockResolvedValue(offering(command))
      api.doOffer.mockRejectedValue(new Error('This was done already.'))
      render(<ChatPanel />)
      await say('Fix it{Enter}')
      await screen.findByText(command.command)
      await press('Run it')
      expect(await screen.findByText('This was done already.')).toBeTruthy()
    })
  })
})
