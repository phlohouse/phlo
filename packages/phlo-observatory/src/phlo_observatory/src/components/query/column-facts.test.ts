/** Verifies what is asked about a column and how the answer is worded. */
import { describe, expect, it } from 'vitest'
import {
  averageByDay,
  columnQuestions,
  dayOf,
  spread,
} from '@/lib/column-questions'
import { columnWords } from './column-facts'

const ask = (name: string, type: string) =>
  columnQuestions('raw.orders', name, type)

describe('what one column holds', () => {
  it('counts the values of text and lists the ones it holds the most', () => {
    const { facts, values } = ask('Order status', 'varchar')
    expect(facts).toContain('count(distinct "Order status") as different')
    expect(facts).not.toContain('avg(')
    expect(values).toContain('select "Order status" as value')
  })

  it('asks a number for its range and average', () => {
    const { facts, values } = ask('amount', 'double')
    expect(facts).toContain('min(amount) as smallest')
    expect(facts).toContain('avg(cast(amount as double)) as average')
    expect(values).toBeNull()
  })

  it('only counts a list, which has no order and no equals everywhere', () => {
    expect(ask('tags', 'array(varchar)')).toEqual({
      facts:
        'select count(*) as all_rows, count(tags) as filled\nfrom raw.orders',
      values: null,
    })
  })

  it('shares a number out over equal stretches, with the largest in the last one', () => {
    const asked = spread('raw.orders', 'total', -10, 150)
    expect(asked).toMatchObject({ from: -10, width: 10, places: 16 })
    expect(asked?.sql).toContain(
      'least(cast(floor((cast(total as double) - (-10)) / 10) as integer), 15)',
    )
    expect(spread('raw.orders', 'total', 5, 5)).toBeNull()
  })

  it('follows a number by the first date that is not a tool’s own', () => {
    const columns = [
      { name: '_loaded_at', type: 'timestamp' },
      { name: 'placed_at', type: 'timestamp(6)' },
      { name: 'total', type: 'double' },
    ]
    expect(dayOf(columns, columns[2])).toBe('placed_at')
    expect(dayOf([columns[2]], columns[2])).toBeUndefined()
    expect(averageByDay('raw.orders', 'placed_at', 'total')).toContain(
      'avg(cast(total as double)) as value',
    )
    expect(averageByDay('raw.orders', 'placed_at', null)).toContain('count(*)')
  })

  it('says how much is missing', () => {
    const words = (row: Record<string, number>) => columnWords('varchar', row)
    expect(words({ all_rows: 1200, filled: 1200, different: 3 })).toBe(
      'Text. 3 different values, never empty.',
    )
    expect(words({ all_rows: 1200, filled: 1000, different: 1 })).toBe(
      'Text. 1 different value, empty in 200 of 1,200 rows.',
    )
    expect(words({ all_rows: 5, filled: 0 })).toBe('Text. Always empty.')
    expect(words({ all_rows: 0, filled: 0 })).toBe(
      'Text. The table has no rows.',
    )
  })
})
