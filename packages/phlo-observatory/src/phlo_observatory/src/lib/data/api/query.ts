/** Validates and executes query sessions, explanations, and saved-query operations. */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import { accessChangeSchema } from './admin'
import { environmentSchema, phloApi } from './client'
import { readReadable } from './catalog'
import { getIncidentList, updateIncident } from './incidents'
import { readinessSchema } from './readiness'
import { queryViewSchema, savedQueryMetadata } from './query-view'

/** The most rows a query brings back. */
export const queryRows = 1000

const columnSchema = z.object({ name: z.string(), type: z.string().nullable() })
const resultSchema = z.object({
  columns: z.array(columnSchema),
  rows: z.array(z.record(z.string(), z.json())),
  has_more: z.boolean(),
})
const checkSchema = z.object({
  name: z.string(),
  about: z.string(),
  passed: z.boolean().nullable(),
  rows: z.number().nullable(),
  reason: z.string().nullable(),
})
const changeSchema = z.object({
  kind: z.string(),
  target: z.string(),
  becomes: z.string().nullable(),
  rows: z.number().nullable(),
  written_by: z.string().nullable(),
  version_before: z.string().nullable(),
  /** What brings a dropped table back, where the lakehouse still has it. */
  drop_id: z.string().nullish(),
  /** The query that filled a new table that nothing in the project writes. */
  query: z.string().nullish(),
  /** How the table's own checks went after the change. */
  checks: z.array(checkSchema).default([]),
})
const sessionSchema = z.object({
  id: z.string(),
  env: environmentSchema,
  nessie_ref: z.string(),
  engine: z.string(),
  evidence_available: z.boolean(),
  status: z.enum([
    'queued',
    'running',
    'cancelling',
    'completed',
    'failed',
    'cancelled',
  ]),
  sql_hash: z.string(),
  created_at: z.string(),
  updated_at: z.string(),
  /** What takes long now, such as a model that reads texts. */
  doing: z.string().nullish(),
  result: resultSchema.nullable(),
  /** What the SQL changes, when it is not a query, and what it did in words. */
  change: changeSchema.nullish(),
  said: z.string().nullish(),
  /** What SQL about users, roles and grants changed. */
  access: accessChangeSchema.nullish(),
  warning: z.string().nullish(),
  error: z.string().nullable(),
})
const savedQuerySchema = z.object({
  id: z.string(),
  env: environmentSchema,
  nessie_ref: z.string(),
  name: z.string(),
  sql: z.string(),
  version: z.number().int().positive(),
  created_at: z.string(),
  updated_at: z.string(),
  metadata: z.record(z.string(), z.json()),
})
const inputSchema = z.object({ env: environmentSchema })
const historySchema = z.object({
  env: environmentSchema,
  status: z.enum(['partial', 'unavailable']),
  reason: z.string().nullable(),
  items: z.array(
    z.object({
      id: z.string(),
      env: environmentSchema,
      nessie_ref: z.string(),
      engine: z.string(),
      sql_hash: z.string(),
      completed_at: z.string(),
    }),
  ),
  truncated: z.boolean(),
})

export const getQueryHistory = createServerFn({ method: 'GET' })
  .validator(inputSchema)
  .handler(({ data }) =>
    phloApi(`/api/v1/queries/history?env=${data.env}&limit=50`, historySchema, {
      env: data.env,
    }),
  )

const queryInputSchema = inputSchema.extend({
  engine: z.string().optional(),
  sql: z
    .string()
    .min(1)
    .max(64 * 1024),
})
const sessionInputSchema = inputSchema.extend({ id: z.string().min(1) })
const saveInputSchema = queryInputSchema.extend({
  id: z.string().optional(),
  name: z.string().min(1).max(120),
  version: z.number().int().positive().optional(),
  idempotencyKey: z.string().min(1),
  view: queryViewSchema.optional(),
})

export type QuerySession = z.infer<typeof sessionSchema>
export type QueryResult = z.infer<typeof resultSchema>
export type SavedQuery = z.infer<typeof savedQuerySchema>

export const getQueryWorkspace = createServerFn({ method: 'GET' })
  .validator(inputSchema)
  .handler(async ({ data }) => {
    const env = data.env
    const readiness = await phloApi(
      `/api/v1/readiness?env=${env}`,
      readinessSchema,
      { env },
    )
    const checks = readiness.capabilities.query_preview
    if (
      !checks ||
      checks.some((check) => ['disabled', 'unavailable'].includes(check.state))
    )
      return { state: 'unavailable' as const, readiness }
    // Engines that cannot list their tables still run queries; their catalog is empty.
    const engines = await phloApi(
      `/api/v1/query/engines?env=${env}`,
      z.object({
        env: environmentSchema,
        items: z.array(
          z.object({
            id: z.string(),
            status: z.enum(['configured', 'unavailable']),
            display_name: z.string().nullable().optional(),
            sql_dialect: z.string().nullable().optional(),
            can_explain: z.boolean().default(false),
            can_browse: z.boolean().default(false),
            can_write: z.boolean().default(false),
          }),
        ),
      }),
      { env },
    )
    const browsable = engines.items.some((engine) => engine.can_browse)
    const [picks, refs, saved] = await Promise.all([
      browsable
        ? readReadable(env)
        : Promise.resolve({ schemas: [], known: [], truncated: false }),
      phloApi(
        `/api/v1/query/refs?env=${env}`,
        z.object({
          env: environmentSchema,
          items: z.array(
            z.object({
              env: environmentSchema,
              name: z.string(),
              catalog: z.string(),
            }),
          ),
        }),
        { env },
      ),
      phloApi(
        `/api/v1/queries/saved?env=${env}`,
        z.object({ env: environmentSchema, items: z.array(savedQuerySchema) }),
        { env },
      ),
    ])
    return {
      state: 'available' as const,
      readiness,
      data: {
        readable: picks,
        refs: refs.items,
        engines: engines.items,
        saved: saved.items,
      },
    }
  })

export const submitQuery = createServerFn({ method: 'POST' })
  .validator(queryInputSchema)
  .handler(({ data }) =>
    phloApi(`/api/v1/queries?env=${data.env}`, sessionSchema, {
      env: data.env,
      method: 'POST',
      body: { sql: data.sql, row_limit: queryRows, engine: data.engine },
    }),
  )
export const explainQuery = createServerFn({ method: 'POST' })
  .validator(queryInputSchema)
  .handler(({ data }) =>
    phloApi(`/api/v1/queries/explain?env=${data.env}`, sessionSchema, {
      env: data.env,
      method: 'POST',
      body: { sql: data.sql, row_limit: queryRows, engine: data.engine },
    }),
  )

export const getQuerySession = createServerFn({ method: 'GET' })
  .validator(sessionInputSchema)
  .handler(({ data }) =>
    phloApi(
      `/api/v1/queries/${encodeURIComponent(data.id)}?env=${data.env}`,
      sessionSchema,
      { env: data.env },
    ),
  )

export const getQueryIncidentTargets = createServerFn({ method: 'GET' })
  .validator(inputSchema)
  .handler(({ data }) => getIncidentList({ data: data.env }))

export const pinQueryToIncident = createServerFn({ method: 'POST' })
  .validator(
    sessionInputSchema.extend({
      incident_id: z.string().min(1),
      version: z.number().int().positive(),
      idempotency_key: z.string().min(1),
    }),
  )
  .handler(({ data }) =>
    updateIncident({
      data: {
        env: data.env,
        id: data.incident_id,
        version: data.version,
        idempotency_key: data.idempotency_key,
        update: { query_id: data.id },
      },
    }),
  )
export const cancelQuery = createServerFn({ method: 'POST' })
  .validator(sessionInputSchema)
  .handler(({ data }) =>
    phloApi(
      `/api/v1/queries/${encodeURIComponent(data.id)}/cancel?env=${data.env}`,
      sessionSchema,
      { env: data.env, method: 'POST' },
    ),
  )
export const downloadQueryCsv = createServerFn({ method: 'GET' })
  .validator(sessionInputSchema)
  .handler(({ data }) =>
    phloApi(
      `/api/v1/queries/${encodeURIComponent(data.id)}/csv?env=${data.env}`,
      z.string(),
      { env: data.env, responseType: 'text' },
    ),
  )

export const saveQuery = createServerFn({ method: 'POST' })
  .validator(saveInputSchema)
  .handler(({ data }) => {
    const body = {
      env: data.env,
      name: data.name,
      sql: data.sql,
      metadata: savedQueryMetadata(data.view),
      ...(data.version ? { expected_version: data.version } : {}),
    }
    return phloApi(
      `${data.id ? `/api/v1/queries/saved/${encodeURIComponent(data.id)}` : '/api/v1/queries/saved'}?env=${data.env}`,
      savedQuerySchema,
      {
        env: data.env,
        method: data.id ? 'PUT' : 'POST',
        body,
        idempotencyKey: data.idempotencyKey,
      },
    )
  })

export const deleteSavedQuery = createServerFn({ method: 'POST' })
  .validator(
    saveInputSchema
      .pick({ env: true, id: true, version: true, idempotencyKey: true })
      .required({ id: true, version: true }),
  )
  .handler(async ({ data }) => {
    await phloApi(
      `/api/v1/queries/saved/${encodeURIComponent(data.id)}?env=${data.env}`,
      z.string(),
      {
        env: data.env,
        method: 'DELETE',
        body: { env: data.env, expected_version: data.version },
        idempotencyKey: data.idempotencyKey,
        responseType: 'text',
      },
    )
    return { id: data.id }
  })
