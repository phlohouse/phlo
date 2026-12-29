/** Finds tables among hundreds, keeps people's lists of them, and reads the map around one. */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import { runStateSchema } from './activity'
import {
  PhloApiError,
  environmentSchema,
  optionalRead,
  phloApi,
  query,
} from './client'

const count = z.number().int().nonnegative()
export const layerNameSchema = z.enum(['bronze', 'silver', 'gold'])
const layerSchema = layerNameSchema.nullable()
const tableStateSchema = z.enum([
  /** Someone turned it off: nothing loads it. */
  'off',
  'stopped',
  'late',
  'never_loaded',
  'up_to_date',
])

export const tablesPageSize = 100
export const tableSortSchema = z.enum(['used', 'name', 'updated'])
export const tableStandingSchema = z.enum([
  'attention',
  'ready',
  'never_loaded',
  'off',
])

/** A table in the lakehouse, or a file that is sent out of it. */
const assetKindSchema = z.enum(['table', 'file'])
export type AssetKind = z.infer<typeof assetKindSchema>

/** Where it is written when a table is late. */
export const limitPlaceSchema = z.enum([
  'descriptions',
  'incident_policy',
  'code',
  'settings',
])

const listedTableSchema = z.object({
  asset_id: z.string(),
  kind: assetKindSchema,
  relation: z.string().nullable(),
  /** "No domain" when it is in none. */
  domain: z.string(),
  owner: z.string().nullable(),
  description: z.string().nullable(),
  layer: layerSchema,
  state: tableStateSchema,
  updated_at: z.string().nullable(),
  late_after_seconds: z.number().positive().nullable(),
  late_after_from: limitPlaceSchema.nullable(),
  uses: count,
  column: z.string().nullable(),
  /** The latest tries at loading it, oldest first. */
  loads: z.array(
    z.object({
      run_id: z.string(),
      state: runStateSchema,
      at: z.string(),
      rows: count.nullable(),
      /** All the rows the table had after it, where only those are known. */
      rows_after: count.nullable(),
      /** Null while phlo is still learning what is usual. */
      usual_rows: z.object({ low: count, high: count }).nullable(),
      unusual: z.boolean(),
      checks_passed: count,
      checks_failed: count,
    }),
  ),
})

export const tablePageSchema = z.object({
  env: environmentSchema,
  observed_at: z.string(),
  total: count,
  attention: count,
  never_loaded: count,
  /** Tables and exported files that are turned off. */
  off: count,
  /** Exported files, which none of the other numbers count. */
  files: count,
  domains: z.array(
    z.object({
      domain: z.string(),
      tables: count,
      attention: count,
      /** Those that were asked for, whichever domain was asked for. */
      matched: count,
    }),
  ),
  layers: z.array(z.object({ layer: layerNameSchema, tables: count })),
  matched: count,
  offset: count,
  items: z.array(listedTableSchema),
  columns_searched: z.boolean(),
  did_you_mean: z.string().nullable(),
})

const tableListSchema = z.object({
  id: z.string(),
  name: z.string(),
  tables: z.array(z.string()),
})
const tableListsSchema = z.object({
  env: environmentSchema,
  items: z.array(tableListSchema),
})

const mapTableSchema = z.object({
  asset_id: z.string(),
  kind: assetKindSchema,
  inside: z.boolean(),
  domain: z.string(),
  description: z.string().nullable(),
  layer: layerSchema,
  state: tableStateSchema.nullable(),
  updated_at: z.string().nullable(),
  uses: count,
})
const mapGroupSchema = z.object({
  id: z.string(),
  kind: z.enum(['more', 'domain', 'domains', 'files', 'reports']),
  domain: z.string().nullable(),
  count,
  names: z.array(z.string()),
})
const mapColumnSchema = z.object({
  tables: z.array(mapTableSchema),
  groups: z.array(mapGroupSchema),
})
export const tableMapSchema = z.object({
  env: environmentSchema,
  observed_at: z.string(),
  total: count,
  centre: mapTableSchema,
  built_from: z.array(mapColumnSchema),
  more_back: z.boolean(),
  direct: mapColumnSchema,
  further: mapColumnSchema,
  edges: z.array(z.object({ source: z.string(), target: z.string() })),
  depends: count,
  /** How many exported files are made from the centre. */
  files: count,
  domains: z.array(z.string()),
  first_to_notice: mapTableSchema.nullable(),
})

const tableAboutSchema = z.object({
  env: environmentSchema,
  observed_at: z.string(),
  table: listedTableSchema,
  stopped_by: z
    .object({
      reason_id: z.string(),
      title: z.string(),
      run_id: z.string(),
      retrying: z.boolean(),
    })
    .nullable(),
  runs: z.array(
    z.object({
      run_id: z.string(),
      job_id: z.string(),
      state: runStateSchema,
      at: z.string(),
      duration_seconds: z.number().nullable(),
      partition: z.string().nullable(),
      reason_id: z.string().nullable(),
      reason: z.string().nullable(),
    }),
  ),
  next_at: z.string().nullable(),
})
export type TableAbout = z.infer<typeof tableAboutSchema>
export type ListedTable = z.infer<typeof listedTableSchema>
export type TablePage = z.infer<typeof tablePageSchema>
export type TableList = z.infer<typeof tableListSchema>
export type TableMap = z.infer<typeof tableMapSchema>
export type MapTable = z.infer<typeof mapTableSchema>
export type MapGroup = z.infer<typeof mapGroupSchema>

const tablesFilter = z.object({
  env: environmentSchema,
  q: z.string().max(200).optional(),
  /** Without it, both tables and exported files are found. */
  kind: assetKindSchema.optional(),
  domain: z.string().optional(),
  state: tableStandingSchema.optional(),
  layer: layerNameSchema.optional(),
  list: z.string().optional(),
  sort: tableSortSchema.optional(),
  offset: count.optional(),
  limit: z.number().int().positive().max(1000).optional(),
})

const readTables = (filter: z.infer<typeof tablesFilter>) =>
  phloApi(`api/v1/tables?${query(filter)}`, tablePageSchema, {
    env: filter.env,
    timeoutMs: 30_000,
  })

const readLists = async (env: string) => {
  const lists = await optionalRead(
    phloApi(`api/v1/table-lists?${query({ env })}`, tableListsSchema, { env }),
  )
  // Lists are kept in a database that can be down. The tables are shown without them.
  return lists.state === 'available' ? lists.data.items : null
}

export const readTableAbout = (env: string, table: string) =>
  phloApi(`api/v1/tables/about?${query({ env, table })}`, tableAboutSchema, {
    env,
    timeoutMs: 30_000,
  })

/** How one table is doing, and its latest runs. */
export const getTableAbout = createServerFn({ method: 'GET' })
  .validator(z.object({ env: environmentSchema, table: z.string().min(1) }))
  .handler(({ data: { env, table } }) => readTableAbout(env, table))

const tableMapRequest = z.object({
  env: environmentSchema,
  table: z.string().max(512).optional(),
  back: z.number().int().min(1).max(10).optional(),
})

export const readTableMap = (request: z.infer<typeof tableMapRequest>) =>
  phloApi(`api/v1/tables/map?${query(request)}`, tableMapSchema, {
    env: request.env,
    timeoutMs: 30_000,
  })

/** Every table there is, for choosing from, and every exported file as well when asked to. */
export async function readAllTables(
  env: string,
  sort: 'name' | 'used' = 'name',
  kind: AssetKind | null = 'table',
) {
  const limit = 1000
  const found: Array<ListedTable> = []
  for (;;) {
    const page = await readTables({
      env,
      sort,
      kind: kind ?? undefined,
      limit,
      offset: found.length,
    })
    found.push(...page.items)
    if (!page.items.length || found.length >= page.matched) return found
  }
}

/** Everything that has a page of its own: tables, and exported files. */
export const getAllTables = createServerFn({ method: 'GET' })
  .validator(
    z.object({ env: environmentSchema, sort: z.enum(['name', 'used']) }),
  )
  .handler(({ data }) => readAllTables(data.env, data.sort, null))

export const getTables = createServerFn({ method: 'GET' })
  .validator(tablesFilter)
  .handler(({ data }) => readTables(data))

/** A page of tables. When there are more than fit on one, it is a page of one of the domains. */
export const getTablesPage = createServerFn({ method: 'GET' })
  .validator(
    tablesFilter.extend({
      /** The domain to show the tables of. An empty one shows none. */
      open: z.string().optional(),
    }),
  )
  .handler(async ({ data: { open, ...filter } }) => {
    const [all, lists] = await Promise.all([
      readTables({ ...filter, limit: tablesPageSize }),
      readLists(filter.env),
    ])
    const headings = all.domains.filter(({ matched }) => matched)
    if (
      filter.domain !== undefined ||
      headings.length < 2 ||
      all.matched <= tablesPageSize
    )
      return { tables: all, lists, headings: null, open: null }
    const known = headings.find(({ domain }) => domain === open)
    const domain = open === '' ? '' : (known ?? headings[0]).domain
    const tables = domain
      ? await readTables({ ...filter, domain, limit: tablesPageSize })
      : { ...all, items: [], matched: 0, offset: 0 }
    return { tables, lists, headings, open: domain }
  })

export const getTableLists = createServerFn({ method: 'GET' })
  .validator(z.object({ env: environmentSchema }))
  .handler(({ data: { env } }) => readLists(env))

export const getTableMap = createServerFn({ method: 'GET' })
  .validator(tableMapRequest)
  .handler(({ data }) => readTableMap(data))

/** The map to open with. Null while there are no tables to draw. */
export const getMapPage = createServerFn({ method: 'GET' })
  .validator(tableMapRequest)
  .handler(async ({ data }) => {
    try {
      return await readTableMap(data)
    } catch (error) {
      if (!data.table && error instanceof PhloApiError && error.status === 404)
        return null
      throw error
    }
  })

/** Make a list, or change the one with this id. */
export const saveTableList = createServerFn({ method: 'POST' })
  .validator(
    z.object({
      env: environmentSchema,
      id: z.string().optional(),
      name: z.string().trim().min(1).max(80),
      tables: z.array(z.string().min(1).max(512)).max(1000),
    }),
  )
  .handler(({ data: { env, id, ...body } }) =>
    phloApi(
      id
        ? `api/v1/table-lists/${encodeURIComponent(id)}?${query({ env })}`
        : `api/v1/table-lists?${query({ env })}`,
      tableListSchema,
      { env, body, method: id ? 'PUT' : 'POST' },
    ),
  )

export const deleteTableList = createServerFn({ method: 'POST' })
  .validator(z.object({ env: environmentSchema, id: z.string().min(1) }))
  .handler(({ data: { env, id } }) =>
    phloApi(
      `api/v1/table-lists/${encodeURIComponent(id)}?${query({ env })}`,
      tableListsSchema,
      { env, method: 'DELETE' },
    ),
  )
