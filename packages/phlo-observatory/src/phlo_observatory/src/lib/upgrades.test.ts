/** What the Upgrades page says about a plan and about past upgrades. */
import { expect, it } from 'vitest'
import {
  done,
  headline,
  imagePoints,
  imageVersion,
  isDue,
  newerWords,
  outcome,
  warnings,
} from './upgrades'
import type { Upgrade, UpgradePlan } from './data/api/upgrades'

const now = '2026-12-23T12:00:00Z'
const plan: UpgradePlan = {
  token: '0123456789abcdef',
  created_at: now,
  from: '0.20.0',
  to: '0.21.0',
  packages: [],
  images: [
    {
      name: 'dagster',
      before: 'phlo-dagster:0.20.0',
      after: 'phlo-dagster:0.21.0',
    },
    { name: 'postgres', before: 'postgres:18.4', after: 'postgres:19.1' },
    { name: 'trino', before: 'trinodb/trino:483', after: 'trinodb/trino:484' },
    { name: 'cache', before: null, after: 'localhost:5000/cache:7@sha256:ab' },
  ],
  reloaded: [{ name: 'postgres', from: 18, to: 19 }],
  settings: [],
  files: [],
  records: [],
  services: [],
  blockers: [],
  not_answering: [],
  whats_new: null,
}
const upgrade: Upgrade = {
  token: plan.token,
  from: '0.20.0',
  to: '0.21.0',
  created_at: now,
  state: 'applied',
  backup_id: null,
  started_at: now,
  finished_at: now,
  error: null,
  not_started: [],
  tables_checked: 642,
  can_go_back: true,
}

it('reads the version of an image', () => {
  expect(imageVersion('localhost:5000/cache:7@sha256:ab')).toBe('7')
  expect(imageVersion('localhost:5000/cache')).toBeNull()
  expect(imageVersion(null)).toBeNull()
})

it('says which images move, and which data is loaded again', () => {
  const points = imagePoints(plan)
  expect(points.map(({ words }) => words)).toEqual([
    'Postgres goes from 18.4 to 19.1',
    'Trino goes from 483 to 484',
    'Cache is new',
  ])
  expect(points[0]?.more).toContain('loaded again from the backup')
})

it('says which services are down already', () => {
  expect(warnings(plan)).toEqual([])
  expect(warnings({ ...plan, not_answering: ['superset'] })[0]).toContain(
    'Superset is not answering now',
  )
})

it('says whether there is a newer phlo', () => {
  const none = {
    release: '0.20.0',
    not_possible: null,
    command: null,
    looked: null,
    plan: null,
    newer: null,
    upgrades: [],
  }
  const newest = (version: string) => ({ at: now, newest: version })
  const said = (more: object) =>
    headline({ ...none, ...more }, 'UTC', '2026-12-23T15:00:00Z')
  expect(said({}).title).toBe('This lakehouse runs phlo 0.20.0')
  expect(said({ looked: newest('0.20.0') })).toEqual({
    title: 'phlo is up to date',
    more: 'phlo 0.20.0 was the newest when this was checked at 12:00.',
    newest: true,
  })
  expect(said({ looked: newest('0.21.0') }).more).toContain(
    'The newest was 0.21.0',
  )
})

it('checks for someone who opens the page, unless the answer is fresh', () => {
  const known = {
    release: '0.20.0',
    not_possible: null,
    command: null,
    looked: { at: now, newest: '0.20.0' },
    plan: null,
    newer: null,
    upgrades: [],
  }
  const after = (minutes: number, more: object = {}) =>
    isDue(
      { ...known, ...more },
      new Date(Date.parse(now) + minutes * 60_000).toISOString(),
    )
  expect(after(0, { looked: null })).toBe(true)
  expect([after(9), after(11)]).toEqual([false, true])
  // Someone reads what was found, so it stays for longer.
  expect([after(50, { plan }), after(70, { plan })]).toEqual([false, true])
  // The project changed since, so what was found does not fit it any more.
  expect(after(1, { looked: { at: now, newest: '0.21.0' } })).toBe(true)
  const why = { looked: null, not_possible: 'No lock file.' }
  expect(after(0, why)).toBe(false)
  expect(after(0, { ...why, command: 'phlo upgrade packages' })).toBe(true)
})

it('says what newer packages bring', () => {
  const newer = {
    token: plan.token,
    created_at: now,
    from: '0.20.0 (aaaaaaa)',
    to: '0.20.0 (bbbbbbb)',
    packages: [{ name: 'phlo', before: '1', after: '2' }],
    whats_new: {
      problem: null,
      from_at: '2026-12-20T12:00:00Z',
      to_at: '2026-12-23T12:00:00Z',
      link: null,
      sections: [
        { name: 'Added' as const, count: 50, notes: [] },
        { name: 'Fixed' as const, count: 13, notes: [] },
      ],
      left_out: 0,
    },
  }
  expect(newerWords(newer)).toEqual({
    title: 'A newer phlo, with 63 changes',
    more: 'It is 3 days newer than yours.',
  })
  expect(newerWords({ ...newer, to: '0.21.0' }).title).toBe(
    'phlo 0.21.0, with 63 changes',
  )
  expect(newerWords({ ...newer, whats_new: null })).toEqual({
    title: 'A newer phlo',
    more: '',
  })
  expect(newerWords({ ...newer, to: newer.from })).toEqual({
    title: '1 newer package',
    more: 'phlo itself is the newest already.',
  })
})

it('says how an upgrade went', () => {
  expect(outcome(upgrade).more).toBe(
    '642 tables checked, with the same rows as before.',
  )
  const undone = outcome({
    ...upgrade,
    state: 'rolled_back',
    error: 'trino did not start',
  })
  expect(undone).toMatchObject({
    words: 'It did not work, so phlo put 0.20.0 back',
    more: 'trino did not start',
  })
  expect(outcome({ ...upgrade, state: 'rolled_back' }).words).toBe('Undone')
  expect(
    outcome({ ...upgrade, state: 'rolled_back', not_started: ['trino'] }).more,
  ).toBe('Everything is back, but Trino did not start.')
  expect(done([{ ...upgrade, state: 'planned' }, upgrade])).toEqual([upgrade])
})
