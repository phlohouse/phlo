/** The project's models, sorted into the domains of their tables. */
import { NO_DOMAIN, byDomain } from './domains'
import type { ChangeSummary } from './data/api/changes'
import type { ListedTable } from './data/api/tables'
import type { TransformModel } from './data/api/transform'

export type PickModel = {
  /** The asset it makes, which is also what the terminal calls it. */
  model: string
  /** What people call it. */
  name: string
  domain: string
  layer: ListedTable['layer']
  description: string | null
  uses: number
}

export function pickModels(
  models: Array<Pick<TransformModel, 'asset_id'>>,
  tables: Array<ListedTable>,
): Array<PickModel> {
  const known = new Map(tables.map((table) => [table.asset_id, table]))
  return models
    .map((item) => {
      const table = known.get(item.asset_id)
      return {
        model: item.asset_id,
        name: item.asset_id.split(/[./]/).at(-1) ?? item.asset_id,
        domain: table?.domain ?? NO_DOMAIN,
        layer: table?.layer ?? null,
        description: table?.description ?? null,
        uses: table?.uses ?? 0,
      }
    })
    .sort((a, b) => a.name.localeCompare(b.name))
}

export function modelDomains(models: Array<PickModel>) {
  const domains = new Map<string, Array<PickModel>>()
  for (const model of models)
    domains.set(model.domain, [...(domains.get(model.domain) ?? []), model])
  return [...domains]
    .map(([domain, items]) => ({ domain, items }))
    .sort((a, b) => byDomain(a.domain, b.domain))
}

const finished = new Set<ChangeSummary['state']>([
  'live',
  'undone',
  'thrown_away',
])

/** Someone still works on it, or has to look at it. */
export const isOpen = (change: Pick<ChangeSummary, 'state'>) =>
  !finished.has(change.state)

/** "Late orders, by country" as a table's name: late_orders_by_country */
export const tableStem = (title: string) =>
  title
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '')
    .replace(/^(\d)/, '_$1')
    .slice(0, 63)
    .replace(/(.)_+$/, '$1') || 'new_table'
