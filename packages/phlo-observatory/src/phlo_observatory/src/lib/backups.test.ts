/** What the Backups page says about backups, the daily time and the bucket. */
import { describe, expect, it } from 'vitest'
import {
  cronFor,
  dailyAt,
  headline,
  isElsewhere,
  isTable,
  kept,
  nameBeside,
  trouble,
  usable,
  why,
} from './backups'
import type { Backup, Backups } from './data/api/backups'

const now = '2026-12-23T12:00:00Z'
const backup = (id: string, more: Partial<Backup> = {}): Backup => ({
  backup_id: id,
  readable: true,
  created_at: `2026-12-${id}T02:00:00Z`,
  checked: { at: `2026-12-${id}T02:05:00Z`, ok: true, problems: [] },
  ...more,
})
const found = (
  backups: Array<Backup>,
  more: Partial<Backups> = {},
): Backups => ({
  backups,
  schedule: { state: 'off', installed: false, why_not: null },
  keep_days: null,
  keep_last: null,
  online: false,
  waits_for_runs: false,
  remote: null,
  free_bytes: 1,
  ...more,
})

describe('how far back a lakehouse can go', () => {
  it('goes by the backups that are whole', () => {
    const damaged = { at: now, ok: false, problems: ['a file is missing'] }
    const sets = [
      backup('23'),
      backup('20'),
      backup('10', { checked: damaged }),
      backup('09', { readable: false }),
    ]
    expect(usable(sets).map((set) => set.backup_id)).toEqual(['23', '20'])
    expect(headline(found(sets), 'UTC', now).title).toMatch(/as far as .*20/)
  })

  it('says so when there is none, or when it was not checked', () => {
    expect(headline(found([]), 'UTC', now).title).toBe('You cannot go back yet')
    const one = found([backup('23', { checked: null })])
    expect(headline(one, 'UTC', now).more).toContain('not checked yet')
  })
})

it('words the reasons phlo writes, and keeps those of people', () => {
  expect(why('manual')).toBe('Someone asked for it')
  expect(why('scheduled')).toBe('On schedule')
  expect(why('before upgrade 0.20.0 -> 0.21.0')).toBe(
    'Before the upgrade to 0.21.0',
  )
  expect(why('before the big load')).toBe('before the big load')
})

it('turns a time into a schedule and back', () => {
  expect(cronFor('02:05')).toBe('5 2 * * *')
  expect(dailyAt('5 2 * * *')).toBe('02:05')
  expect(dailyAt('0 */6 * * *')).toBeNull()
  expect(cronFor('')).toBeNull()
})

it('says how long backups are kept', () => {
  expect(kept(found([], { keep_days: 14 }))).toBe('Kept for 14 days.')
  expect(kept(found([]))).toBe('Old ones are never deleted.')
})

it('says what is wrong with the schedule', () => {
  const here = { installed: true, why_not: null }
  expect(trouble({ state: 'ok', ...here }, 'UTC', now)).toBeNull()
  expect(trouble({ state: 'missed', ...here }, 'UTC', now)).toContain(
    'did not happen',
  )
  expect(
    trouble(
      {
        state: 'failed',
        ...here,
        last_run: { finished_at: now, error: 'Disk full.' },
      },
      'UTC',
      now,
    ),
  ).toMatch(/failed, .*Disk full\./)
})

it('knows a schedule that another computer runs', () => {
  expect(
    isElsewhere({ state: 'never_run', installed: false, why_not: null }),
  ).toBe(true)
  expect(
    isElsewhere({ state: 'never_run', installed: true, why_not: null }),
  ).toBe(false)
  for (const state of ['off', 'ok', 'failed', 'missed'] as const)
    expect(isElsewhere({ state, installed: false, why_not: null })).toBe(false)
})

it('knows a whole table name, and calls the one from a backup after it', () => {
  expect(isTable('raw.orders')).toBe(true)
  for (const name of ['', 'orders', 'raw.', '--raw.x', 'raw.my orders'])
    expect(isTable(name)).toBe(false)
  expect(nameBeside('raw.orders')).toBe('raw.orders_backup')
  expect(nameBeside('')).toBe('')
})
