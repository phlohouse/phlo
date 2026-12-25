/** Tables made from CSV files: make one, check it, keep it up to date, take it back. */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import {
  environmentSchema,
  optionalRead,
  orNotFound,
  phloApi,
  query,
} from './client'
import { getAssetDetail, getAssetPreview } from './assets'
import { csvUploadInput, uploadSchema } from './uploads'

const count = z.number().int().nonnegative()
const tableNameSchema = z.string().regex(/^[a-z][a-z0-9_]{0,62}$/)
const columnTypeSchema = z.enum([
  'string',
  'integer',
  'number',
  'boolean',
  'date',
])
const datesSchema = z.enum(['iso', 'day_first', 'month_first'])
const ruleSchema = z.enum([
  'required',
  'unique',
  'minimum',
  'maximum',
  'one_of',
])
const checkSchema = z.object({
  column: z.string(),
  rule: ruleSchema,
  value: z.union([z.number(), z.array(z.string())]).nullable(),
})
const fileTableSchema = z.object({
  env: environmentSchema,
  table: tableNameSchema,
  asset_id: z.string(),
  folder: z.string(),
  owner: z.string().nullable(),
  schedule: z.string().nullable(),
  /** A new file is due this often, and whether one is overdue now. */
  expect_within_hours: z.number().nullable(),
  files_late: z.boolean(),
  columns: z.array(
    z.object({
      name: z.string(),
      source: z.string(),
      type: columnTypeSchema,
      dates: datesSchema.nullable(),
      different: count.nullable(),
      lowest: z.string().nullable(),
      highest: z.string().nullable(),
    }),
  ),
  left_out: z.array(z.string()),
  files: z.array(
    z.object({
      name: z.string(),
      rows: count,
      byte_count: count,
      modified_at: z.string(),
      new_columns: z.array(z.string()),
    }),
  ),
  row_count: count,
  problem_count: count,
  bad_row_count: count,
  problems: z.array(
    z.object({
      file: z.string(),
      row: count.nullable(),
      column: z.string().nullable(),
      rule: z.enum(['file', 'column', 'type', ...ruleSchema.options]),
      message: z.string(),
      values: z.record(z.string(), z.string()),
    }),
  ),
  set_aside_count: count,
  checks: z.array(checkSchema),
  suggested: z.array(
    checkSchema.extend({ worth_it: z.boolean(), seen: z.number().nullable() }),
  ),
  written: z.array(z.string()),
  description: z.string(),
  is_sample: z.boolean(),
  can_practise: z.boolean(),
})
const fileTablesSchema = z.object({
  env: environmentSchema,
  items: z.array(z.object({ table: tableNameSchema, asset_id: z.string() })),
})

export type FileTable = z.infer<typeof fileTableSchema>
export type FileColumn = FileTable['columns'][number]
export type ColumnType = z.infer<typeof columnTypeSchema>
export type DateOrder = z.infer<typeof datesSchema>
export type TableCheck = z.infer<typeof checkSchema>
export type SuggestedCheck = FileTable['suggested'][number]
export type RowProblem = FileTable['problems'][number]

const request = z.object({ env: environmentSchema, table: tableNameSchema })

// Reading the project again can take the orchestrator a while.
const slow = 90_000

export const getFileTables = createServerFn({ method: 'GET' })
  .validator(z.object({ env: environmentSchema }))
  .handler(({ data: { env } }) =>
    phloApi(`api/v1/file-tables?${query({ env })}`, fileTablesSchema, { env }),
  )

/** The table's files and rules, and what the lakehouse has of it so far. */
export const getFileTable = createServerFn({ method: 'GET' })
  // Any name: one that no table can have is not found, as others are.
  .validator(z.object({ env: environmentSchema, table: z.string().min(1) }))
  .handler(async ({ data: { env, table } }) => {
    const file = await orNotFound(
      phloApi(
        `api/v1/file-tables/${encodeURIComponent(table)}?${query({ env })}`,
        fileTableSchema,
        { env, timeoutMs: 30_000 },
      ),
    )
    // The orchestrator takes a moment to notice a table that was only just made.
    const known = await optionalRead(
      getAssetDetail({ data: { env, id: file.asset_id, tab: 'overview' } }),
    )
    const detail = known.state === 'available' ? known.data : null
    return {
      file,
      relation: detail?.asset.relation ?? null,
      rows: detail?.asset.row_count ?? null,
      dropped: detail?.dropped ?? null,
      about: detail && 'about' in detail ? detail.about : null,
    }
  })
export type FileTablePage = Awaited<ReturnType<typeof getFileTable>>

/** The first rows as the lakehouse has them. */
export const getFirstRows = createServerFn({ method: 'GET' })
  .validator(request.pick({ env: true }).extend({ id: z.string().min(1) }))
  .handler(({ data }) => getAssetPreview({ data: { ...data, limit: 8 } }))

export const keepSampleOrders = createServerFn({ method: 'POST' })
  .validator(z.object({ env: environmentSchema }))
  .handler(({ data: { env } }) =>
    phloApi(`api/v1/uploads/samples/orders?${query({ env })}`, uploadSchema, {
      env,
      method: 'POST',
    }),
  )

export const createFileTable = createServerFn({ method: 'POST' })
  .validator(
    request.extend({
      upload_id: z.string().regex(/^[a-f0-9]{32}$/),
      columns: z
        .array(
          z.object({
            source: z.string().min(1).max(256),
            name: z.string().regex(/^[a-z_][a-z0-9_]{0,62}$/),
            type: columnTypeSchema,
            dates: datesSchema.nullable(),
            left_out: z.boolean(),
          }),
        )
        .min(1)
        .max(100),
    }),
  )
  .handler(({ data: { env, ...body } }) =>
    phloApi(`api/v1/file-tables?${query({ env })}`, fileTableSchema, {
      env,
      body,
      timeoutMs: slow,
    }),
  )

export const loadFileTable = createServerFn({ method: 'POST' })
  .validator(request)
  .handler(({ data: { env, table } }) =>
    phloApi(
      `api/v1/file-tables/${table}/load?${query({ env })}`,
      z.object({
        state: z.enum(['getting_ready', 'started']),
        run_id: z.string().nullable(),
      }),
      { env, method: 'POST', timeoutMs: slow },
    ),
  )

/** Say what must always be true, or with `try_it` only find out how it would be. */
export const saveFileTableChecks = createServerFn({ method: 'POST' })
  .validator(
    request.extend({
      checks: z.array(checkSchema).max(500),
      try_it: z.boolean(),
    }),
  )
  .handler(({ data: { env, table, ...body } }) =>
    phloApi(
      `api/v1/file-tables/${table}/checks?${query({ env })}`,
      fileTableSchema,
      {
        env,
        method: 'PUT',
        body,
        timeoutMs: 30_000,
      },
    ),
  )

export const saveFileTableSchedule = createServerFn({ method: 'POST' })
  .validator(request.extend({ schedule: z.string().max(100).nullable() }))
  .handler(({ data: { env, table, schedule } }) =>
    phloApi(
      `api/v1/file-tables/${table}/schedule?${query({ env })}`,
      fileTableSchema,
      {
        env,
        method: 'PUT',
        body: { schedule },
        timeoutMs: slow,
      },
    ),
  )

export const saveFileTableExpectation = createServerFn({ method: 'POST' })
  .validator(request.extend({ hours: z.number().int().positive().nullable() }))
  .handler(({ data: { env, table, hours } }) =>
    phloApi(
      `api/v1/file-tables/${table}/expectation?${query({ env })}`,
      fileTableSchema,
      { env, method: 'PUT', body: { within_hours: hours }, timeoutMs: 30_000 },
    ),
  )

export const addTableFile = createServerFn({ method: 'POST' })
  .validator((data: FormData) => ({
    ...csvUploadInput(data),
    table: tableNameSchema.parse(data.get('table')),
    /** The file that this one takes the place of. */
    instead: z.string().max(255).nullable().parse(data.get('instead')),
  }))
  .handler(async ({ data: { env, table, file, instead } }) =>
    phloApi(
      `api/v1/file-tables/${table}/files?${query({ env, replace: instead !== null })}`,
      fileTableSchema,
      {
        env,
        method: 'POST',
        rawBody: await file.arrayBuffer(),
        headers: {
          'content-type': 'text/csv',
          'x-phlo-upload-name': encodeURIComponent(instead ?? file.name),
        },
        timeoutMs: 30_000,
      },
    ),
  )

export const practiseFixing = createServerFn({ method: 'POST' })
  .validator(request)
  .handler(({ data: { env, table } }) =>
    phloApi(
      `api/v1/file-tables/${table}/practice?${query({ env })}`,
      fileTableSchema,
      {
        env,
        method: 'POST',
      },
    ),
  )

/** Leave the rows with something wrong out until their file is corrected. */
export const setRowsAside = createServerFn({ method: 'POST' })
  .validator(
    request.extend({
      rows: z
        .array(z.object({ file: z.string(), row: z.number().int().min(2) }))
        .min(1)
        .nullable(),
    }),
  )
  .handler(({ data: { env, table, rows } }) =>
    phloApi(
      `api/v1/file-tables/${table}/set-aside?${query({ env })}`,
      fileTableSchema,
      {
        env,
        body: { rows },
      },
    ),
  )

export const takeTableBack = createServerFn({ method: 'POST' })
  .validator(request)
  .handler(({ data: { env, table } }) =>
    phloApi(
      `api/v1/file-tables/${table}?${query({ env })}`,
      z.object({
        table: z.string(),
        table_removed: z.boolean(),
        files_kept: z.array(z.string()),
      }),
      { env, method: 'DELETE', timeoutMs: slow },
    ),
  )
