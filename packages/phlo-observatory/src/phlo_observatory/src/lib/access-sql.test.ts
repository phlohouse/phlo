/** Checks the SQL that the People page sends. */
import { describe, expect, it } from 'vitest'
import {
  dropRoleSql,
  newRoleSql,
  readTables,
  removeSql,
  rolesSql,
  strangers,
  tablesOf,
  tablesSql,
  unreadable,
} from './access-sql'
import type { AdminRoleView } from './data/api/admin'

describe('SQL for a change of access', () => {
  it('gives and takes only what changes, and quotes what it must', () => {
    const anna = { kind: 'user', subject: 'anna@example.com' } as const
    expect(rolesSql(anna, ['viewer', 'analyst'], ['analyst', 'admin'])).toBe(
      'GRANT ROLE admin TO USER "anna@example.com";\nREVOKE ROLE viewer FROM USER "anna@example.com";',
    )
    expect(rolesSql(anna, ['viewer'], ['viewer'])).toBe('')
    expect(removeSql({ kind: 'service', subject: 'a"b' })).toBe(
      'DROP SERVICE "a""b";',
    )
    expect(dropRoleSql('Sales Team')).toBe('DROP ROLE "Sales Team";')
  })

  it('makes a role with its tables', () => {
    expect(
      newRoleSql('finance', "Anna's team", {
        read: readTables('gold, silver.orders'),
        write: readTables('*'),
      }),
    ).toBe(
      [
        "CREATE ROLE finance COMMENT = 'Anna''s team';",
        'GRANT SELECT ON SCHEMA gold TO ROLE finance;',
        'GRANT SELECT ON TABLE silver.orders TO ROLE finance;',
        'GRANT WRITE ON ALL SCHEMAS TO ROLE finance;',
      ].join('\n'),
    )
  })

  it('knows which tables a role was given by name', () => {
    const rule = (policy_id: string, resource_id_pattern: string) => ({
      policy_id,
      effect: 'allow',
      action: 'dataset.query',
      resource_type: 'dataset',
      resource_id_pattern,
      principal_attribute_names: [],
      resource_attribute_names: [],
    })
    const role: AdminRoleView = {
      name: 'finance',
      description: null,
      built_in: false,
      groups: [],
      includes: [],
      policies: [
        rule('grant-finance-select-gold.*', 'gold.*'),
        rule('grant-finance-write-gold.sums', 'gold.sums'),
        rule('starting-finance-everywhere-object-read-0', '*'),
      ],
    }
    const before = tablesOf(role)
    expect(before).toEqual({ read: ['gold.*'], write: ['gold.sums'] })
    expect(tablesSql('finance', before, { read: ['gold.*'], write: [] })).toBe(
      'REVOKE WRITE ON TABLE gold.sums FROM ROLE finance;',
    )
  })

  it('says which tables there are none of', () => {
    const there = [{ name: 'gold', tables: ['orders'] }]
    const asked = readTables(
      '*, gold, Gold.Orders, gold.nope, nope, nope.table',
    )
    expect(strangers(asked, there)).toEqual([
      'gold.nope',
      'nope.*',
      'nope.table',
    ])
  })

  it('says what is not a table', () => {
    expect(unreadable(readTables('gold silver.orders, *'))).toBeUndefined()
    expect(unreadable(readTables('lake.gold.orders'))).toBe('lake.gold.orders')
    expect(unreadable(readTables('go*'))).toBe('go*.*')
  })
})
