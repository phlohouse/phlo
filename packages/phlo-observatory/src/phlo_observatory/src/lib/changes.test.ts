/** The sentences that say what a change to a model does. */
import { describe, expect, it } from 'vitest'
import {
  changeTitle,
  downstreamWords,
  headline,
  lineWords,
  nowWords,
  tableWords,
  triedTables,
  verdicts,
} from './changes'
import type { ChangeTry, TriedTable } from './data/api/changes'

const table = (name: string, more: Partial<TriedTable> = {}): TriedTable => ({
  table: `raw.${name}`,
  same: false,
  rows_before: 100,
  rows_after: 100,
  added: 0,
  removed: 0,
  changed: 0,
  key: [],
  changed_columns: {},
  columns_added: [],
  columns_removed: [],
  columns_retyped: {},
  note: null,
  ...more,
})

const run = (
  tables: Array<TriedTable>,
  more: Partial<ChangeTry> = {},
): ChangeTry => ({
  name: 'orders-1',
  status: 'success',
  created_at: '2026-12-23T10:00:00Z',
  expires_at: '2026-12-30T10:00:00Z',
  current: true,
  partition: null,
  error: null,
  assets: [],
  left_out: [],
  tables,
  warnings: [],
  ...more,
})

const failed = (error: string | null, checks: Array<string> = []) => ({
  key: 'shop/orders',
  status: 'failed',
  duration_seconds: 1,
  error,
  reason: error,
  failed_checks: checks,
})

const orders = { model: 'shop/orders', state: 'draft' } as const

describe('the words of a change', () => {
  it('has a title without a note too', () => {
    const change = {
      note: 'No tests\nBecause.',
      model: 'a.b',
      new_model: false,
    }
    expect(changeTitle(change)).toBe('No tests')
    expect(changeTitle({ ...change, note: '' })).toBe('A change to b')
    expect(changeTitle({ ...change, note: '', new_model: true })).toBe(
      'A new model: b',
    )
  })

  it.each([
    [1, 1, '1 line changes'],
    [3, 3, '3 lines change'],
    [2, 1, '2 new lines, 1 line gone'],
    [0, 2, '2 lines gone'],
    [0, 0, ''],
  ])('says %d new and %d old lines', (added, removed, words) => {
    expect(lineWords(added, removed)).toBe(words)
  })

  it('says what the last try of a draft found', () => {
    expect(nowWords({ state: 'draft', tried: null }).words).toBe('Draft')
    expect(nowWords({ state: 'draft', tried: 'failed' }).tone).toBe('bad')
    expect(nowWords({ state: 'live', tried: 'success' }).words).toBe('Live')
  })
})

describe('what a try found', () => {
  it.each([
    [
      table('orders', { removed: 41 }),
      '41 rows would leave orders',
      '41 rows left orders',
    ],
    [
      table('orders', { added: 1 }),
      'orders would get 1 more row',
      'orders got 1 more row',
    ],
    [
      table('orders', { changed: 2 }),
      '2 rows of orders would change',
      '2 rows of orders changed',
    ],
    [
      table('orders', { added: 1, removed: 1 }),
      'orders would change',
      'orders changed',
    ],
    [
      table('orders', { rows_before: null, added: 100 }),
      'orders would have 100 rows',
      'orders has 100 rows',
    ],
  ])('sums it up, before and after it is live', (found, before, after) => {
    expect(headline(orders, run([found]))).toBe(before)
    expect(headline({ ...orders, state: 'live' }, run([found]))).toBe(after)
  })

  it('names the tables built from the model when only those change', () => {
    const tables = [table('totals'), table('orders', { same: true })]
    expect(triedTables(orders, run(tables))[0].table).toBe('raw.orders')
    expect(headline(orders, run(tables))).toBe(
      '1 table built from it would change',
    )
    expect(
      headline(orders, run(tables.map((item) => ({ ...item, same: true })))),
    ).toBe('No table would change')
  })

  it.each([
    [[], 'Nothing else is built from it.'],
    [[true], 'The table built from it stays the same.'],
    [[false], 'The table built from it changes too.'],
    [[true, true], 'The 2 tables built from it stay the same.'],
    [[false, true, true], '1 of the 3 tables built from it changes.'],
  ])('says what happens downstream: %j', (same, words) => {
    const others = same.map((is, index) => table(`t${index}`, { same: is }))
    expect(downstreamWords(orders, run([table('orders'), ...others]))).toBe(
      `${words} Nothing is live yet.`,
    )
  })

  it('says what happens to the rows and columns of a table', () => {
    expect(
      tableWords(
        table('orders', {
          removed: 1,
          added: 2,
          changed: 3,
          columns_added: ['a', 'b'],
          columns_retyped: { c: ['int', 'text'] },
        }),
      ),
    ).toBe(
      '1 row leaves, 2 rows are new, 3 rows change, new: a and b, another type: c',
    )
    expect(tableWords(table('orders', { note: 'no key' }))).toBe('no key')
  })

  it('only says that a model does not build when it does not', () => {
    const broken = run([], {
      status: 'failed',
      assets: [failed('No column x')],
    })
    expect(headline(orders, broken)).toBe('orders would not build')
    expect(verdicts(broken)).toEqual([
      { tone: 'bad', words: 'It does not build' },
    ])
  })

  it('tells a failed check apart from a model that does not build', () => {
    const checked = run([table('orders', { columns_removed: ['x'] })], {
      status: 'failed',
      assets: [failed(null, ['unique_id'])],
    })
    expect(verdicts(checked).map(({ tone, words }) => [tone, words])).toEqual([
      ['ok', 'It builds'],
      ['bad', '1 check fails'],
      ['warn', 'Columns go or change type'],
    ])
  })
})
