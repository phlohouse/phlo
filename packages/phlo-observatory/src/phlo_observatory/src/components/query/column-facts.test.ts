/** Verifies what is asked about a column and how the answer is worded. */
import { describe, expect, it } from 'vitest'
import { columnQuestions, columnWords } from './column-facts'
import type { PickTable } from '@/lib/pick-tables'

const table: PickTable = {
  sql: 'raw.orders',
  schema: 'raw',
  name: 'orders',
  asset: null,
  team: null,
  description: null,
  uses: 0,
}
const ask = (name: string, type: string) =>
  columnQuestions({ table, name, type })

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
