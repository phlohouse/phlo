/** Words for a load of many days, or other parts: how far it is and how long is left. */
import { span } from './time'
import { counted, number } from './words'
import type { Backfill, BackfillProgress } from './data/api/activity'

const day = /^\d{4}-\d{2}-\d{2}$/
const oneDay = 86_400_000

type Reach = Pick<BackfillProgress, 'first' | 'last' | 'total'>
type Part = 'day' | 'week' | 'month' | 'part'

/** What its parts are. Weeks and months are named by the day they begin on. */
export function partKind({ first, last, total }: Reach): Part {
  if (!first || !last || !day.test(first) || !day.test(last)) return 'part'
  const [from, to] = [new Date(first), new Date(last)]
  const months =
    (to.getUTCFullYear() - from.getUTCFullYear()) * 12 +
    to.getUTCMonth() -
    from.getUTCMonth()
  // Two of them are more likely days that someone chose.
  if (total < 3) return 'day'
  if (from.getUTCDate() === 1 && to.getUTCDate() === 1 && months === total - 1)
    return 'month'
  return to.getTime() - from.getTime() === (total - 1) * 7 * oneDay
    ? 'week'
    : 'day'
}

/** "725 days" */
export const partsWords = (load: Reach, count = load.total) =>
  counted(count, partKind(load))

/** "9 Nov 2025", or a part that is no day as it is called. */
export const partName = (part: string) =>
  day.test(part)
    ? new Date(part).toLocaleDateString('en-GB', {
        day: 'numeric',
        month: 'short',
        year: 'numeric',
        timeZone: 'UTC',
      })
    : part

/** "1 Jan 2025 to 26 Dec 2026" */
export const stretchWords = ({ first, last }: Reach) =>
  first && last ? `${partName(first)} to ${partName(last)}` : ''

/** Whether its parts are all the days from the first to the last. */
const isEachDay = ({ first, last, total }: Reach) =>
  !!first &&
  !!last &&
  new Date(last).getTime() - new Date(first).getTime() === (total - 1) * oneDay

/** Builds the days that a stopped load left out, or null when a command can't name them. */
export function restCommand({
  run,
  progress,
  parts,
  rest,
}: Pick<Backfill, 'run' | 'progress' | 'parts' | 'rest'>) {
  const left = parts.filter(({ state }) => state === 'cancelled')
  const [first, last] = [left.at(0), left.at(-1)]
  // It names a few of the tables when there are many.
  if (!first || !last || run.tables.length < run.table_count) return null
  if (!isEachDay(progress) || !run.tables.length) return null
  const tables = [...run.tables, ...rest.map(({ asset_id }) => asset_id)]
  return `phlo backfill --select "${tables.join(',')}" --start-date ${first.partition} --end-date ${last.partition}`
}

/** How much of it is over, from 0 to 1. */
export const shareDone = ({ worked, failed, total }: BackfillProgress) =>
  (worked + failed) / total

/** "43%". It is only 100% once nothing is left. */
export const percentDone = (load: BackfillProgress) =>
  `${Math.floor(100 * shareDone(load))}%`

/** "313 of 725 days, 2 failed" */
export const doneWords = (load: BackfillProgress) =>
  `${number(load.worked)} of ${partsWords(load)}${load.failed ? `, ${number(load.failed)} failed` : ''}`

/** Its mark while it is going. That some of it failed shows before it is over. */
export const goingMark = ({ failed }: BackfillProgress) =>
  failed ? ('warn' as const) : ('now' as const)

/** "about 8 min", or nothing while it is not known. */
export const leftWords = ({ left_seconds: left }: BackfillProgress) =>
  left === null
    ? ''
    : left < 45
      ? 'less than a minute'
      : left < 90
        ? 'about a minute'
        : `about ${span(left)}`
