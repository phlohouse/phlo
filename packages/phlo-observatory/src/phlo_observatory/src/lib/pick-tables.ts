/** The tables someone can read in a query, sorted into their domains. */
import { byDomain } from './domains'
import { inSql } from './table-facts'
import type { Readable } from './data/api/catalog'

export type PickTable = {
  /** "raw.orders", as it goes into SQL. */
  sql: string
  schema: string
  name: string
  /** What phlo calls it. Tables that phlo does not know have none. */
  asset: string | null
  domain: string | null
  description: string | null
  uses: number
}
export type PickGroup = { key: string; title: string; tables: Array<PickTable> }

/** Schemas that belong to the engine itself. */
const own = new Set(['information_schema', 'system', 'pg_catalog'])

const byName = (a: { name: string }, b: { name: string }) =>
  a.name.localeCompare(b.name)

/** What the query engine can read, with what phlo knows about it. */
export function pickTables({
  schemas,
  known: listed,
}: Pick<Readable, 'schemas' | 'known'>): Array<PickTable> {
  const known = new Map(
    listed.flatMap((table) =>
      table.relation ? [[table.relation.toLowerCase(), table]] : [],
    ),
  )
  return schemas
    .filter((schema) => !own.has(schema.name.toLowerCase()))
    .flatMap((schema) =>
      schema.tables.map((name) => {
        const table = known.get(`${schema.name}.${name}`.toLowerCase())
        return {
          sql: [schema.name, name].map(inSql).join('.'),
          schema: schema.name,
          name,
          asset: table?.asset_id ?? null,
          domain: table?.domain ?? null,
          description: table?.description ?? null,
          uses: table?.uses ?? 0,
        }
      }),
    )
    .sort(byName)
}

/** Domains first, then the schemas that hold what phlo does not know. */
export function groupTables(tables: Array<PickTable>): Array<PickGroup> {
  const groups = new Map<string, PickGroup>()
  for (const table of tables) {
    const key = table.domain
      ? `domain:${table.domain}`
      : `schema:${table.schema}`
    const group = groups.get(key) ?? {
      key,
      title: table.domain ? table.domain : table.schema,
      tables: [],
    }
    group.tables.push(table)
    groups.set(key, group)
  }
  return [...groups.values()].sort(
    (a, b) =>
      Number(a.key.startsWith('schema:')) -
        Number(b.key.startsWith('schema:')) || byDomain(a.title, b.title),
  )
}

/** The ones picked lately, or else the ones that are read the most. */
export function nearTables(tables: Array<PickTable>, picked: Array<string>) {
  const lately = picked.flatMap(
    (sql) => tables.find((table) => table.sql === sql) ?? [],
  )
  if (lately.length) return { title: 'Used lately', tables: lately.slice(0, 5) }
  return {
    title: 'Read the most',
    tables: tables
      .filter((table) => table.uses)
      .sort((a, b) => b.uses - a.uses)
      .slice(0, 5),
  }
}

export const firstRows = (table: Pick<PickTable, 'sql'>) =>
  `select *\nfrom ${table.sql}\nlimit 100`
