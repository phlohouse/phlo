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

const sent = { did: 'Sent', doing: 'sent', does: 'sends', again: 'goes again' }
const written = {
  did: 'Written',
  doing: 'written',
  does: 'writes',
  again: 'is written again',
}

/** What the last one that was written came to. */
function outcome(
  exported: Exported,
  at: string,
  next: string | null,
  { did, does, again }: typeof sent,
): Fact {
  const { state } = exported
  const missed = exported.goes_to.filter(({ location }) => !location)
  if (state === 'failed')
    return {
      tone: 'bad',
      words: 'No, sending it failed',
      more: `Written ${at}, and its data is published`,
    }
  if (state === 'written' && goesOut(exported))
    return {
      tone: 'warn',
      words:
        missed.length < exported.goes_to.length
          ? 'Not everywhere yet'
          : 'Not sent yet',
      more: `Written ${at}, and not sent to ${listed(missed.map(({ name }) => name))}. ${next ? `It ${again} ${next}` : `No schedule ${does} it`}`,
    }
  if (state === 'waiting')
    return {
      tone: 'warn',
      words: 'Waiting to go out',
      more: `Written ${at}. It goes out once the data of its run is published`,
    }
  if (state === 'unknown')
    return {
      tone: 'neutral',
      words: 'Not known',
      more: `Written ${at}. phlo can’t tell whether it went out`,
    }
  return {
    tone: 'ok',
    // Right after a run, phlo can know that it worked before it knows where the file went.
    words: `${state === 'never' ? 'Written' : did} ${at}`,
    more: next ? `It ${again} ${next}` : `No schedule ${does} it`,
  }
}

/** Whether the last one got there, and when the next one goes. */
export function arrival(
  { table, stopped_by: stop, next_at }: TableAbout,
  exported: Exported,
  zone: string,
  now: string,
): Fact {
  const words = goesOut(exported) ? sent : written
  const never = `It was never ${words.doing}`
  const at = table.updated_at ? moment(table.updated_at, zone, now) : null
  const next = next_at ? moment(next_at, zone, now) : null
  if (table.state === 'off')
    return {
      tone: 'neutral',
      words: 'It’s turned off',
      more: at ? `${words.did} ${at}` : never,
    }
  if (table.state === 'stopped') {
    const more = at ? `${words.did} ${at}` : never
    return stop?.retrying
      ? { tone: 'warn', words: `It’s being ${words.doing} again`, more }
      : { tone: 'bad', words: 'No, the last time failed', more }
  }
  if (at) return outcome(exported, at, next, words)
  return {
    tone: 'neutral',
    words: never,
    more: next
      ? `The first one goes ${next}`
      : `Nothing has ${words.doing} it yet`,
  }
}
