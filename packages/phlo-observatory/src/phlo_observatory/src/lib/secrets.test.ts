/** Checks how passwords are grouped, and what the page says about each. */
import { expect, test } from 'vitest'
import {
  age,
  grouped,
  isOld,
  markFor,
  nameProblem,
  whatSwappingDoes,
  whereKept,
  whyNot,
} from './secrets'
import type { Secret } from '@/lib/data/api/secrets'

const now = '2026-12-23T12:00:00Z'
const secret = (name: string, more: Partial<Secret> = {}): Secret => ({
  name,
  description: null,
  made_by: 'phlo',
  used_by: [],
  has_value: true,
  changed_at: '2026-12-20T12:00:00Z',
  swap: 'yes',
  why_not: null,
  waits_for: [],
  effects: [],
  changed_in: [],
  ...more,
})

test('one is old after 90 days, and unknown is not old', () => {
  const old = secret('A', { changed_at: '2026-09-01T12:00:00Z' })
  expect(isOld(old, now)).toBe(true)
  expect(markFor(old, now)).toBe('warn')
  expect(isOld(secret('B'), now)).toBe(false)
  const unknown = secret('C', { changed_at: null })
  expect(isOld(unknown, now)).toBe(false)
  expect(age(unknown, now)).toBe('Not recorded')
  // One that has to stay asks for nothing.
  const stays = { ...old, swap: 'no' as const, why_not: 'rows depend on it' }
  expect(markFor(stays, now)).toBe('ok')
})

test('your own come first, and empty ones last', () => {
  const groups = grouped([
    secret('KEY', { made_by: 'you', swap: 'no' }),
    secret('NONE', { made_by: 'you', swap: 'no', has_value: false }),
    secret('PW'),
    secret('WAITS', { swap: 'no', waits_for: ['postgres'] }),
    secret('HASH', { swap: 'no', why_not: 'rows depend on it' }),
  ])
  expect(
    groups.map(({ key, rows }) => [key, rows.map((row) => row.name)]),
  ).toEqual([
    ['yours', ['KEY']],
    ['phlo', ['PW', 'WAITS']],
    ['fixed', ['HASH']],
    ['empty', ['NONE']],
  ])
})

test('a stopped service is named instead of a command', () => {
  expect(
    whyNot(secret('PW', { waits_for: ['postgres'], why_not: 'x' })),
  ).toMatch(/^postgres has to run/)
  expect(whyNot(secret('PW', { why_not: 'rows depend on it' }))).toBe(
    'rows depend on it',
  )
})

test('a swap says where it changes first, and each effect once', () => {
  const effects = ['Signs everyone out.']
  const said = whatSwappingDoes([
    secret('A', { changed_in: ['postgres'], effects }),
    secret('B', { effects }),
  ])
  expect(said).toContain('It is changed inside postgres first.')
  expect(said.filter((line) => line === effects[0])).toHaveLength(1)
})

test('a new key needs a name that is free', () => {
  const there = [
    secret('PW'),
    secret('MINE', { made_by: 'you' }),
    secret('EMPTY', { made_by: 'you', has_value: false }),
  ]
  expect(nameProblem('', there)).toBeNull()
  expect(nameProblem('GITHUB_TOKEN', there)).toBeNull()
  expect(nameProblem('EMPTY', there)).toBeNull()
  expect(nameProblem('1A', there)).toMatch(/cannot start/)
  expect(nameProblem('PW', there)).toMatch(/phlo made/)
  expect(nameProblem('MINE', there)).toMatch(/already/)
})

test('it says where they are kept', () => {
  const kept = {
    place: '.phlo/secrets.sops.env',
    readable: true,
    problem: null,
    key_file: '/k',
    vaults: [],
  }
  expect(whereKept({ ...kept, form: 'encrypted', people: 2 }).more).toMatch(
    /2 keys open it/,
  )
  expect(whereKept({ ...kept, form: 'provider' }).title).toBe('In a vault')
})
