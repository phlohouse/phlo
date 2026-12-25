/** Checks when a table is worth tidying, and what tidying it says beforehand. */
import { expect, test } from 'vitest'
import { aboutPlace, aboutTable, isUntidy, tidying, whole } from './storage'
import type { Place, TableSize } from '@/lib/data/api/storage'

const table = (more: Partial<TableSize> = {}): TableSize => ({
  table: 'raw.orders',
  bytes: 100_000_000,
  files: 1,
  old_bytes: 0,
  old_files: 0,
  freeable_bytes: 0,
  notes_bytes: null,
  small_files: false,
  ...more,
})

test('a table is worth tidying for its small files, or for space someone notices', () => {
  expect(isUntidy(table())).toBe(false)
  expect(isUntidy(table({ small_files: true }))).toBe(true)
  expect(isUntidy(table({ freeable_bytes: 40_000_000 }))).toBe(true)
  // Little by itself, or little next to the table.
  expect(isUntidy(table({ bytes: 10, freeable_bytes: 9_000_000 }))).toBe(false)
  expect(
    isUntidy(table({ bytes: 900_000_000, freeable_bytes: 20_000_000 })),
  ).toBe(false)
  expect(isUntidy(table({ freeable_bytes: null }))).toBe(false)
})

test('a table says how many files it has, and what its old versions take', () => {
  expect(aboutTable(table())).toBe('1 file')
  expect(
    aboutTable(table({ files: 24, small_files: true, old_bytes: 3_600_000 })),
  ).toBe('24 small files, 3.6 MB of old versions')
  expect(aboutTable(table({ files: 0 }))).toBe('Too small for files of its own')
  expect(whole(table({ old_bytes: 5, notes_bytes: 1 }))).toBe(100_000_006)
})

test('what everyone on the computer shares says how much of it is unused', () => {
  const images: Place = {
    id: 'computer:images',
    kind: 'computer',
    title: 'Container images',
    bytes: 30_000_000_000,
    parts: [],
    unused_bytes: 9_000_000_000,
    command: 'phlo storage clear computer:images',
  }
  expect(aboutPlace(images)).toBe('9 GB of it is not used now')
  expect(aboutPlace({ ...images, unused_bytes: 0 })).toBe('All of it is in use')
})

test('tidying says beforehand that one history is shared by all tables', () => {
  const change = tidying([table({ files: 24 })], 30, true)
  expect(change.details).toEqual({ tables: ['raw.orders'], keep_days: 30 })
  expect(change.command).toBe('phlo storage tidy raw.orders --keep-days 30')
  expect(change.changes[0]).toContain('24 files are joined')
  expect(change.changes[1]).toContain('for every table')
  expect(tidying([table()], 7, false).changes.slice(0, 2)).toEqual([
    'There are no small files to join.',
    'Versions older than 7 days are deleted.',
  ])
  expect(
    tidying(
      Array.from({ length: 5 }, () => table()),
      7,
      false,
    ).title,
  ).toBe('Tidy 5 tables')
})
