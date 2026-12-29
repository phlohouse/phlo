/** What the bar says about each thing that people start, and which of them it keeps showing. */
import { describe, expect, it } from 'vitest'
import {
  canRepeat,
  inTheBar,
  jobPath,
  jobWords,
  opensItsPage,
  tell,
  took,
  whoStarted,
} from './work'
import { going, jobItem, later, now, runItem, start } from './work.fixture'
import type { HostJob } from './data/api/host'
import type { WorkItem } from './data/api/work'
import type { Seen } from './work'
import type { Run } from './work.fixture'

const said = (item: WorkItem) => {
  const { title, about, share } = tell(item, now, (id) => `the job ${id}`)
  return { title, about, share }
}
const over = (state: HostJob['state'], more: Partial<HostJob> = {}) =>
  jobItem({ state, finished_at: later, going: null, ...more })

describe('what the lakehouse’s computer does', () => {
  it('says which step it is at and how long it mostly takes', () => {
    expect(said(jobItem())).toEqual({
      title: 'Backing up the lakehouse',
      about: 'Copy settings, 2 of 3. 14 s so far, mostly 30 s.',
      share: 0.4,
    })
  })

  it('does not count steps while it does not know all of them', () => {
    const { about } = said(jobItem({ going: going({ all_known: false }) }))
    expect(about).toBe('Copy settings. 14 s so far, mostly 30 s.')
  })

  it('says how much is downloaded', () => {
    const { about } = said(
      jobItem({
        going: going({
          fetched_bytes: 612 * 1024 ** 2,
          fetching_bytes: 1100 * 1024 ** 2,
        }),
      }),
    )
    expect(about).toMatch(/^Downloading, 612 MB of 1\.1 GB\./)
  })

  it.each<[HostJob['state'], string, string]>([
    ['done', 'The lakehouse is backed up', 'It took 30 s.'],
    ['failed', 'The backup could not be made', 'No room left on the disk.'],
    ['stopped', 'Backing up the lakehouse: stopped', 'Someone stopped it.'],
  ])('says how it ended when it is %s', (state, title, about) => {
    const reason = state === 'failed' ? 'no room left on the disk.' : null
    expect(said(over(state, { said: reason }))).toEqual({
      title,
      about,
      share: null,
    })
  })

  it('says so when nobody is there to finish it', () => {
    expect(said(jobItem({ left_alone: true })).about).toMatch(/stopped before/)
    expect(said(jobItem({ left_alone: true, state: 'waiting' })).about).toMatch(
      /runs again/,
    )
  })

  it('keeps the name of a service as it is, and names what it does not know', () => {
    const { done } = jobWords({
      kind: 'services.restart',
      details: { services: ['trino', 'nessie'] },
      title: 'Restart',
    })
    expect(done).toBe('trino and nessie restarted')
    expect(
      jobWords({ kind: 'later.kind', details: {}, title: 'Do it' }).done,
    ).toBe('Do it: done')
  })

  it('opens the page of what stops everything, and of a change its own', () => {
    expect(opensItsPage('upgrades.apply')).toBe(true)
    expect(opensItsPage('backups.create')).toBe(false)
    const change = { kind: 'changes.live', details: { change: 'orders-1' } }
    expect(jobPath(jobItem(change).job!)).toBe('/changes/orders-1')
    expect(jobPath(jobItem().job!)).toBe('/work/j1')
  })

  it('only repeats what needs nothing filled in', () => {
    expect(canRepeat('backups.create')).toBe(true)
    expect(canRepeat('secrets.set')).toBe(false)
  })
})

describe('runs', () => {
  it('says which part of its only table it is at', () => {
    expect(said(runItem({}, { doing: 'validate' }))).toEqual({
      title: 'Updating orders',
      about: 'Check the rows. 14 s so far.',
      share: null,
    })
  })

  it('counts its tables, and goes by the time when that is further', () => {
    const many = { tables: ['a', 'b', 'c'], table_count: 4 }
    expect(said(runItem(many, { tables_done: 1 }))).toEqual({
      title: 'Updating a, b and 2 others',
      about: '1 of 4 done. 14 s so far.',
      share: 0.25,
    })
    expect(
      said(runItem(many, { tables_done: 1, usual_seconds: 20 })).share,
    ).toBe(0.7)
    // It is not over, however long it takes.
    expect(said(runItem(many, { usual_seconds: 2 })).share).toBe(0.95)
  })

  it('says what it came to, and why it did not work', () => {
    const ended = { ended_at: later, duration_seconds: 30 }
    expect(
      said(
        runItem(
          { ...ended, state: 'worked' },
          { rows: 1200, checks_passed: 9, checks_failed: 1 },
        ),
      ),
    ).toMatchObject({
      title: 'orders is up to date',
      about: 'It took 30 s. 1,200 rows. 9 of 10 checks passed.',
    })
    expect(
      said(runItem({ ...ended, state: 'failed', reason: 'no such file' })),
    ).toMatchObject({
      title: 'orders could not be updated',
      about: 'No such file.',
    })
  })

  it('goes by the name of the job when it builds no table', () => {
    const none = { tables: [], table_count: 0, job_id: 'tidy' }
    expect(said(runItem(none)).title).toBe('Running the job tidy')
  })

  it('has one line for all days of a load', () => {
    const load = {
      id: 'two-years',
      total: 90,
      first: '2026-09-01',
      last: '2026-11-29',
      worked: 30,
      failed: 0,
      cancelled: 0,
      running: 1,
      waiting: 59,
      seconds_left: 120,
      tries: 1,
      stopping: false,
    } as unknown as Run['backfill']
    const told = tell(
      runItem({ backfill: load }, { what: 'backfill' }),
      now,
      String,
    )
    expect(told.title).toBe('Loading 90 days of orders')
    expect(told.about).toMatch(/^30 of 90 days/)
    expect(told.path).toBe('/runs/loads/two-years')
  })
})

describe('what stays in the bar', () => {
  const seen: Seen = { since: start, ids: [] }
  const ids = (items: Array<WorkItem>, looked = seen) =>
    inTheBar({ items }, looked).map(({ id }) => id)
  const failed = over('failed', { id: 'bad', details: { a: 1 } })

  it('shows all that goes on, and the failures beside it', () => {
    expect(ids([jobItem(), over('done', { id: 'fine' }), failed])).toEqual([
      'j1',
      'bad',
    ])
  })

  it('says of what went well only the last', () => {
    const before = over('done', {
      id: 'before',
      finished_at: now,
      details: { b: 1 },
    })
    expect(ids([over('done', { id: 'last' }), before, failed])).toEqual([
      'last',
      'bad',
    ])
  })

  it('does not go back to an older result once the last was looked at', () => {
    const before = over('done', { id: 'before', finished_at: now })
    const last = over('done', { id: 'last', details: { b: 1 } })
    expect(
      ids([last, before, failed], { since: start, ids: ['last'] }),
    ).toEqual(['bad'])
  })

  it('forgets a failure once the same worked', () => {
    const again = over('done', { id: 'again', details: { a: 1 } })
    expect(ids([again, failed])).toEqual(['again'])
    const table = (id: string, state: Run['state'], tables: Array<string>) =>
      runItem({ run_id: id, state, tables, ended_at: later })
    expect(
      ids([
        table('r2', 'worked', ['b', 'a']),
        table('r1', 'failed', ['a', 'b']),
      ]),
    ).toEqual(['r2'])
  })

  it('leaves out what was closed, shown, or ended for someone else', () => {
    expect(ids([failed], { since: later, ids: [] })).toEqual([])
    expect(
      inTheBar({ items: [failed] }, { since: start, ids: ['bad'] }),
    ).toEqual([])
    expect(ids([{ ...failed, mine: false }])).toEqual([])
    expect(ids([{ ...jobItem(), mine: false }])).toEqual(['j1'])
  })
})

it('says who started it, unless that is only you', () => {
  const sam = { ...jobItem(), mine: false, asked_by: 'sam@shop' }
  const nobody = { ...sam, asked_by: '0f8fad5b-d9cb-469f-a165-70867728950e' }
  expect(whoStarted([jobItem()])).toBe('')
  expect(whoStarted([sam, jobItem(), jobItem()])).toBe(
    'You started 2 and sam@shop started 1.',
  )
  expect(whoStarted([nobody])).toBe('Someone started 1.')
})

it('never says that something took no time', () => {
  expect(took(0)).toBe('under 0.1 s')
  expect(took(3.14)).toBe('3.1 s')
})
