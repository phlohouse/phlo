/** Checks what is asked about a column, and how names with odd signs are written. */
import { describe, expect, it } from 'vitest'
import {
  averageByDay,
  columnQuestions,
  dayOf,
  shown,
  spread,
} from './column-questions'

describe('questions about a column', () => {
  it('asks a number for its range, and text for what it holds the most', () => {
    const amount = columnQuestions('raw.orders', 'total', 'double')
    expect(amount.facts).toContain('avg(cast(total as double))')
    expect(amount.values).toBeNull()
    const status = columnQuestions('raw.orders', 'status', 'varchar')
    expect(status.facts).not.toContain('min(')
    expect(status.values).toContain('group by 1')
  })

  it('quotes a name that is not a plain word', () => {
    expect(columnQuestions('t', 'Unit price', 'varchar').facts).toContain(
      'count("Unit price")',
    )
    expect(columnQuestions('t', 'a.b', 'varchar').facts).toContain(
      'count("a.b")',
    )
  })

  it('has no spread for one value', () => {
    expect(spread('t', 'n', 5, 5)).toBeNull()
    expect(spread('t', 'n', -8, 8)).toMatchObject({ from: -8, width: 1 })
  })

  it('goes by the first date that is not a tool’s own', () => {
    const columns = [
      { name: '_loaded_at', type: 'timestamp' },
      { name: 'placed_on', type: 'date' },
    ]
    expect(dayOf(columns, { name: 'total', type: 'double' })).toBe('placed_on')
    expect(dayOf([], { name: 'total', type: 'double' })).toBeUndefined()
    expect(averageByDay('t', 'placed_on', null)).toContain('count(*) as value')
  })

  it('shows values as people write them', () => {
    expect(shown(null)).toBe('None')
    expect(shown('1234.567')).toBe('1,234.57')
  })
})
