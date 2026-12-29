/** Verifies which tables a query offers, how they are named in SQL and who they belong to. */
import { describe, expect, it } from 'vitest'
import { firstRows, groupTables, nearTables, pickTables } from './pick-tables'

const known = (relation: string, domain: string, uses = 0) => ({
  relation,
  asset_id: `asset-${relation}`,
  domain,
  description: null,
  uses,
})
const tables = pickTables({
  schemas: [
    { name: 'raw', tables: ['orders', 'Order "lines"', 'loose'] },
    { name: 'marts', tables: ['revenue'] },
    { name: 'information_schema', tables: ['columns'] },
  ],
  known: [
    known('RAW.ORDERS', 'sales', 2),
    known('marts.revenue', 'finance', 9),
    known('marts.gone', 'finance', 50),
  ],
})

describe('tables to pick from', () => {
  it('offers what the engine can read, quoted when it has to be', () => {
    expect(tables.map((table) => table.sql)).toEqual([
      'raw.loose',
      'raw."Order ""lines"""',
      'raw.orders',
      'marts.revenue',
    ])
    expect(tables[2]).toMatchObject({ asset: 'asset-RAW.ORDERS', uses: 2 })
    expect(firstRows(tables[1])).toContain('from raw."Order ""lines"""')
  })

  it('puts domains first and the rest under their schema', () => {
    const groups = groupTables(tables)
    expect(groups.map((group) => group.key)).toEqual([
      'domain:finance',
      'domain:sales',
      'schema:raw',
    ])
    expect(groups[2].tables.map((table) => table.name)).toEqual([
      'loose',
      'Order "lines"',
    ])
  })

  it('shows what was picked lately, or else what is read the most', () => {
    expect(nearTables(tables, ['raw.loose', 'raw.gone'])).toMatchObject({
      title: 'Used lately',
      tables: [{ name: 'loose' }],
    })
    expect(nearTables(tables, []).tables.map((table) => table.name)).toEqual([
      'revenue',
      'orders',
    ])
  })
})
