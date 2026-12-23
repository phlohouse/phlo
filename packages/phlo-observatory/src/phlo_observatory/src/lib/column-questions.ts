/** Questions about one column of a table, and how the answers are worded. */
import { dateWords } from './file-tables'
import { inSql, isNumber, typeWords } from './table-facts'

const most = 8
const places = 16
const days = 24

/** The name of a column in a query, also when it has a dot in it. */
const quoted = (name: string) =>
  inSql(name.replaceAll('.', '\u0000')).replaceAll('\u0000', '.')

const isDated = (type: string | null) =>
  ['Date', 'Date and time'].includes(typeWords(type))

/** What to ask about any column. Lists and nested values can only be counted. */
export function columnQuestions(
  table: string,
  name: string,
  type: string | null,
) {
  const column = quoted(name)
  const kind = typeWords(type)
  const plain = !['List', 'Several values', 'Not known'].includes(kind)
  const ordered = isNumber(type) || kind.startsWith('Date')
  const facts = [
    'count(*) as all_rows',
    `count(${column}) as filled`,
    ...(plain ? [`count(distinct ${column}) as different`] : []),
    ...(ordered
      ? [`min(${column}) as smallest`, `max(${column}) as largest`]
      : []),
    ...(isNumber(type) ? [`avg(cast(${column} as double)) as average`] : []),
  ]
  return {
    facts: `select ${facts.join(', ')}\nfrom ${table}`,
    values:
      plain && !ordered
        ? `select ${column} as value, count(*) as times\nfrom ${table}\ngroup by 1\norder by 2 desc, 1\nlimit ${most}`
        : null,
  }
}

/** How many rows are in each of a few equal stretches from the smallest to the largest. */
export function spread(
  table: string,
  name: string,
  smallest: number,
  largest: number,
) {
  const width = (largest - smallest) / places
  if (!(width > 0) || !Number.isFinite(width)) return null
  const column = quoted(name)
  const place = `cast(floor((cast(${column} as double) - (${smallest})) / ${width}) as integer)`
  return {
    from: smallest,
    width,
    places,
    sql: `select least(${place}, ${places - 1}) as place, count(*) as times\nfrom ${table}\nwhere ${column} is not null\ngroup by 1\norder by 1`,
  }
}

/** The column that says which day a row belongs to: itself, or the first date there is. */
export const dayOf = (
  columns: ReadonlyArray<{ name: string; type: string | null }>,
  about: { name: string; type: string | null },
) =>
  isDated(about.type)
    ? about.name
    : columns.find(
        (column) => isDated(column.type) && !column.name.startsWith('_'),
      )?.name

/** The average of a number for each of the last days, or how many rows each has. */
export function averageByDay(table: string, day: string, name: string | null) {
  const value = name ? `avg(cast(${quoted(name)} as double))` : 'count(*)'
  return `select cast(${quoted(day)} as date) as day, ${value} as value\nfrom ${table}\nwhere ${quoted(day)} is not null\ngroup by 1\norder by 1 desc\nlimit ${days}`
}

/** A value from an answer, for people. */
export const shown = (value: unknown) =>
  value === null || value === undefined
    ? 'None'
    : typeof value === 'number' || !Number.isNaN(Number(value))
      ? Number(value).toLocaleString('en-GB', { maximumFractionDigits: 2 })
      : dateWords(String(value))
