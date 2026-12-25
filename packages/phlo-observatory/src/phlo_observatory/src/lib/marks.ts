/** Turns what phlo keeps about the past into marks and bars, with what each one says. */
import { clock, day, moment } from './time'
import { counted, number } from './words'
import type { ColumnBar, Mark, MarkTone, Tick } from '@/components/ui/marks'
import type { Activity, RunState } from './data/api/activity'
import type { Tone } from './data/types'
import type { HostServices } from './data/api/host'
import type { AssetKind, ListedTable } from './data/api/tables'

const tones: Record<Tone, MarkTone> = {
  ok: 'ok',
  bad: 'bad',
  warn: 'warn',
  info: 'now',
  branch: 'none',
  neutral: 'none',
}

/** The mark for how something stands or went. */
export const markOf = (tone: Tone) => tones[tone]

const loadTones: Record<RunState, MarkTone> = {
  worked: 'ok',
  failed: 'bad',
  running: 'now',
  waiting: 'now',
  cancelled: 'none',
}
const loadWords: Record<RunState, string> = {
  worked: 'worked',
  failed: 'failed',
  running: 'running now',
  waiting: 'waiting',
  cancelled: 'cancelled',
}
type Loads = ListedTable['loads']

export const loadMarks = (
  loads: Loads,
  zone: string,
  now: string,
): Array<Mark> =>
  loads.map((load) => ({
    tone: load.unusual ? 'warn' : loadTones[load.state],
    says: `${moment(load.at, zone, now)}: ${loadWords[load.state]}${unusualWords(load)}`,
  }))

/** What the bars of a table's loads show. Some tools do not say what they wrote. */
export const rowsTitle = (loads: Loads) =>
  loads.every(({ rows }) => rows === null) &&
  loads.some(({ rows_after }) => rows_after !== null)
    ? 'Rows after each load'
    : 'Rows each load wrote'

/** ", with 12 rows and not the usual 900 to 1,100" */
export function unusualWords({
  rows,
  rows_after,
  usual_rows: usual,
  unusual,
}: Loads[number]) {
  const had = rows ?? rows_after
  if (!unusual || !usual || had === null) return ''
  const range =
    usual.low === usual.high
      ? number(usual.low)
      : `${number(usual.low)} to ${number(usual.high)}`
  return `, with ${counted(had, 'row')} and not the usual ${range}`
}

/** How many of the newest loads failed one after the other. */
const failedLast = (loads: Loads) => {
  const over = loads.filter(({ state }) => ['worked', 'failed'].includes(state))
  const worked = over.findLastIndex(({ state }) => state === 'worked')
  return over.slice(worked + 1)
}

/** "15 worked, then 9 failed in a row since 06:12." */
export function loadsWords(
  loads: Loads,
  zone: string,
  now: string,
  kind: AssetKind = 'table',
) {
  if (!loads.length)
    return kind === 'file'
      ? 'It was not written in the last 7 days.'
      : 'No loads in the last 7 days.'
  const count = (state: RunState) =>
    loads.filter((load) => load.state === state).length
  const [worked, failed] = [count('worked'), count('failed')]
  if (loads.length === 1 && worked + failed)
    return worked ? 'It worked.' : 'It failed.'
  const row = failedLast(loads)
  const since = row[0] ? moment(row[0].at, zone, now) : ''
  if (!failed)
    return worked ? `All ${number(worked)} worked.` : 'None finished.'
  if (row.length > 1 && row.length === failed)
    return worked
      ? `${number(worked)} worked, then ${number(failed)} failed in a row since ${since}.`
      : `All ${number(failed)} failed, since ${since}.`
  return `${number(worked)} worked and ${number(failed)} failed${row.length ? `, the last one at ${since}` : ''}.`
}

type Buckets = Activity['buckets']
type Steps = { since: string; seconds: number }

const stepAt = ({ since, seconds }: Steps, index: number) =>
  Date.parse(since) + index * seconds * 1000

const stepWords = (steps: Steps, index: number, zone: string) => {
  const at = stepAt(steps, index)
  return steps.seconds < 86_400
    ? `${day(at, zone)}, ${clock(at, zone)}`
    : day(at, zone)
}

/** The hours or days in which something failed. The others stay empty. */
export const failureMarks = (
  buckets: Buckets,
  steps: Steps,
  zone: string,
): Array<Mark> =>
  buckets.map(({ failed }, index) => ({
    tone: failed ? 'bad' : 'none',
    says: `${stepWords(steps, index, zone)}: ${failed ? `${number(failed)} failed` : 'none failed'}`,
  }))

export const runBars = (
  buckets: Buckets,
  steps: Steps,
  zone: string,
): Array<ColumnBar> =>
  buckets.map(({ runs, failed }, index) => ({
    value: runs,
    bad: failed,
    says: `${stepWords(steps, index, zone)}: ${counted(runs, 'run')}${failed ? `, ${number(failed)} failed` : ''}`,
  }))

export const logBars = (
  buckets: ReadonlyArray<{ lines: number; errors: number; warnings: number }>,
  steps: Steps,
  zone: string,
): Array<ColumnBar> =>
  buckets.map(({ lines, errors, warnings }, index) => ({
    value: lines,
    bad: errors,
    says: [
      `${stepWords(steps, index, zone)}: ${counted(lines, 'line')}`,
      errors && counted(errors, 'error'),
      warnings && counted(warnings, 'warning'),
    ]
      .filter(Boolean)
      .join(', '),
  }))

/** Up to eight clock times under bars that stand for minutes, with the day when they span several. */
export function logTicks(count: number, steps: Steps, zone: string) {
  const long = steps.seconds * count > 86_400
  const every = Math.max(1, Math.ceil(count / (long ? 4 : 8)))
  return Array.from({ length: Math.ceil(count / every) }, (_, tick): Tick => {
    const at = stepAt(steps, tick * every)
    return {
      at: (tick * every) / count,
      label: long ? `${day(at, zone)}, ${clock(at, zone)}` : clock(at, zone),
    }
  })
}

/** Up to eight names under bars that stand for hours or days. */
export function stepTicks(count: number, steps: Steps, zone: string) {
  const every = Math.max(1, Math.ceil(count / 8))
  return Array.from({ length: Math.ceil(count / every) }, (_, tick): Tick => {
    const at = stepAt(steps, tick * every)
    return {
      at: (tick * every) / count,
      label:
        steps.seconds <= 3600
          ? clock(at, zone).slice(0, 2)
          : steps.seconds < 86_400 && tick % 2
            ? clock(at, zone)
            : day(at, zone),
    }
  })
}

/** The start and end of one bar, for a page that is narrowed to it. */
export const stepSpan = (steps: Steps, index: number) => ({
  start: new Date(stepAt(steps, index)).toISOString(),
  end: new Date(stepAt(steps, index + 1)).toISOString(),
})

type Point = HostServices['items'][number]['history'][number]
const slots = 48
const slotSeconds = 1800

/** A place for each half hour of the last day, empty where nobody looked. */
export function daySlots<T extends { at: string }>(
  history: Array<T>,
  now: string,
) {
  const last = Math.floor(Date.parse(now) / 1000 / slotSeconds)
  const at = new Map(
    history.map((point) => [
      Math.floor(Date.parse(point.at) / 1000 / slotSeconds),
      point,
    ]),
  )
  return Array.from(
    { length: slots },
    (_, index) => at.get(last - slots + 1 + index) ?? null,
  )
}

const worst = ['bad', 'warn', 'ok', 'off'] as const
const serviceWords = {
  bad: 'not working',
  warn: 'with problems',
  ok: 'working',
  off: 'not running',
}

/** One mark an hour: the worst of its two halves. */
export function serviceMarks(
  history: Array<Point>,
  zone: string,
  now: string,
): Array<Mark> {
  const halves = daySlots(history, now)
  return Array.from({ length: slots / 2 }, (_, hour) => {
    const two = halves
      .slice(2 * hour, 2 * hour + 2)
      .filter((half) => half !== null)
    const mark = worst.find((each) => two.some((half) => half.mark === each))
    const [first] = two
    return mark && first
      ? {
          tone: mark === 'off' ? 'none' : mark,
          says: `${clock(first.at, zone)}: ${serviceWords[mark]}`,
        }
      : { tone: 'none', says: 'Not looked at' }
  })
}

/** "Working all day", "Not working in 3 of the last 24 hours" */
export function serviceMarksWords(marks: Array<Mark>) {
  const hours = (tone: MarkTone) =>
    marks.filter((mark) => mark.tone === tone).length
  if (hours('bad'))
    return `Not working in ${counted(hours('bad'), 'hour')} of the last 24`
  if (hours('warn'))
    return `With problems in ${counted(hours('warn'), 'hour')} of the last 24`
  return hours('ok')
    ? `Working in the ${counted(hours('ok'), 'hour')} it was looked at`
    : 'Nothing is known of the last day'
}

/** The first, middle and last moment of the last day. */
export const dayTicks = (now: string, zone: string): Array<Tick> => [
  { at: 0, label: clock(Date.parse(now) - 86_400_000, zone) },
  { at: 0.5, label: clock(Date.parse(now) - 43_200_000, zone) },
  { at: 1, label: 'Now' },
]
