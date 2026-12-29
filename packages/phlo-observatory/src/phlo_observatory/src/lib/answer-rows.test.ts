/** Checks what is said about one row of an answer. */
import { describe, expect, it } from 'vitest'
import {
  alike,
  amounts,
  columnSpread,
  placeAmong,
  tableOf,
} from './answer-rows'
import type { PickTable } from './pick-tables'
import type { QueryResult } from './data/api/query'

const result: QueryResult = {
  columns: [
    { name: 'order_id', type: 'bigint' },
    { name: 'customer_id', type: 'bigint' },
    { name: 'status', type: 'varchar' },
    { name: 'total', type: 'double' },
    { name: 'same', type: 'double' },
  ],
  rows: [
    { order_id: 1, customer_id: 7, status: 'paid', total: 0, same: 1 },
    { order_id: 2, customer_id: 7, status: 'paid', total: 12, same: 1 },
    { order_id: 3, customer_id: 8, status: 'paid', total: 120, same: 1 },
    { order_id: 4, customer_id: 9, status: null, total: null, same: 1 },
  ],
  has_more: false,
}
const known = (sql: string, asset: string | null = sql): PickTable => ({
  sql,
  schema: 'raw',
  name: sql,
  asset,
  domain: null,
  description: null,
  uses: 0,
})

describe('one row of an answer', () => {
  it('compares amounts before numbers that only name something', () => {
    expect(amounts(result)).toEqual(['total', 'order_id', 'customer_id'])
    expect(columnSpread(result, 'status')).toEqual({ different: 1, empty: 1 })
  })

  it('finds where its number sits', () => {
    const place = placeAmong(result, 'total', 1)
    expect(place?.times.reduce((sum, count) => sum + count)).toBe(3)
    expect(place?.at).toBe(1)
    expect(placeAmong(result, 'total', 2)?.at).toBe(11)
    expect(placeAmong(result, 'total', 3)?.at).toBe(-1)
    expect(placeAmong(result, 'same', 0)).toBeNull()
  })

  it('finds the rows that share the most telling value', () => {
    expect(alike(result, 0)).toEqual({
      name: 'customer_id',
      value: '7',
      at: [0, 1],
    })
    expect(alike(result, 3)).toBeNull()
  })

  it('tells which table it reads, however it is written', () => {
    const tables = [known('raw.orders'), known('raw."Odd name"')]
    const from = (sql: string) => tableOf(sql, tables)?.sql
    expect(from('select * from RAW.Orders o')).toBe('raw.orders')
    expect(from('select 1 from lake."raw"."orders"')).toBe('raw.orders')
    expect(from('with a as (select 1) select * from a join raw . orders')).toBe(
      'raw.orders',
    )
    expect(from('select * from raw.orders_old')).toBeUndefined()
    expect(from('select 1')).toBeUndefined()
    expect(tableOf('select 1 from x', [known('x', null)])).toBeNull()
  })
})
