// @vitest-environment jsdom
/** Checks what Settings says of the two models, and which of them gets tried. */
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { AssistantNow } from './settings'
import type * as React from 'react'
import type { AssistantState } from '@/lib/data/api/assistant'

const { api } = vi.hoisted(() => ({
  api: { getAssistant: vi.fn(), testAssistant: vi.fn() },
}))
vi.mock('@tanstack/react-router', async (original) => ({
  ...(await original()),
  useRouter: () => ({ invalidate: () => Promise.resolve() }),
  useRouterState: () => 1,
  Link: ({ children }: { children: React.ReactNode }) => (
    <a href="/">{children}</a>
  ),
}))
vi.mock('@/lib/data/api/assistant', async (original) => ({
  ...(await original()),
  ...api,
}))
vi.mock('@/components/phlo/action-button', () => ({
  ActionButton: ({ children }: { children: React.ReactNode }) => (
    <button>{children}</button>
  ),
}))
afterEach(() => {
  cleanup()
  vi.resetAllMocks()
})

const worked = { at: '2026-12-24T10:00:00Z', works: true, why: null }
const local: AssistantState = {
  env: 'prod',
  enabled: true,
  ready: true,
  why: null,
  model: 'small',
  chat: null,
  where: 'your own server',
  stays_here: true,
  shows_rows: false,
  shows_errors: false,
  shows_logs: false,
  shows_files: true,
  searches_web: true,
  used: { tokens: 0, limit: 0, asks: 0, people: 0 },
  answer_seconds: null,
  last: worked,
}
// What was read is kept for each environment, so every test has its own.
const shown = (env: string, state: AssistantState) => {
  api.getAssistant.mockResolvedValue(state)
  api.testAssistant.mockResolvedValue({ id: 'a', state: 'done' })
  render(<AssistantNow env={env} />)
}

describe('who answers', () => {
  it('says that a model of your own has no chat', async () => {
    shown('one', local)
    expect(
      await screen.findByText(/go to your own server, and nowhere else/),
    ).toBeTruthy()
    expect(screen.getByText(/There is no chat/)).toBeTruthy()
    expect(api.testAssistant).not.toHaveBeenCalled()
  })

  it('tries only the model that is new, and says where the chat goes', async () => {
    const chat = { ready: true, why: null, model: 'large', where: 'Claude' }
    shown('two', { ...local, chat: { ...chat, last: null } })
    expect(
      await screen.findByText(/The chat goes to Claude, outside/),
    ).toBeTruthy()
    await waitFor(() => expect(api.testAssistant).toHaveBeenCalledTimes(1))
    expect(api.testAssistant).toHaveBeenCalledWith({
      data: { env: 'two', chat: true },
    })
  })

  it('says what only the chat lacks', async () => {
    const chat = { ready: false, model: null, where: null, last: null }
    shown('three', { ...local, chat: { ...chat, why: 'Claude needs a key.' } })
    expect(await screen.findByText(/Chat: Claude needs a key/)).toBeTruthy()
    expect(screen.queryByText(/There is no chat/)).toBeNull()
  })
})
