/** Checks when a table is worth tidying, and what tidying it says beforehand. */
import { expect, test } from 'vitest'
import {
  aboutPlace,
  aboutTable,
  canTryService,
  isFilledIn,
  isUntidy,
  leavingService,
  movingFiles,
  tidying,
  usingService,
  whole,
} from './storage'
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

test('moving the files asks for what each place needs', () => {
  const form = {
    address: 'https://account.r2.cloudflarestorage.com/lake',
    region: '',
    endpoint: '',
    folder: '',
    access: 'id',
    secret: 'key',
  }
  expect(isFilledIn('r2', form)).toBe(true)
  expect(isFilledIn('r2', { ...form, secret: '' })).toBe(false)
  expect(isFilledIn('r2', { ...form, folder: 'a b' })).toBe(false)
  expect(isFilledIn('s3', form)).toBe(false)
  expect(isFilledIn('s3', { ...form, region: 'eu-west-2' })).toBe(true)
  expect(isFilledIn('other', { ...form, region: 'eu-west-2' })).toBe(false)
  expect(isFilledIn('here', { ...form, access: '' })).toBe(true)
})

test('a service gets a token that is never in the command', () => {
  // As a table store of any package could name one.
  const service = {
    name: 'attic',
    title: 'The Attic',
    token_help: 'Ask in the attic.',
    token_url: null,
    changes: ['Queries climb the stairs.'],
    stays: ['The cellar.'],
  }
  const form = { database: 'shop', token: 'the-token', shareKeys: false }
  const change = usingService(service, form, null)
  expect(change.command).toBe(
    'phlo storage use attic --database shop --keep-keys',
  )
  expect(change.title).toBe('Keep the catalogue in The Attic')
  expect(change.changes).toContain('Queries climb the stairs.')
  expect(change.stays).toContain('The cellar.')
  expect(change.details).toEqual({
    service: 'attic',
    database: 'shop',
    token: 'the-token',
    share_keys: false,
  })
  expect(change.changes[1]).toContain('does not get the keys')
  expect(usingService(service, { ...form, database: '' }, 'shop').title).toBe(
    'Give phlo a new token',
  )
  expect(canTryService(form)).toBe(true)
  expect(canTryService({ ...form, database: 'My shop' })).toBe(false)
  expect(canTryService({ ...form, token: '' })).toBe(false)
  expect(leavingService(service, 'shop').details).toEqual({
    service: 'attic',
  })
})

test('moving the files never shows the keys in the command', () => {
  const form = {
    address: 's3://lake',
    region: 'eu-west-2',
    endpoint: 'https://nas:9000',
    folder: 'shop',
    access: 'the-id',
    secret: 'the-key',
  }
  const change = movingFiles('other', form, '.phlo/ducklake/data/')
  expect(change.kind).toBe('storage.use.s3')
  expect(change.command).toBe(
    'phlo storage use s3 --address s3://lake --region eu-west-2 --endpoint https://nas:9000 --folder shop',
  )
  expect(change.details).toEqual({
    address: 's3://lake',
    region: 'eu-west-2',
    endpoint: 'https://nas:9000',
    folder: 'shop',
    access_key: 'the-id',
    secret_key: 'the-key',
  })
  expect(movingFiles('s3', form, 'x').details.endpoint).toBeNull()
  expect(movingFiles('here', form, 'x').details).toEqual({})
})
