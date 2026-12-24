/** Says what an exported file is, where it goes and whether it got there. */
import { moment } from './time'
import { listed, tableName } from './words'
import type { Exported } from './data/api/assets'
import type { TableAbout } from './data/api/tables'
import type { Fact } from './table-facts'

const goesOut = ({ goes_to: places }: Exported) => places.length > 0

/** "daily_sales.csv", "orders.csv and lines.csv" */
export const fileNames = ({ files }: Exported) =>
  listed(files.map(({ path }) => path))

const sources = ({ made_from: made }: Exported) =>
  listed(
    made.map(({ relation, asset_id: asset }) =>
      relation ? relation : tableName(asset ?? ''),
    ),
  )

/** "daily_sales.csv, written from gold.daily_sales and sent to finance_folder." */
export function exportWords(exported: Exported) {
  const from = sources(exported)
  const to = listed(exported.goes_to.map(({ name }) => name))
  return `${fileNames(exported)}, written${from ? ` from ${from}` : ''} and ${to ? `sent to ${to}` : 'kept in the project'}.`
}

/** A place as people type it: a folder on this computer without the "file://" before it. */
export const placeWords = (location: string) =>
  location.replace(/^file:\/\/(?=\/)/, '')

/** Whether the last one got there, and when the next one goes. */
export function arrival(
  { table, stopped_by: stop, next_at: next }: TableAbout,
  exported: Exported,
  zone: string,
  now: string,
): Fact {
  const [did, again, doing] = goesOut(exported)
    ? ['Sent', 'goes again', 'sent']
    : ['Written', 'is written again', 'written']
  const at = table.updated_at ? moment(table.updated_at, zone, now) : null
  const last = at ? `${did} ${at}` : `It was never ${doing}`
  const then = next ? moment(next, zone, now) : null
  if (table.state === 'stopped')
    return stop?.retrying
      ? { tone: 'warn', words: `It’s being ${doing} again`, more: last }
      : { tone: 'bad', words: 'No, the last time failed', more: last }
  if (!at)
    return {
      tone: 'neutral',
      words: `It was never ${doing}`,
      more: then
        ? `The first one goes ${then}`
        : `Nothing has ${doing === 'sent' ? 'sent' : 'written'} it yet`,
    }
  if (exported.state === 'waiting')
    return {
      tone: 'warn',
      words: 'Waiting to go out',
      more: `Written ${at}. It goes out once the data of its run is published`,
    }
  if (exported.state === 'unknown')
    return {
      tone: 'neutral',
      words: 'Not known',
      more: `Written ${at}. phlo can’t tell whether it went out`,
    }
  // Right after a run, phlo can know that it worked before it knows where the file went.
  const known = exported.state === 'never' ? 'Written' : did
  return {
    tone: 'ok',
    words: `${known} ${at}`,
    more: then
      ? `It ${again} ${then}`
      : `No schedule ${doing === 'sent' ? 'sends' : 'writes'} it`,
  }
}
