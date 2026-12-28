/** Says how tables are doing, in the same words everywhere. */
import { moment } from './time'
import type { DroppedTable } from './data/api/dropped-tables'
import type { ListedTable } from './data/api/tables'

/** "20:07", with what is wrong when something is. */
export function updatedWords(
  table: Pick<ListedTable, 'kind' | 'state' | 'updated_at'>,
  zone: string,
  now: string,
) {
  const at = table.updated_at ? moment(table.updated_at, zone, now) : null
  if (table.state === 'off') return 'Turned off'
  if (table.state === 'never_loaded')
    return table.kind === 'file' ? 'Never written' : 'Never loaded'
  if (table.state === 'stopped') return at ? `${at}, failed` : 'Failed'
  if (table.state === 'late') return at ? `${at}, late` : 'Late'
  return at ?? 'Not known'
}

/** The drop that took each table away, by the name that the table had. */
export type Dropped = ReadonlyMap<string, DroppedTable>

/** Leaves out the names that a new table has taken since. */
export const droppedByName = (items: ReadonlyArray<DroppedTable>): Dropped =>
  new Map(
    items
      .filter((item) => !item.name_taken)
      .map((item) => [item.table.toLowerCase(), item]),
  )

export const dropOf = (
  dropped: Dropped,
  { relation }: Pick<ListedTable, 'relation'>,
) => (relation ? dropped.get(relation.toLowerCase()) : undefined)
