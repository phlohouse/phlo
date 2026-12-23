/** Checks the words and the questions for tables made from files. */
import { describe, expect, it } from 'vitest'
import { brokenFileTable, fileTable } from './file-table.fixture'
import {
  badRows,
  checkWords,
  countByKind,
  fileTableSummary,
  nameProblem,
  problemMessage,
  problemSummary,
  questionsFor,
  readDate,
  suggestedName,
  things,
} from './file-tables'

describe('names', () => {
  it.each([
    ['orders.csv', 'orders'],
    ['Orders 2026-12-13.csv', 'orders'],
    ['2026_sales.CSV', 'sales'],
    ['Kunden & Co.csv', 'kunden_co'],
    ['2026.csv', 'my_table'],
  ])('suggests a name for %s', (file, name) => {
    expect(suggestedName(file)).toBe(name)
    expect(nameProblem(name)).toBeNull()
  })

  it.each([
    ['orders', 'order', 'orders'],
    ['companies', 'company', 'companies'],
    ['boxes', 'box', 'boxes'],
    ['sales_2026', 'row', 'rows'],
    ['news', 'row', 'rows'],
    ['address', 'row', 'rows'],
  ])('knows what one of the rows of %s is called', (table, one, many) => {
    expect(things(table)).toEqual({ one, many })
  })
})

it('reads a date by the order someone chose', () => {
  expect(readDate('03/12/2026', 'day_first')).toBe('3 Dec 2026')
  expect(readDate('03/12/2026', 'month_first')).toBe('12 Mar 2026')
  expect(readDate('2026-12-03', 'iso')).toBe('3 Dec 2026')
  // No day 31 in month 31: the text stays as it is.
  expect(readDate('31/31/2026', 'day_first')).toBe('2026-31-31')
})

it('says a check as a sentence', () => {
  const words = things('orders')
  const say = (
    column: string,
    rule: Parameters<typeof checkWords>[0]['rule'],
    value: number | Array<string> | null = null,
  ) => checkWords({ column, rule, value }, words)
  expect(say('amount', 'required')).toBe('Every order has an amount')
  expect(say('order_id', 'unique')).toBe('No order_id appears twice')
  expect(say('amount', 'minimum', 0)).toBe('The amount is never below 0')
  expect(say('country', 'one_of', ['DE', 'GB', 'US'])).toBe(
    'The country is DE, GB or US',
  )
})

describe('a row that is wrong', () => {
  it('is named so that someone else can find it', () => {
    const file = brokenFileTable()
    expect(problemSummary(file)).toBe('one has no country')
    expect(problemMessage(file)).toBe(
      'Row 15 of next.csv (order_id 214) has no country. Could you correct it and send the file again?',
    )
    const [first] = file.problems
    if (!first) throw new Error('The fixture has a problem')
    const second = { ...first, row: 16, values: { order_id: '215' } }
    expect(
      problemMessage({
        ...file,
        problems: [first, second],
        problem_count: 3,
      }).split('\n'),
    ).toEqual([
      'Could you correct these and send the file again?',
      'next.csv, row 15 (order_id 214) has no country.',
      'next.csv, row 16 (order_id 215) has no country.',
      'And 1 more.',
    ])
  })

  it('is shown once with everything that is wrong in it', () => {
    const { problems } = brokenFileTable()
    const [first] = problems
    if (!first) throw new Error('The fixture has a problem')
    const rows = badRows([
      first,
      { ...first, column: 'amount', message: 'amount is -1, below 0.' },
      { ...first, row: null, column: null },
    ])
    expect(rows).toHaveLength(1)
    expect(Object.keys(rows[0]?.wrong ?? {})).toEqual(['country', 'amount'])
  })
})

describe('questions', () => {
  const ask = (changes = {}) => questionsFor(fileTable(changes), 'raw.orders')

  it('fit the columns there are', () => {
    expect(ask().map((question) => question.ask)).toEqual([
      'Which country has the highest total amount?',
      'How many orders are there each day?',
      'What is a typical amount?',
      'Which customer has the most orders?',
    ])
  })

  it('are answered in a sentence', () => {
    const [most] = ask()
    expect(
      most?.says([
        { country: 'US', total_amount: 90 },
        { country: 'GB', total_amount: '80.5' },
      ]),
    ).toEqual({
      title: 'US, ahead of GB',
      more: '90 in total. GB is 9.5 behind.',
    })
    expect(most?.says([]).title).toBe('There is nothing to count yet')
  })

  it('count by month when there are too many days', () => {
    const columns = fileTable().columns.map((column) =>
      column.type === 'date' ? { ...column, lowest: '2025-01-01' } : column,
    )
    const when = ask({ columns }).find((question) => question.id === 'when')
    expect(when?.ask).toBe('How many orders are there each month?')
    expect(when?.sql).toContain("date_trunc('month', ordered_at) as first_day")
  })

  it('put names that SQL uses itself in quotes', () => {
    const [column] = fileTable().columns.filter(
      ({ name }) => name === 'country',
    )
    if (!column) throw new Error('The fixture has a country')
    const file = fileTable({ columns: [{ ...column, name: 'group' }] })
    expect(countByKind(file, 'raw.orders')?.sql).toContain('group by "group"')
  })

  it('always have one', () => {
    expect(ask({ columns: [] }).map((question) => question.ask)).toEqual([
      'How many orders are there?',
    ])
  })
})

it('says how much there is and from when', () => {
  expect(fileTableSummary(fileTable())).toBe(
    '200 orders, from 1 Dec 2026 to 12 Dec 2026.',
  )
})
