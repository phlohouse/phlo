// @vitest-environment jsdom
/** Checks the way through the setup: who writes, who chats, and then the open chat. */
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { SetupDialog } from './setup'
import type { SetupStep } from './setup'
import type { HostChange } from '@/components/host/change-dialog'
import type { AssistantChoices } from '@/lib/data/api/assistant'

const { choicesOf, ask, setOpen } = vi.hoisted(() => ({
  choicesOf: vi.fn(),
  ask: vi.fn(),
  setOpen: vi.fn(),
}))
vi.mock('@tanstack/react-router', async (original) => ({
  ...(await original()),
  useRouter: () => ({ invalidate: () => Promise.resolve() }),
  useRouterState: () => 1,
}))
vi.mock('@/lib/data/api/assistant', async (original) => ({
  ...(await original()),
  getAssistantChoices: choicesOf,
}))
vi.mock('@/components/ask/assistant', () => ({
  useAssistant: () => ({ setOpen }),
}))
// The key is tried here, and opens two models.
vi.mock('@/lib/use-host-job', () => ({
  useHostJob: (_env: string, onOver: (job: unknown) => void) => ({
    job: null,
    busy: false,
    error: null,
    startOver: vi.fn(),
    ask: (asked: unknown) => {
      ask(asked)
      onOver({
        state: 'done',
        result: { models: ['m-1', 'm-2'], suggests: 'm-2' },
      })
    },
  }),
}))
// Shows what it would ask for, and what comes once that is done.
vi.mock('@/components/host/change-dialog', () => ({
  HostChangeDialog: ({
    change,
    ready = true,
    next,
    children,
  }: {
    change: HostChange
    ready?: boolean
    next?: React.ReactNode
    children: React.ReactNode
  }) => (
    <div>
      <output data-testid="change">
        {JSON.stringify([change.kind, change.details, ready])}
      </output>
      {children}
      {next}
    </div>
  ),
}))
afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

const choices = {
  enabled: false,
  writer: null,
  chat: null,
  here: {
    title: 'Ollama',
    running: true,
    in_container: false,
    program_bytes: 0,
    free_bytes: 100e9,
    memory_bytes: 32e9,
    suggests: 'small',
    models: [
      {
        name: 'small',
        title: 'Small',
        about: '',
        download_bytes: 5e9,
        memory_bytes: 6e9,
        here: false,
      },
    ],
  },
  companies: [
    { name: 'one', title: 'One', key_page: '', suggests: '', has_key: false },
    { name: 'two', title: 'Two', key_page: '', suggests: '', has_key: true },
  ],
} as unknown as AssistantChoices
const writer = { provider: 'own', model: 'small' } as AssistantChoices['writer']
const chat = { provider: 'two', model: 'm-1' } as AssistantChoices['chat']

const asks = () => JSON.parse(screen.getByTestId('change').textContent)
// What was read is kept for each environment, so every test has its own.
async function shown(
  env: string,
  step: SetupStep,
  more: Partial<AssistantChoices> = {},
) {
  choicesOf.mockResolvedValue({
    helper: { running: true, last_seen_at: null },
    result: { ...choices, ...more },
  })
  const onClose = vi.fn()
  render(<SetupDialog env={env} step={step} onClose={onClose} />)
  await screen.findByTestId('change')
  return onClose
}

describe('setting Ask phlo up', () => {
  it('goes from a model here to a company and into the chat', async () => {
    const onClose = await shown('a', 'use')
    expect(asks()).toEqual(['assistant.use.here', { model: 'small' }, true])
    expect(screen.getByText(/Step 1 of 2/)).toBeTruthy()

    fireEvent.click(screen.getByText('Next: set up the chat'))
    expect(screen.getByText(/Step 2 of 2/)).toBeTruthy()
    expect(screen.queryByText('A model on this computer')).toBeNull()
    expect(asks()[2]).toBe(false)

    fireEvent.change(screen.getByLabelText(/Key from/), {
      target: { value: 'the-key' },
    })
    fireEvent.click(screen.getByText('Try the key'))
    expect(ask).toHaveBeenCalledWith({
      kind: 'assistant.models',
      details: { company: 'one', key: 'the-key' },
    })
    await waitFor(() =>
      expect(asks()).toEqual([
        'assistant.use.company',
        { company: 'one', model: 'm-2', only_chat: true, key: 'the-key' },
        true,
      ]),
    )

    fireEvent.click(screen.getByText('Open the chat'))
    expect(onClose).toHaveBeenCalled()
    expect(setOpen).toHaveBeenCalledWith(true)
  })

  it('needs no second step with a company for everything', async () => {
    await shown('b', 'use')
    fireEvent.click(screen.getByText('Two'))
    expect(screen.queryByText(/Step 1 of 2/)).toBeNull()
    expect(screen.getByText('Open the chat')).toBeTruthy()
    // The project has the key already.
    fireEvent.click(screen.getByText('Try the key'))
    expect(asks()[1]).toEqual({
      company: 'two',
      model: 'm-2',
      only_chat: false,
    })
  })

  it('opens on who answers now, and can take the chat away', async () => {
    await shown('c', 'chat', { enabled: true, writer, chat })
    expect(asks()[1].company).toBe('two')
    fireEvent.click(screen.getByText('Nobody'))
    expect(asks()).toEqual(['assistant.chat.none', {}, true])
    expect(screen.queryByText('Open the chat')).toBeNull()
  })

  it('has nobody to take away before there is a chat', async () => {
    await shown('d', 'chat', { enabled: true, writer })
    expect(screen.queryByText('Nobody')).toBeNull()
  })

  it('offers to delete the model only when one is here', async () => {
    await shown('e', 'off', { enabled: true, writer })
    fireEvent.click(screen.getByText(/Delete the model/))
    expect(asks()).toEqual(['assistant.off', { delete_model: true }, true])
    cleanup()
    await shown('f', 'off', { enabled: true, writer: chat, chat })
    expect(screen.queryByText(/Delete the model/)).toBeNull()
  })
})
