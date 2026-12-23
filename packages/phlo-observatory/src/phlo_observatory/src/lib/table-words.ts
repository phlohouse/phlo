/** Says how tables are doing, in the same words everywhere. */
import { moment } from './time'
import { are, counted, number } from './words'
import type { ListedTable, TablePage } from './data/api/tables'

/** "20:07", with what is wrong when something is. */
export function updatedWords(
  table: Pick<ListedTable, 'state' | 'updated_at'>,
  zone: string,
  now: string,
) {
  const at = table.updated_at ? moment(table.updated_at, zone, now) : null
  if (table.state === 'never_loaded') return 'Never loaded'
  if (table.state === 'stopped') return at ? `${at}, failed since` : 'Failed'
  if (table.state === 'late') return at ? `${at}, late` : 'Late'
  return at ?? 'Not known'
}

/** "45 of them are behind. 3 have never loaded. The rest are up to date." */
export function tablesSummary({
  total,
  attention,
  never_loaded: never,
}: Pick<TablePage, 'total' | 'attention' | 'never_loaded'>) {
  if (!total) return 'Tables show up here once the lakehouse has some.'
  const parts = [
    attention ? `${number(attention)} of them ${are(attention)} behind.` : null,
    never
      ? `${number(never)}${attention ? '' : ' of them'} ${are(never, 'has', 'have')} never loaded.`
      : null,
  ].filter(Boolean)
  if (!parts.length) return 'All of them are up to date.'
  const rest = total - attention - never
  return rest ? `${parts.join(' ')} The rest are up to date.` : parts.join(' ')
}

/** "118 tables", "3 tables that match “orders”" */
export function matchedTitle(tables: TablePage, narrowed: boolean, q?: string) {
  if (!narrowed) return counted(tables.total, 'table')
  return q
    ? `${counted(tables.matched, 'table')} for “${q}”`
    : counted(tables.matched, 'table')
}
