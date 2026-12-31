// Names of tables in a text become links to their pages.

import { describe, expect, it } from 'vitest'
import { markNames } from './table-links'

const names = ['gold.sales', 'gold.sales_daily', 'orders']

describe('names of tables in an answer', () => {
  it('marks the names it knows, the longest first', () => {
    expect(markNames('From gold.sales_daily, not gold.sales.', names)).toBe(
      'From `gold.sales_daily`, not `gold.sales`.',
    )
  })

  it('leaves code, columns and parts of words alone', () => {
    for (const text of [
      'See `orders` here.',
      '```sql\nselect * from orders\n```',
      '```sql\nselect * from orders',
      'See [this](https://shop.test/orders) or https://shop.test/orders',
      'orders.id and reorders and raw.orders',
    ])
      expect(markNames(text, names)).toBe(text)
  })

  it('leaves the text as it is where it knows no names', () => {
    expect(markNames('orders', [])).toBe('orders')
  })
})
