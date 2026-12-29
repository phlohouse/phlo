/** The project's semantic layer (semantic/*.yml): its catalogue and metric queries. */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import { environmentSchema, phloApi } from './client'
import { forAdmins } from './host'

const dimensionSchema = z.object({
  name: z.string(),
  model: z.string(),
  type: z.enum(['categorical', 'time', 'entity']),
  label: z.string().nullable(),
  description: z.string().nullable(),
  time_granularity: z.string().nullable(),
})
const metricSchema = z.object({
  name: z.string(),
  type: z.enum(['simple', 'ratio', 'derived']),
  label: z.string().nullable(),
  description: z.string().nullable(),
  models: z.array(z.string()),
  dimensions: z.array(z.string()),
  domain: z.string().nullish(),
})
const modelSchema = z.object({
  name: z.string(),
  table: z.string(),
  label: z.string().nullable(),
  description: z.string().nullable(),
  dimensions: z.array(z.string()),
  measures: z.array(
    z.object({
      name: z.string(),
      label: z.string().nullable(),
      description: z.string().nullable(),
    }),
  ),
})
const catalogSchema = z.object({
  env: environmentSchema,
  configured: z.boolean(),
  files: z.array(z.string()),
  models: z.array(modelSchema),
  metrics: z.array(metricSchema),
  dimensions: z.array(dimensionSchema),
})
const resultSchema = z.object({
  env: environmentSchema,
  engine: z.string(),
  dialect: z.string(),
  sql: z.string(),
  columns: z.array(
    z.object({
      name: z.string(),
      kind: z.enum(['dimension', 'metric']),
      reference: z.string(),
      type: z.string().nullable(),
      label: z.string().nullable(),
      description: z.string().nullable(),
    }),
  ),
  rows: z.array(z.record(z.string(), z.json())),
  has_more: z.boolean(),
})
const byDaySchema = z.object({
  env: environmentSchema,
  total: z.number().int().nonnegative(),
  today: z.string(),
  counted_at: z.string(),
  metrics: z.array(
    z.object({
      name: z.string(),
      label: z.string().nullable(),
      description: z.string().nullable(),
      days: z.array(
        z.object({ day: z.string(), value: z.number().nullable() }),
      ),
      said: z.string().nullable(),
    }),
  ),
  splits: z.array(
    z.object({
      metric: z.string(),
      label: z.string().nullable(),
      dimension: z.string(),
      dimension_label: z.string().nullable(),
      since: z.string(),
      until: z.string(),
      parts: z.array(z.object({ name: z.string(), value: z.number() })),
    }),
  ),
})
export type SemanticByDay = z.infer<typeof byDaySchema>
export type SemanticCatalog = z.infer<typeof catalogSchema>
export type SemanticMetric = z.infer<typeof metricSchema>
export type SemanticResult = z.infer<typeof resultSchema>

export const getSemanticCatalog = createServerFn({ method: 'GET' })
  .validator(z.object({ env: environmentSchema }))
  .handler(({ data: { env } }) =>
    phloApi(`api/v1/semantic?env=${env}`, catalogSchema, { env }),
  )

export const runSemanticQuery = createServerFn({ method: 'POST' })
  .validator(
    z.object({
      env: environmentSchema,
      metrics: z.array(z.string()).max(50),
      dimensions: z.array(z.string()).max(50),
      where: z.array(z.string().max(2000)).max(20),
      order_by: z.array(z.string()).max(20),
      limit: z.number().int().min(1).max(10000),
    }),
  )
  .handler(({ data: { env, ...body } }) =>
    phloApi(`api/v1/semantic/query?env=${env}`, resultSchema, {
      env,
      method: 'POST',
      body,
      timeoutMs: 60_000,
    }),
  )

/** The first metrics for each of the last days. Null in `found` for someone who may not query. */
export const getSemanticByDay = createServerFn({ method: 'GET' })
  .validator(z.object({ env: environmentSchema }))
  .handler(async ({ data: { env } }) => ({
    found: await forAdmins(
      phloApi(`api/v1/semantic/by-day?env=${env}`, byDaySchema, {
        env,
        timeoutMs: 60_000,
      }),
    ),
  }))
