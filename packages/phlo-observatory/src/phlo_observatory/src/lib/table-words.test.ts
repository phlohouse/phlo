/** Tests which tables count as dropped. */
import { expect, it } from 'vitest'
import { dropOf, droppedByName } from './table-words'

const drop = (table: string, taken: boolean) => ({
  table,
  drop_id: table,
  dropped_at: '2026-12-25T10:00:00Z',
  dropped_by: null,
  kept_until: null,
  name_taken: taken,
  may_restore: true,
})

it('finds the drop of a table, unless a new table has its name', () => {
  const dropped = droppedByName([
    drop('silver.Orders', false),
    drop('silver.stock', true),
  ])
  expect(dropOf(dropped, { relation: 'silver.orders' })?.drop_id).toBe(
    'silver.Orders',
  )
  expect(dropOf(dropped, { relation: 'silver.stock' })).toBeUndefined()
  expect(dropOf(dropped, { relation: null })).toBeUndefined()
})
