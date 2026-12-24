/** Says how tables are doing, in the same words everywhere. */
import { moment } from './time'
import type { ListedTable } from './data/api/tables'

/** "20:07", with what is wrong when something is. */
export function updatedWords(
  table: Pick<ListedTable, 'kind' | 'state' | 'updated_at'>,
  zone: string,
  now: string,
) {
  const at = table.updated_at ? moment(table.updated_at, zone, now) : null
  if (table.state === 'never_loaded')
    return table.kind === 'file' ? 'Never written' : 'Never loaded'
  if (table.state === 'stopped') return at ? `${at}, failed` : 'Failed'
  if (table.state === 'late') return at ? `${at}, late` : 'Late'
  return at ?? 'Not known'
}
