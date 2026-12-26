// @vitest-environment jsdom
/** What the page of a change offers to someone who may not run its SQL, and to who reviews it. */
import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, expect, it } from 'vitest'
import { ActionAvailabilityProvider } from '@/components/phlo/action-availability'
import { NextStep } from './next-step'
import type { Change } from '@/lib/data/api/changes'

const change: Change = {
  id: 'orders-1',
  model: 'orders',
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
  asked: null,
  decision: null,
  comments: [],
  tries: [],
  live: null,
  undone: null,
  job: null,
  review_required: true,
  cannot_approve: null,
}

function show(shown: Partial<Change>, mayTry: boolean) {
  const allowed = { allowed: true, reason: null }
  render(
    <ActionAvailabilityProvider
      env="dev"
      initial={{
        env: 'dev',
        actions: {
          v1_change_ask: allowed,
          v1_change_live: allowed,
          v1_change_try: { allowed: mayTry, reason: mayTry ? null : 'No.' },
        },
      }}
    >
      <NextStep
        env="dev"
        change={{ ...change, ...shown }}
        acts={{ busy: false, error: null, act: () => Promise.resolve(true) }}
        onStep={() => undefined}
      />
    </ActionAvailabilityProvider>,
  )
  return screen.getAllByRole('button').map((button) => button.textContent)
}

afterEach(cleanup)

it('lets someone who may not try a change ask for a review', () => {
  expect(show({}, false)).toEqual(['Ask for a review'])
})

it('offers a try first to someone who may run one', () => {
  expect(show({}, true)).toEqual(['Try it'])
})

it('lets who reviews a change try it, when nobody did', () => {
  expect(show({ state: 'review', mine: false }, true)).toContain('Try it')
})
