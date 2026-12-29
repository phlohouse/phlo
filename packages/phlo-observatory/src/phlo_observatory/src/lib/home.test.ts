/** Checks what Home says about a lakehouse with hundreds of tables. */
import { describe, expect, it } from 'vitest'
import {
  reasonStory,
  stillShown,
  stoppedTables,
} from '@/components/activity/reason'
import { fixesFor } from './fixes'
import { activity, reason } from './activity.fixture'
import { homeRest, homeTitle, homeView } from './home'
import { missingWords } from './reasons'
import { moment, span } from './time'
import { listed } from './words'

const quiet = {
  reasons: [],
  tables: {
    ...activity().tables,
    stopped: 0,
    late: 0,
    never_loaded: 0,
    off: 0,
    domains: activity().tables.domains.map((row) => ({
      ...row,
      stopped: 0,
      late: 0,
      never_loaded: 0,
      off: 0,
    })),
  },
}

describe('home', () => {
  it('counts each reason once, however many tables it stopped', () => {
    const view = homeView(activity(), null)
    expect(homeTitle(view, 0)).toBe(
      '2 problems are holding up 44 of 640 tables',
    )
    expect(homeRest(view)).toBe(
      'Of the others, 580 are up to date, 6 are late and 10 have never been loaded.',
    )
    expect(view.problems.map((problem) => problem.reason.id)).toEqual([
      'shop-db',
      'clicks',
    ])
  })

  it('shows a domain only what stopped its own tables', () => {
    const view = homeView(activity(), ['Finance'])
    expect(view.problems.map(({ stopped }) => stopped)).toEqual([8])
    expect(homeTitle(view, 0)).toBe('1 problem is holding up 8 of 200 tables')
  })

  it('says that a job without tables failed, and counts no table for it', () => {
    const job = { job_id: 'export', state: 'failed' as const, run_id: 'run-1' }
    const failed = reason({ stopped_count: 0, domains: [], jobs: [job] })
    const view = homeView(activity({ ...quiet, reasons: [failed] }), null)
    expect(homeTitle(view, 0)).toBe('1 problem is holding up 1 job')
    expect(homeRest(view)).toBe('Of the tables, 640 are up to date.')
    expect(reasonStory(failed)).toBe('The job export failed.')
    const fixed = reason({
      stopped_count: 0,
      jobs: [{ ...job, state: 'recovered' }],
    })
    const after = homeView(activity({ ...quiet, reasons: [fixed] }), null)
    expect(homeTitle(after, 0)).toBe('Everything is working')
    expect(homeRest(after)).toBe('All 640 tables are up to date.')
    expect(homeTitle(after, 0, [{ title: 'The disk is nearly full' }])).toBe(
      'Nothing is broken, but the disk is nearly full',
    )
  })

  it('counts the tables that are turned off apart from the rest', () => {
    const [shop, ...others] = quiet.tables.domains
    const tables = {
      ...quiet.tables,
      domains: [{ ...shop, off: 2 }, ...others],
    }
    const view = homeView(activity({ ...quiet, tables }), null)
    expect(homeTitle(view, 0)).toBe('Everything is working')
    expect(homeRest(view)).toBe('638 are up to date and 2 are turned off.')
  })

  it('names exported files apart from tables', () => {
    const late = reason({
      stopped_count: 2,
      domains: [
        {
          domain: 'Shop',
          count: 2,
          files: 1,
          names: ['gold.daily_sales', 'daily_sales_file'],
        },
      ],
      affected: ['gold.daily_sales', 'daily_sales_file'],
    })
    const base = activity()
    const view = homeView(
      activity({
        reasons: [late],
        tables: {
          ...base.tables,
          domains: [
            {
              domain: 'Shop',
              tables: 9,
              stopped: 1,
              late: 0,
              never_loaded: 0,
              off: 0,
            },
          ],
        },
      }),
      null,
    )
    expect(homeTitle(view, 0)).toBe(
      '1 problem is holding up 1 of 9 tables and 1 exported file',
    )
  })

  it('says what a problem that only stops a file means for that file', () => {
    const failed = reason({
      stopped_count: 1,
      domains: [
        { domain: 'Shop', count: 1, files: 1, names: ['daily_sales_file'] },
      ],
      affected: ['daily_sales_file'],
    })
    expect(reasonStory(failed)).toBe(
      'daily_sales_file could not be written without it. What was written before stays as it is.',
    )
  })

  it('names only the tables of the domains that are asked for', () => {
    const failed = reason({
      stopped_count: 3,
      domains: [
        { domain: 'Shop', count: 2, files: 0, names: ['raw/a', 'raw/b'] },
        { domain: 'Finance', count: 1, files: 0, names: ['gold/sales'] },
      ],
      affected: ['gold/sales', 'raw/a', 'raw/b'],
    })
    const { problems } = homeView(activity({ reasons: [failed] }), ['Shop'])
    const [{ stopped, files, domains }] = problems
    expect(stoppedTables(failed, stopped, files, domains)).toBe('a and b')
  })

  it('says which days are still missing', () => {
    const missing = ['2025-03-10', '2025-03-12']
    expect(
      reasonStory(reason({ stopped_count: 1, missing, missing_count: 2 })),
    ).toContain('Still missing: 2025-03-10 and 2025-03-12.')
    expect(missingWords({ missing, missing_count: 9 })).toBe('9 days')
  })

  it('does not say all is well while a service is down', () => {
    const view = homeView(activity(quiet), null)
    expect(homeTitle(view, 0)).toBe('Everything is working')
    expect(homeTitle(view, 1)).toBe('Tables are fine, but 1 service is down')
  })
})

describe('what to do about a reason', () => {
  it('always offers to run it again, once', () => {
    for (const kind of [
      'unreachable',
      'refused',
      'stopped',
      'column',
      'new_column',
      'file',
      'check',
      'code',
      'error',
    ] as const) {
      const fixes = fixesFor(reason({ kind, file: 'workflows/orders.py' }))
      expect(fixes.filter((fix) => fix.run)).toHaveLength(1)
    }
  })

  it('says how to keep a new column', () => {
    const says = fixesFor(reason({ kind: 'new_column', subject: 'surprise' }))
      .map((fix) => fix.says)
      .join(' ')
    expect(says).toContain('Add surprise to the schema of the table')
    expect(says).toContain('on_schema_change="evolve"')
  })

  it('points at the line when phlo knows it', () => {
    const fixes = fixesFor(
      reason({ kind: 'code', file: 'workflows/orders.py', line: 12 }),
    )
    expect(fixes[0]?.says).toContain('workflows/orders.py line 12')
  })
})

describe('words for times and names', () => {
  it('leaves out the day for what happened today', () => {
    const now = '2026-12-22T20:30:00Z'
    expect(moment('2026-12-22T20:10:00Z', 'UTC', now)).toBe('20:10')
    expect(moment('2026-12-21T20:10:00Z', 'UTC', now)).toBe('21 Dec, 20:10')
    expect(moment('2026-12-22T20:10:00Z', 'Asia/Tokyo', now)).toBe('05:10')
  })
  it('keeps lengths short', () => {
    expect([0.42, 38, 660, 7500].map(span)).toEqual([
      '0.4 s',
      '38 s',
      '11 min',
      '2 h 5 min',
    ])
  })
  it('names a few and counts the rest', () => {
    expect(listed(['a', 'b', 'c'])).toBe('a, b and c')
    expect(listed(['a', 'b', 'c'], 38)).toBe('a, b and 36 others')
  })
})

describe('what stopped tables show', () => {
  it('does not promise old data for tables that never loaded', () => {
    const say = (stopped_count: number, never_loaded_count: number) =>
      stillShown(reason({ stopped_count, never_loaded_count }))
    expect(say(4, 4)).toBe('They have never loaded')
    expect(say(1, 1)).toBe('It has never loaded')
    expect(say(4, 1)).toBe(
      'Those that loaded before still show what they last loaded',
    )
    expect(say(1, 0)).toBe('It still shows what it last loaded')
  })
})
