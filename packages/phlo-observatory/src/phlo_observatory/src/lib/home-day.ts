/** Works out what Home says about the last day: the metrics, and how much each load brought. */
import { day } from './time'
import { number } from './words'
import type { SemanticByDay } from './data/api/semantic'
import type { ListedTable } from './data/api/tables'

type DailyMetric = SemanticByDay['metrics'][number]

/** "14 Mar", with the year when it is not this one. The day is a date, so it has no time zone. */
export const dayWords = (at: string, today: string) =>
  at.slice(0, 4) === today.slice(0, 4)
    ? day(at, 'UTC')
    : `${day(at, 'UTC')} ${at.slice(0, 4)}`

/** How to write a metric's numbers, the same for each of its days. */
export function metricWords({ days }: Pick<DailyMetric, 'days'>) {
  const known = days.flatMap(({ value }) => (value === null ? [] : [value]))
  const most = Math.max(...known.map(Math.abs), 0)
  const whole = known.every(Number.isInteger)
  const digits = whole || most >= 10_000 ? 0 : most < 1 ? 3 : 2
  return (value: number) =>
    value.toLocaleString('en-GB', {
      minimumFractionDigits: digits === 2 ? 2 : 0,
      maximumFractionDigits: digits,
    })
}

/** "Down 37% on the day before". Nothing when there is no such day, or this one is not over. */
export function changeWords(days: DailyMetric['days'], today: string) {
  const [before, last] = days.slice(-2)
  if (last?.day === today) return 'So far today'
  if (!before?.value || !last || last.value === null) return ''
  const by = Math.round(
    (100 * (last.value - before.value)) / Math.abs(before.value),
  )
  return by
    ? `${by > 0 ? 'Up' : 'Down'} ${number(Math.abs(by))}% on the day before`
    : 'About the same as the day before'
}

/** "customers__city" is called city. */
export const dimensionName = (dimension: string, label: string | null) =>
  label ?? (dimension.split('__').at(-1) ?? dimension).replaceAll('_', ' ')

/** 212, 3,486, 131k */
export const about = (value: number) =>
  value < 10_000
    ? number(value)
    : value
        .toLocaleString('en-GB', {
          notation: 'compact',
          maximumFractionDigits: 0,
        })
        .replace('K', 'k')

// Fewer loads than this do not say what is usual.
const enough = 3

/** The rows of a table's newest load, beside what the loads before it had. */
export function rowsLoaded({ loads }: Pick<ListedTable, 'loads'>) {
  const known = loads.flatMap(({ state, rows }) =>
    state === 'worked' && rows !== null ? [rows] : [],
  )
  const last = known.at(-1)
  // An older number would pass for the newest load's.
  if (last === undefined || loads.at(-1)?.rows === null) return null
  const before = known.slice(0, -1)
  if (before.length < enough) return { last, usual: null, odd: false }
  const usual = { low: Math.min(...before), high: Math.max(...before) }
  return {
    last,
    usual,
    odd: last < usual.low * 0.5 || last > usual.high * 1.5,
  }
}

export function usualWords({
  last,
  usual,
}: {
  last: number
  usual: { low: number; high: number } | null
}) {
  if (!usual) return ''
  if (usual.low === usual.high)
    return last === usual.low ? ', as always' : `, usually ${about(usual.low)}`
  return `, usually ${about(usual.low)} to ${about(usual.high)}`
}

/** What was loaded last, with what is not as usual before the rest. */
export function loadedLately(
  tables: Array<ListedTable>,
  teams: Array<string> | null,
) {
  const ours = tables.filter(({ team }) => !teams || teams.includes(team))
  const odd = ours.filter((table) => rowsLoaded(table)?.odd)
  return {
    odd: odd.length,
    tables: [...odd, ...ours.filter((table) => !odd.includes(table))],
  }
}
