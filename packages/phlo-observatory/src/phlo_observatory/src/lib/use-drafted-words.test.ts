// @vitest-environment jsdom
/** Checks that drafts wait until each one is saved or discarded. */
import { act, cleanup, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { useDraftedWords } from './use-drafted-words'
import { forgetReads } from './use-read'
import type { Ask } from './data/api/assistant'
import type { Draft } from './use-wording'

const api = vi.hoisted(() => ({
  askAssistant: vi.fn(),
  getAsk: vi.fn(),
  stopAsk: vi.fn(),
  getSuggestions: vi.fn(),
  settleSuggestions: vi.fn(),
}))
vi.mock('./data/api/assistant', () => api)
vi.mock('@tanstack/react-router', () => ({ useRouterState: () => 1 }))

const draft = (text: string) => ({ text, unsure: '' })
const read = (result: Ask['result']) =>
  (result ?? {}) as unknown as Record<string, Draft>
const kept = (settled: Array<{ item: string; change: string | null }>) => ({
  items: [
    {
      id: 'a1',
      state: 'done',
      asset_id: 'sales',
      result: { city: draft('City'), day: draft('Day'), old: draft('Old') },
      settled,
    },
  ],
})
const start = () =>
  renderHook(() =>
    useDraftedWords({
      env: 'dev',
      kind: 'descriptions',
      asset: 'sales',
      ready: true,
      read,
      open: (key) => key !== 'old',
    }),
  ).result

beforeEach(() => {
  forgetReads()
  api.settleSuggestions.mockResolvedValue('')
})
afterEach(() => {
  cleanup()
  vi.resetAllMocks()
})

it('offers the drafts that are left from before', async () => {
  api.getSuggestions.mockResolvedValue(kept([{ item: 'city', change: 'c-1' }]))
  const now = start()
  await waitFor(() => expect(now.current.wording.count).toBe(1))
  expect(now.current.wording.of('day')?.state).toBe('draft')
})

it('remembers what was saved and what was discarded', async () => {
  api.getSuggestions.mockResolvedValue(kept([]))
  const now = start()
  await waitFor(() => expect(now.current.wording.count).toBe(2))
  api.getSuggestions.mockResolvedValue(
    kept([
      { item: 'city', change: null },
      { item: 'day', change: 'c-1' },
    ]),
  )
  act(() => now.current.wording.discard('city'))
  await act(() => now.current.saved(['day', 'by_hand'], 'c-1'))
  act(() => now.current.wording.saved('day'))
  expect(api.settleSuggestions.mock.calls.map(([{ data }]) => data)).toEqual([
    { env: 'dev', id: 'a1', items: ['city'], change: null },
    { env: 'dev', id: 'a1', items: ['day'], change: 'c-1' },
  ])
  expect(now.current.wording.count).toBe(0)
})
