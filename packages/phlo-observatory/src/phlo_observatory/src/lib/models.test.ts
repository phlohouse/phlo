/** The models list: which ones to show, by domain. */
import { describe, expect, it } from 'vitest'
import { isOpen, modelDomains, pickModels, tableStem } from './models'
import type { ListedTable } from './data/api/tables'

const table = (asset_id: string, domain: string) =>
  ({
    asset_id,
    domain,
    layer: 'silver',
    description: null,
    uses: 2,
  }) as unknown as ListedTable

describe('the models of a project', () => {
  it('sorts them into the domains of their tables', () => {
    const models = pickModels(
      [
        { asset_id: 'shop/orders' },
        { asset_id: 'web.visits' },
        { asset_id: 'new' },
      ],
      [table('shop/orders', 'Shop'), table('web.visits', 'Shop')],
    )
    expect(models.map(({ name, model }) => [name, model])).toEqual([
      ['new', 'new'],
      ['orders', 'shop/orders'],
      ['visits', 'web.visits'],
    ])
    expect(
      modelDomains(models).map(({ domain, items }) => [domain, items.length]),
    ).toEqual([
      ['Shop', 2],
      ['No domain', 1],
    ])
  })

  it('knows which changes someone still works on', () => {
    expect(isOpen({ state: 'sent_back' })).toBe(true)
    expect(isOpen({ state: 'undone' })).toBe(false)
  })

  it.each([
    ['Late orders, by country', 'late_orders_by_country'],
    ['2026 plan', '_2026_plan'],
    ['Égalité', 'galit'],
    ['!!', 'new_table'],
    ['a'.repeat(62) + ' b', 'a'.repeat(62)],
  ])('turns %j into the name of a table', (title, name) => {
    expect(tableStem(title)).toBe(name)
  })
})
