/** Puts what phlo knows about a table made from files into words, and into questions. */
import { inSql } from './table-facts'
import { clock } from './time'
import { counted, listed, number, sentence, tableName } from './words'
import type {
  ColumnType,
  DateOrder,
  FileColumn,
  FileTable,
  RowProblem,
  SuggestedCheck,
  TableCheck,
} from './data/api/file-tables'

/** What people call one of a table's rows: "order" and "orders", or "row" and "rows". */
export function things(table: string) {
  const plural = /^[a-z]{2,}(?:[^aeiousx]|[aeo])s$/.test(table)
  if (!plural || ['news', 'series'].includes(table))
    return { one: 'row', many: 'rows' }
  const one = table.endsWith('ies')
    ? `${table.slice(0, -3)}y`
    : /(?:x|ch|sh|ss)es$/.test(table)
      ? table.slice(0, -2)
      : table.slice(0, -1)
  return { one, many: table }
}
export type Things = ReturnType<typeof things>

export const typeNames: Record<ColumnType, string> = {
  string: 'Text',
  integer: 'Whole number',
  number: 'Number',
  boolean: 'Yes or no',
  date: 'Date',
}

/** "orders_2026-12.csv" is about "orders". */
export function suggestedName(filename: string) {
  const plain = filename
    .replace(/\.(?:csv|xls[xm])$/i, '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/(?:_?\d+)+$/, '')
    .replace(/^[^a-z]+|_+$/g, '')
  return plain.slice(0, 63) || 'my_table'
}

export const nameProblem = (name: string) =>
  /^[a-z][a-z0-9_]{0,62}$/.test(name)
    ? null
    : 'Start with a letter. Use small letters, numbers and _ only.'

const dayFormat = (iso: string, options: Intl.DateTimeFormatOptions) =>
  new Intl.DateTimeFormat('en-GB', { timeZone: 'UTC', ...options }).format(
    new Date(`${iso.slice(0, 10)}T00:00:00Z`),
  )

/** 2 Dec 2026, or the text itself when it is no date. */
export const dateWords = (value: string) =>
  /^\d{4}-\d{2}-\d{2}/.test(value) && !Number.isNaN(Date.parse(value))
    ? dayFormat(value, { day: 'numeric', month: 'short', year: 'numeric' })
    : value

/** 3 December */
export const dayAndMonth = (iso: string) =>
  dayFormat(iso, { day: 'numeric', month: 'long' })

/** How a date in a file reads once it is known which number comes first. */
export function readDate(text: string, order: DateOrder) {
  const parts = /^(\d{1,2})\/(\d{1,2})\/(\d{4})$/.exec(text)
  if (!parts) return dateWords(text)
  const [first = '', second = '', year = ''] = parts.slice(1)
  const [date, month] =
    order === 'month_first' ? [second, first] : [first, second]
  return dateWords(`${year}-${month.padStart(2, '0')}-${date.padStart(2, '0')}`)
}

const orList = (values: Array<string>) =>
  values.length > 1
    ? `${values.slice(0, -1).join(', ')} or ${values.at(-1)}`
    : (values[0] ?? '')

const aOrAn = (word: string) => (/^[aeiou]/i.test(word) ? 'an' : 'a')

/** "every order has a country": a check that its rows pass, to give as an example. */
export function exampleCheck(file: FileTable) {
  const check =
    file.suggested.find(({ rule }) => rule === 'required') ??
    file.suggested.at(0)
  if (!check) return null
  const words = checkWords(check, things(file.table))
  return words.charAt(0).toLowerCase() + words.slice(1)
}

const hour = 3_600_000

/** Whether `at` can be the first time from `now` on that a schedule runs, as far as phlo offers them. */
export function isNextRun(cron: string, at: string, now: string, zone: string) {
  const [minute, hours, , , days] = cron.split(' ')
  // Every hour or more often.
  if (!/^\d+$/.test(hours)) return Date.parse(at) - Date.parse(now) <= hour
  const [first, last = first] = days.split('-').map(Number)
  const day = new Date(at).toLocaleDateString('en-GB', {
    weekday: 'long',
    timeZone: zone,
  })
  const weekday = weekdays.indexOf(day)
  return (
    clock(at, zone) ===
      `${hours.padStart(2, '0')}:${minute.padStart(2, '0')}` &&
    (days === '*' || (weekday >= first && weekday <= last))
  )
}
const weekdays = [
  'Sunday',
  'Monday',
  'Tuesday',
  'Wednesday',
  'Thursday',
  'Friday',
  'Saturday',
]

export const checkKey = (check: Pick<TableCheck, 'column' | 'rule'>) =>
  `${check.column}:${check.rule}`

/** "Every order has a country" */
export function checkWords(
  { column, rule, value }: TableCheck,
  { one }: Things,
) {
  switch (rule) {
    case 'required':
      return `Every ${one} has ${aOrAn(column)} ${column}`
    case 'unique':
      return `No ${column} appears twice`
    case 'minimum':
      return `The ${column} is never below ${number(Number(value))}`
    case 'maximum':
      return `The ${column} is never above ${number(Number(value))}`
    case 'one_of':
      return `The ${column} is ${orList(Array.isArray(value) ? value : [])}`
  }
}

/** What was seen in the rows that makes a suggestion a good one. */
export function checkEvidence(
  check: SuggestedCheck,
  rows: number,
  { many }: Things,
) {
  const seen = number(check.seen ?? 0)
  switch (check.rule) {
    case 'required':
      return `All ${number(rows)} do.`
    case 'unique':
      return `${number(rows)} ${many}, and ${seen} different values.`
    case 'minimum':
      return `The lowest is ${seen}.`
    case 'maximum':
      return `The highest is ${seen}. Useful for catching typing mistakes.`
    case 'one_of':
      return 'You’d hear the first time there is another one.'
  }
}

const ruleSaid = ({ rule, column, message }: RowProblem) =>
  rule === 'required'
    ? `has no ${column}`
    : `has a problem: ${message.replace(/\.$/, '')}`

/** What to tell the person who made the file, with every row that is known to be wrong. */
export function problemMessage(file: FileTable) {
  const { problems } = file
  const [first] = problems
  if (!first) return ''
  if (first.row === null)
    return `There is a problem with ${first.file}: ${first.message}`
  const [idName] = Object.keys(first.values)
  const which = ({ values, column }: RowProblem) =>
    idName && idName !== column && values[idName]
      ? ` (${idName} ${values[idName]})`
      : ''
  if (problems.length === 1)
    return `Row ${first.row} of ${first.file}${which(first)} ${ruleSaid(first)}. Could you correct it and send the file again?`
  const more = file.problem_count - problems.length
  return [
    'Could you correct these and send the file again?',
    ...problems.map(
      (problem) =>
        `${problem.file}, row ${problem.row}${which(problem)} ${ruleSaid(problem)}.`,
    ),
    ...(more > 0 ? [`And ${number(more)} more.`] : []),
  ].join('\n')
}

/** "one has no country", "3 have something wrong" */
export function problemSummary(file: FileTable) {
  const [first] = file.problems
  if (!first) return 'something in the files is wrong'
  if (first.row === null)
    return first.message.replace(/\.$/, '').replace(/^The/, 'the')
  const same = file.problems.every(
    (item) => item.column === first.column && item.rule === first.rule,
  )
  const count = file.bad_row_count === 1 ? 'one' : number(file.bad_row_count)
  const has = file.bad_row_count === 1 ? 'has' : 'have'
  if (same && first.rule === 'required')
    return `${count} ${has} no ${first.column}`
  if (file.problem_count === 1) return first.message.replace(/\.$/, '')
  return `${count} ${has} something wrong`
}

/** The rows with something wrong, each once, with every column that is wrong. */
export function badRows(problems: Array<RowProblem>) {
  const rows = new Map<
    string,
    {
      file: string
      row: number
      values: Record<string, string>
      wrong: Record<string, string>
    }
  >()
  for (const { file, row, column, message, values } of problems) {
    if (row === null || column === null) continue
    const key = `${file}:${row}`
    const known = rows.get(key) ?? { file, row, values, wrong: {} }
    known.wrong[column] = message
    rows.set(key, known)
  }
  return [...rows.values()]
}

export const schedules = [
  { value: '0 7 * * *', label: 'Every morning at 07:00' },
  { value: '0 7 * * 1-5', label: 'Every weekday at 07:00' },
  { value: '0 7 * * 1', label: 'Every Monday at 07:00' },
  { value: '0 * * * *', label: 'Every hour' },
  { value: '*/15 * * * *', label: 'Every 15 minutes' },
]

export const scheduleWords = (cron: string) =>
  schedules.find((schedule) => schedule.value === cron)?.label ??
  `At ${cron} (as a cron schedule)`

const usualWaits = [24, 48, 24 * 7, 24 * 31]

/** The waits to choose from, with the one it has now. */
export const waits = (now: number | null) =>
  now === null || usualWaits.includes(now)
    ? usualWaits
    : [...usualWaits, now].sort((a, b) => a - b)

export const waitWords = (hours: number) =>
  ({ 24: 'A day', 48: '2 days', 168: 'A week', 744: 'A month' })[hours] ??
  (hours % 24 ? `${hours} hours` : `${hours / 24} days`)

type Row = Record<string, unknown>
export type Question = {
  id: string
  ask: string
  sql: string
  /** The name of the column that says which, and of the one that says how much. */
  name: string | null
  value: string
  says: (rows: Array<Row>) => { title: string; more: string }
}

const amount = (value: unknown) => Number(value ?? 0)
const exact = (value: unknown) =>
  amount(value).toLocaleString('en-GB', { maximumFractionDigits: 2 })
const shown = (value: unknown) => dateWords(String(value ?? 'Empty'))

const isKind = (column: FileColumn, rows: number) =>
  column.type === 'string' &&
  column.different !== null &&
  column.different >= 2 &&
  column.different <= 12 &&
  column.different * 5 <= rows

const isAmount = (column: FileColumn, rows: number) =>
  ['integer', 'number'].includes(column.type) &&
  !/(?:^|_)(?:id|key|code|number|year|month|day|zip|postcode)$/.test(
    column.name,
  ) &&
  (column.different ?? 0) > 1 &&
  (column.type === 'number' || column.different !== rows)

function leader(name: string, value: string, unit: string) {
  return (rows: Array<Row>) => {
    const [first, second] = rows
    if (!first) return { title: 'There is nothing to count yet', more: '' }
    const gap = second ? amount(first[value]) - amount(second[value]) : 0
    return {
      title: second
        ? `${shown(first[name])}, ${gap ? 'ahead of' : 'level with'} ${shown(second[name])}`
        : shown(first[name]),
      more: second
        ? `${exact(first[value])}${unit}. ${shown(second[name])} ${gap ? `is ${exact(gap)} behind` : 'has the same'}.`
        : `${exact(first[value])}${unit}.`,
    }
  }
}

/** How a date is cut up so that the answer has a few dozen lines at the most. */
function period({ name, lowest, highest }: FileColumn) {
  const days =
    (Date.parse(highest ?? '') - Date.parse(lowest ?? '')) / 86_400_000
  if (!(days > 45)) return { word: 'day', sql: inSql(name) }
  const word = days > 1500 ? 'year' : 'month'
  return { word, sql: `date_trunc('${word}', ${inSql(name)})` }
}

/** Questions that make sense for the columns there are, the most telling first. */
export function questionsFor(file: FileTable, relation: string) {
  const { many, one } = things(file.table)
  const from = `from ${inSql(relation)}`
  const kind = file.columns.find((column) => isKind(column, file.row_count))
  const value = file.columns.find((column) => isAmount(column, file.row_count))
  const date = file.columns.find((column) => column.type === 'date')
  const who = file.columns.find(
    (column) =>
      column.type === 'string' &&
      column.name !== kind?.name &&
      (column.different ?? 0) > 12 &&
      (column.different ?? 0) < file.row_count,
  )
  const found: Array<Question> = []
  if (kind && value) {
    const total = `total_${value.name}`
    found.push({
      id: 'most',
      ask: `Which ${kind.name} has the highest total ${value.name}?`,
      sql: `select ${inSql(kind.name)},\n  sum(${inSql(value.name)}) as ${inSql(total)}\n${from}\ngroup by ${inSql(kind.name)}\norder by ${inSql(total)} desc`,
      name: kind.name,
      value: total,
      says: leader(kind.name, total, ` in total`),
    })
  }
  if (date) {
    const { word, sql } = period(date)
    const by = word === 'day' ? 'each day' : `each ${word}`
    found.push({
      id: 'when',
      ask: `How many ${many} are there ${by}?`,
      sql: `select ${word === 'day' ? sql : `${sql} as first_day`},\n  count(*) as ${inSql(many)}\n${from}\nwhere ${inSql(date.name)} is not null\ngroup by ${sql}\norder by 1`,
      name: word === 'day' ? date.name : 'first_day',
      value: many,
      says: (rows) => {
        const best = [...rows].sort((a, b) => amount(b[many]) - amount(a[many]))
        const [top] = best
        if (!top)
          return { title: `There are no ${many} with a date yet`, more: '' }
        const key = word === 'day' ? date.name : 'first_day'
        const sum = rows.reduce((total, row) => total + amount(row[many]), 0)
        return {
          title: `About ${exact(Math.round(sum / rows.length))} a ${word}`,
          more: `The busiest was ${word === 'day' ? shown(top[key]) : `the ${word} from ${shown(top[key])}`}, with ${exact(top[many])}.`,
        }
      },
    })
  }
  if (value)
    found.push({
      id: 'typical',
      ask: `What is a typical ${value.name}?`,
      sql: `select min(${inSql(value.name)}) as lowest,\n  avg(${inSql(value.name)}) as average,\n  max(${inSql(value.name)}) as highest\n${from}`,
      name: null,
      value: 'average',
      says: ([row]) => ({
        title: row ? `${exact(row.average)} on average` : 'Nothing yet',
        more: row
          ? `The lowest is ${exact(row.lowest)} and the highest ${exact(row.highest)}.`
          : '',
      }),
    })
  if (kind && !value)
    found.push({
      id: 'count',
      ask: `How many ${many} are there for each ${kind.name}?`,
      sql: countBy(kind.name, many, from),
      name: kind.name,
      value: many,
      says: leader(kind.name, many, ` ${many}`),
    })
  if (who)
    found.push({
      id: 'who',
      ask: `Which ${who.name} has the most ${many}?`,
      sql: `${countBy(who.name, many, from)}\nlimit 10`,
      name: who.name,
      value: many,
      says: leader(who.name, many, ` ${many}`),
    })
  if (!found.length)
    found.push({
      id: 'all',
      ask: `How many ${many} are there?`,
      sql: `select count(*) as ${inSql(many)}\n${from}`,
      name: null,
      value: many,
      says: ([row]) => ({
        title: counted(amount(row?.[many]), one, many),
        more: `In ${tableName(file.asset_id)}.`,
      }),
    })
  return found
}

const countBy = (column: string, many: string, from: string) =>
  `select ${inSql(column)},\n  count(*) as ${inSql(many)}\n${from}\ngroup by ${inSql(column)}\norder by ${inSql(many)} desc`

/** "Orders in each country", for the page that shows a table for the first time. */
export function countByKind(file: FileTable, relation: string) {
  const { many } = things(file.table)
  const kind = file.columns.find((column) => isKind(column, file.row_count))
  if (!kind) return null
  return {
    title: `${sentence(many)} for each ${kind.name}`,
    name: kind.name,
    value: many,
    sql: countBy(kind.name, many, `from ${inSql(relation)}`),
  }
}

/** "200 orders, from 1 Dec 2026 to 12 Dec 2026.", or how the files differ from the table. */
export function fileTableSummary(file: FileTable, rows: number | null) {
  const { one, many } = things(file.table)
  if (rows !== null && rows !== file.row_count)
    return `${counted(rows, one, many)}. Its files have ${number(file.row_count)} now, so load it to bring it up to date.`
  const date = file.columns.find((column) => column.type === 'date')
  const all = counted(file.row_count, one, many)
  return date?.lowest && date.highest
    ? `${all}, from ${dateWords(date.lowest)} to ${dateWords(date.highest)}.`
    : `${all} in ${counted(file.columns.length, 'column')}.`
}

/** "orders.csv", "orders.csv, more.csv and 3 others" */
export const fromFiles = (file: FileTable) =>
  listed(file.files.map((item) => item.name)) || 'No files yet'
