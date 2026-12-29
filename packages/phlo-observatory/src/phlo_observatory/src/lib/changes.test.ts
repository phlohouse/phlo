/** The sentences that say what a change to a model does. */
import { describe, expect, it } from 'vitest'
import {
  changeTitle,
  changeWhy,
  failing,
  furtherTables,
  lineWords,
  modelState,
  modelWhy,
  nowWords,
  rowsWords,
  tableWords,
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
  fix: null,
})

const part = (model: string, isNew = false) => ({
  model,
  new: isNew,
  builds: true,
  added: 1,
  removed: 0,
  undone: false,
})
const orders = {
  models: [part('shop/orders')],
  state: 'draft' as const,
  undone_models: {},
}

describe('the words of a change', () => {
  it('has a title without a note too', () => {
    const one = { note: 'No tests.\nBecause.', models: [part('a.b')] }
    expect(changeTitle(one)).toBe('No tests')
    expect(changeWhy(one)).toBe('Because.')
    expect(changeTitle({ ...one, note: '' })).toBe('A change to b')
    const made = { note: '', models: [part('b', true)] }
    expect(changeTitle(made)).toBe('A new model: b')
  })

  it('tells what each of several models is for apart from the whole', () => {
    const note = 'b: Sales by week\nc: What comes back'
    const both = { note, models: [part('b', true), part('c', true)] }
    expect(changeTitle(both)).toBe('New models: b and c')
    expect(changeWhy(both)).toBe('')
    expect(modelWhy(both, 'c')).toBe('What comes back')
    expect(changeTitle({ ...both, note: `For the board\n${note}` })).toBe(
      'For the board',
    )
    // One that is alone again needs no name before what it is for.
    expect(changeTitle({ note: 'b: Sales by week', models: [part('b')] })).toBe(
      'Sales by week',
    )
    expect(
      changeTitle({ note: '', models: [part('b'), part('c', true)] }),
    ).toBe('Changes to b and c')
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
  it('sums the rows up over every table', () => {
    const tables = [
      table('orders', { changed: 145, added: 26, removed: 3 }),
      table('weeks', { rows_before: null, rows_after: 48, added: 48 }),
    ]
    expect(rowsWords(tables)).toBe(
      '145 rows changed, 74 rows are new and 3 rows left.',
    )
    expect(rowsWords([table('orders', { same: true })])).toBe('')
  })

  it('names the tables built from its models apart', () => {
    const tables = [table('totals'), table('orders', { same: true })]
    expect(furtherTables(orders, run(tables))).toEqual([tables[0]])
  })

  it('says how far each of its models is', () => {
    const change = {
      ...orders,
      models: ['orders', 'weeks', 'returns'].map((name) => part(name)),
    }
    const tried = run(
      [table('orders', { changed: 2 }), table('weeks', { rows_before: null })],
      {
        status: 'failed',
        assets: [{ ...failed('The column x is missing'), key: 'shop/returns' }],
      },
    )
    const words = change.models.map((item) => modelState(change, item, tried))
    expect(words).toEqual([
      { tone: 'ok', words: '2 rows change' },
      { tone: 'ok', words: 'Works, 100 rows' },
      { tone: 'bad', words: 'The column x is missing' },
    ])
    expect(failing(change, tried).map(({ model }) => model)).toEqual([
      'returns',
    ])
    expect(failing(change, { ...tried, current: false })).toEqual([])
    const undone = { ...part('weeks'), undone: true }
    expect(modelState(change, undone, tried).words).toBe('Undone')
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
      '1 row leaves, 2 rows are new, 3 rows change, new columns a and b, another type for column c',
    )
    expect(tableWords(table('orders', { note: 'no key' }))).toBe('No key')
  })

  it('only says that a model does not build when it does not', () => {
    const broken = run([], {
      status: 'failed',
      assets: [failed('No column x')],
    })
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
