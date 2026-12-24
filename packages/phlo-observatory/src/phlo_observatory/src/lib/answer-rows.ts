/** Works out what there is to say about one row of an answer, from the rows that came with it. */
import { numericResultColumns, resultNumber } from './query-results'
import { cellText } from './table-facts'
import type { PickTable } from './pick-tables'
import type { QueryResult } from './data/api/query'

const identity = (value: unknown) => JSON.stringify(value ?? null)

/** How many different values a column has, and how many of its rows are empty. */
export function columnSpread({ rows }: QueryResult, name: string) {
  const values = rows.map((row) => row[name])
  const filled = values.filter((value) => value !== null && value !== undefined)
  return {
    different: new Set(filled.map(identity)).size,
    empty: values.length - filled.length,
  }
}

const isName = (name: string) => /(^|_)(id|key|no|number)$/i.test(name)

/** The numbers worth comparing. Those that only name something, such as an id, come last. */
export function amounts(result: QueryResult) {
  const names = numericResultColumns(result)
    .map(({ name }) => name)
    .filter((name) => columnSpread(result, name).different > 1)
  return [
    ...names.filter((name) => !isName(name)).toReversed(),
    ...names.filter(isName),
  ]
}

const places = 12

/** How the values of a number spread over the rows, and where one of them is. */
export function placeAmong(
  { rows, columns }: QueryResult,
  name: string,
  picked: number,
) {
  const column = columns.find((known) => known.name === name)
  const numbers = rows.flatMap((row) => resultNumber(column, row) ?? [])
  const from = Math.min(...numbers)
  const width = (Math.max(...numbers) - from) / places
  if (!numbers.length || !(width > 0)) return null
  const placeOf = (value: number) =>
    Math.min(places - 1, Math.floor((value - from) / width))
  const times = Array.from({ length: places }, () => 0)
  for (const value of numbers) times[placeOf(value)] += 1
  const own = resultNumber(column, rows[picked])
  return {
    times,
    at: own === null ? -1 : placeOf(own),
    edge: (place: number) => from + place * width,
  }
}

/** Other rows with the same value in a column: the one that says most, so with the fewest of them. */
export function alike(result: QueryResult, picked: number) {
  const row = result.rows[picked]
  if (!row) return null
  const found = result.columns.flatMap(({ name }) => {
    const value = row[name]
    if (value === null || value === undefined || value === '') return []
    const same = identity(value)
    const at = result.rows.flatMap((other, index) =>
      identity(other[name]) === same ? [index] : [],
    )
    return at.length > 1 && at.length < result.rows.length
      ? [{ name, value: cellText(value), at }]
      : []
  })
  return (
    found.toSorted(
      (a, b) =>
        Number(isName(b.name)) - Number(isName(a.name)) ||
        a.at.length - b.at.length,
    )[0] ?? null
  )
}

const readsFrom =
  /\b(?:from|join)\s+((?:"[^"]+"|[\w$]+)(?:\s*\.\s*(?:"[^"]+"|[\w$]+))*)/gi
const plain = (name: string) => name.replaceAll(/["\s]/g, '').toLowerCase()

/** The first table a query reads that phlo knows. */
export function tableOf(sql: string, tables: Array<PickTable>) {
  for (const [, name = ''] of sql.matchAll(readsFrom)) {
    const wanted = plain(name)
    const table = tables.find(({ sql: known }) => {
      const own = plain(known)
      return own === wanted || wanted.endsWith(`.${own}`)
    })
    if (table?.asset) return { ...table, asset: table.asset }
  }
  return null
}
