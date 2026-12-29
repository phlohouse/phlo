// @vitest-environment jsdom
/** What the page of a change offers to someone who may not run its SQL, and to who reviews it. */
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import { ActionAvailabilityProvider } from '@/components/phlo/action-availability'
import { Actions } from './actions'
import type { Change, ChangeTry } from '@/lib/data/api/changes'

const part = (model: string) => ({
  model,
  new: true,
  builds: true,
  added: 1,
  removed: 1,
  undone: false,
})

const change: Change = {
  id: 'orders-1',
  model: 'orders',
  models: [part('orders')],
  note: '',
  by: 'ann',
  mine: true,
  created_at: '2026-12-26T08:00:00Z',
  updated_at: '2026-12-26T08:00:00Z',
  state: 'draft',
  files: 1,
  new_model: false,
  builds: true,
  added: 1,
  removed: 1,
  tried: null,
  live_at: null,
  digest: 'd1',
  contents: [],
  left_out: [],
  asked: null,
  decision: null,
  comments: [],
  tries: [],
  live: null,
  undone: null,
  undone_models: {},
  job: null,
  review_required: true,
  cannot_approve: null,
}

const asset = (key: string, status = 'success') => ({
  key,
  status,
  duration_seconds: 1,
  error: null,
  reason: null,
  failed_checks: [],
  fix: null,
})

const tried = (...assets: ChangeTry['assets']): ChangeTry => ({
  name: 'orders-1',
  status: assets.some(({ status }) => status === 'failed')
    ? 'failed'
    : 'success',
  created_at: '2026-12-26T08:00:00Z',
  expires_at: '2027-01-02T08:00:00Z',
  current: true,
  partition: null,
  error: null,
  assets,
  left_out: [],
  tables: [],
  warnings: [],
})

const went = () => vi.fn(() => Promise.resolve(true))
const moves = {
  act: went(),
  busy: false,
  error: null,
  tryIt: went(),
  askForReview: went(),
  throwAway: went(),
  sendBack: went(),
  putLive: went(),
  undo: went(),
  say: went(),
  write: went(),
  compareWithLive: went(),
  leaveOut: went(),
  takeBack: went(),
  deleteLeftOut: went(),
}

type Shown = { run: ChangeTry | null; planned: boolean }
const onPlan = vi.fn()

function show(
  shown: Partial<Change>,
  mayTry: boolean,
  { run = null, planned = false }: Partial<Shown> = {},
) {
  const allowed = { allowed: true, reason: null }
  render(
    <ActionAvailabilityProvider
      env="dev"
      initial={{
        env: 'dev',
        actions: {
          v1_change_ask: allowed,
          v1_change_live: allowed,
          v1_change_leave_out: allowed,
          v1_change_review: allowed,
          v1_change_undo: allowed,
          v1_change_try: { allowed: mayTry, reason: mayTry ? null : 'No.' },
        },
      }}
    >
      <Actions
        change={{ ...change, ...shown }}
        run={run}
        moves={{ ...moves, mayTry }}
        planned={planned}
        onPlan={onPlan}
        onNotYet={vi.fn()}
        onSendBack={vi.fn()}
        onUndo={vi.fn()}
      />
    </ActionAvailabilityProvider>,
  )
  return screen
    .getAllByRole('button')
    .map((button) => button.textContent.trim())
}

afterEach(cleanup)
afterEach(vi.clearAllMocks)

it('lets someone who may not try a change ask for a review', () => {
  expect(show({}, false)).toEqual(['Ask for a review'])
})

it('offers a try first to someone who may run one', () => {
  expect(show({}, true)).toEqual(['Try it'])
})

it('lets who reviews a change try it, when nobody did', () => {
  const asked = { state: 'review', mine: false } as const
  expect(show(asked, true)).toEqual(['See what goes live'])
  cleanup()
  expect(show(asked, true, { planned: true })).toEqual([
    'Ask for a change',
    'Try it',
    'Approve and put live',
  ])
})

const three = {
  models: ['orders', 'returns', 'repeat'].map(part),
  review_required: false,
}

it('puts several live at once, after showing what goes live', async () => {
  const run = tried(...['orders', 'returns', 'repeat'].map((key) => asset(key)))
  expect(show(three, true, { run })).toEqual(['Ask for a review', 'Put 3 live'])
  await userEvent.click(screen.getByRole('button', { name: 'Put 3 live' }))
  expect(onPlan).toHaveBeenCalled()
  expect(moves.putLive).not.toHaveBeenCalled()
  cleanup()
  show(three, true, { run, planned: true })
  await userEvent.click(screen.getByRole('button', { name: 'Put 3 live' }))
  expect(moves.putLive).toHaveBeenCalledWith(false)
})

it('goes on without the one that cannot be built', async () => {
  const run = tried(
    asset('orders'),
    asset('returns', 'failed'),
    asset('repeat'),
  )
  expect(show(three, true, { run })).toEqual([
    'Ask for a review',
    'Put 2 live without it',
    'Put 3 live',
  ])
  expect(screen.getByRole('button', { name: 'Put 3 live' })).toHaveProperty(
    'disabled',
    true,
  )
  await userEvent.click(
    screen.getByRole('button', { name: 'Put 2 live without it' }),
  )
  expect(moves.leaveOut).toHaveBeenCalledWith(['returns'])
  await waitFor(() => expect(onPlan).toHaveBeenCalled())
})

it('undoes what is still live of it', () => {
  const live = { ...three, state: 'live' } as const
  expect(show(live, true)).toEqual(['Undo all 3'])
  cleanup()
  const [first, ...others] = three.models
  const models = [{ ...first, undone: true }, ...others]
  expect(show({ ...live, models }, true)).toEqual(['Undo all 2'])
})
