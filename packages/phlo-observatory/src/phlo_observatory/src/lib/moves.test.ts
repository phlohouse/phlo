/** What the Move page says about each stack and about past moves. */
import { expect, it } from 'vitest'
import { differences, obstacle, outcome } from './moves'
import type { Stack, StackMove } from './data/api/moves'

const pond: Stack = {
  name: 'pond',
  who: 'A small team',
  tables: 'DuckLake',
  files: 'SeaweedFS',
  answers: 'DuckDB',
  branches: false,
  containers: true,
  containers_run: true,
  refuses: null,
  problems: [],
  to_look_at: [],
  has_old_tables: false,
}
const lake: Stack = { ...pond, name: 'lake', answers: 'Trino', branches: true }
const move: StackMove = {
  id: '1',
  source: 'pond',
  target: 'lake',
  state: 'completed',
  started_at: '2026-12-23T12:00:00Z',
  finished_at: null,
  error: null,
  tables: 2,
  rows: 1200,
  views_not_made: [],
  can_undo: true,
}

it('sets the two stacks side by side, also where they are the same', () => {
  const rows = differences(pond, lake)
  expect(rows).toHaveLength(6)
  expect(rows).toContainEqual({
    what: 'Answers SQL',
    now: 'DuckDB',
    after: 'Trino',
  })
  expect(rows).toContainEqual({
    what: 'New data can wait for approval',
    now: 'No',
    after: 'Yes',
  })
})

it('says why a move cannot start', () => {
  expect(obstacle(lake)).toBeNull()
  expect(obstacle({ ...lake, containers_run: null })).toBeNull()
  expect(obstacle({ ...lake, containers_run: false })).toContain('Docker')
  expect(
    obstacle({ ...lake, containers_run: false, refuses: 'Not from here.' }),
  ).toBe('Not from here.')
})

it('says how each move went', () => {
  expect(outcome(move)).toMatchObject({
    words: '2 tables moved, with 1,200 rows',
    tone: 'ok',
  })
  expect(outcome({ ...move, views_not_made: ['totals'] })).toMatchObject({
    more: expect.stringContaining('totals'),
    tone: 'warn',
  })
  expect(
    outcome({ ...move, state: 'failed', error: 'No space left' }).more,
  ).toBe('The project stayed as it was. No space left')
  expect(outcome({ ...move, state: 'undone' }).words).toContain('went back')
  expect(outcome({ ...move, state: 'copied' }).words).toBe('Did not finish')
})
