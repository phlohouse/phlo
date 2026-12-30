/** Environment-scoped source inventory and project-scoped pipeline authoring. */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import { environmentSchema, optionalRead, phloApi, query } from './client'
import { jobsSchema } from './jobs'
import { limitPlaceSchema, readAllTables } from './tables'

const sourceSchema = z.object({
  id: z.string(),
  key: z.array(z.string()),
  description: z.string().nullable(),
  compute_kind: z.string().nullable(),
  owner: z.string().nullable().optional(),
  domain: z.string().nullable(),
  domain_said: z.boolean(),
  source_name: z.string().nullable().optional(),
  relation: z.string().nullable(),
  last_materialization_at: z.string().nullable(),
  last_run_id: z.string().nullable(),
  freshness_reason: z.string().nullable().optional(),
  freshness_observed_at: z.string().nullable().optional(),
  materializations: z.array(z.object({ run_id: z.string() })).optional(),
  freshness_status: z.enum(['fresh', 'stale', 'unknown']).optional(),
  freshness_sla_seconds: z.number().nullable().optional(),
  freshness_from: limitPlaceSchema.nullable().optional(),
})
const sourcePageSchema = z.object({
  env: environmentSchema,
  items: z.array(sourceSchema),
  next_cursor: z.string().nullable(),
})
export type Source = Awaited<ReturnType<typeof getSources>>['items'][number]
const identifier = z.string().regex(/^[a-z][a-z0-9_]{0,62}$/)
const sourceKindFieldSchema = z.object({
  name: z.string(),
  label: z.string(),
  field_type: z.enum(['text', 'textarea', 'select', 'checkbox', 'fields']),
  required: z.boolean(),
  description: z.string().nullable().optional(),
  default: z.union([z.string(), z.number(), z.boolean(), z.null()]).optional(),
  options: z.array(z.string()),
  secret: z.boolean(),
})
const sourceKindSchema = z.object({
  id: z.string(),
  package: z.string(),
  label: z.string(),
  description: z.string(),
  /** A form, one of Observatory's own pages for a file, or else a page that a package brings. */
  flow: z.string(),
  page: z.string().nullable(),
  next: z.string().nullable(),
  provider: z.string().nullable(),
  fields: z.array(sourceKindFieldSchema),
})
const sourceKindPageSchema = z.object({ items: z.array(sourceKindSchema) })
export type SourceKind = z.infer<typeof sourceKindSchema>
export type SourceKindField = z.infer<typeof sourceKindFieldSchema>
const sourceValueSchema = z.union([
  z.string().max(2000),
  z.boolean(),
  z.array(z.string().max(200)).max(100),
])
/** Values for one installed source kind; the provider validates the rest. */
export const sourcePipelineInputSchema = z
  .object({
    contribution_id: z.string().min(1).max(200),
    provider: z.string().min(1).max(100),
    values: z
      .object({
        domain: identifier,
        table_name: identifier,
        unique_key: identifier,
      })
      .catchall(sourceValueSchema),
  })
  .strict()
export type SourcePipelineInput = z.infer<typeof sourcePipelineInputSchema>
const pipelineResultSchema = z.object({
  pipeline_type: z.string(),
  provider: z.string(),
  domain: z.string(),
  table: z.string(),
  files: z.array(z.string()),
  next_steps: z.array(z.string()),
  metadata: z
    .object({
      validate: z
        .object({
          schemas: z.array(z.string()).default([]),
          pipelines: z.array(z.string()).default([]),
        })
        .optional(),
    })
    .nullable()
    .optional(),
})
const validationSchema = z.object({
  valid: z.boolean(),
  errors: z.array(z.string()),
  warnings: z.array(z.string()).default([]),
  pipeline_path: z.string().nullable().optional(),
  schema_path: z.string().nullable().optional(),
})

/** All of them, because each domain has them under one heading. */
async function readAllSources(env: string) {
  const items: Array<z.infer<typeof sourceSchema>> = []
  let cursor: string | null = null
  do {
    const page: z.infer<typeof sourcePageSchema> = await phloApi(
      `api/v1/sources?${query({ env, limit: 100, cursor: cursor ?? undefined })}`,
      sourcePageSchema,
      { env },
    )
    items.push(...page.items)
    cursor = page.next_cursor
  } while (cursor)
  return items
}

export const getSources = createServerFn({ method: 'GET' })
  .validator(z.object({ env: environmentSchema }))
  .handler(async ({ data }) => {
    const [sources, jobs, tables] = await Promise.all([
      readAllSources(data.env),
      optionalRead(
        phloApi(`api/v1/jobs?env=${encodeURIComponent(data.env)}`, jobsSchema, {
          env: data.env,
        }),
      ),
      optionalRead(readAllTables(data.env)),
    ])
    // What a table's own page goes by: going back a version is not a load.
    const loaded = new Map(
      tables.state === 'available'
        ? tables.data.map((table) => [table.asset_id, table.updated_at])
        : [],
    )
    return {
      env: data.env,
      items: sources.map((source) => ({
        ...source,
        loaded_at: loaded.has(source.id)
          ? (loaded.get(source.id) ?? null)
          : source.last_materialization_at,
      })),
      jobs,
      observed_at: new Date().toISOString(),
    }
  })

/** Source kinds declared by the installed ingestion packages. */
export const getSourceKinds = createServerFn({ method: 'GET' }).handler(
  async () => phloApi('api/v1/authoring/source-kinds', sourceKindPageSchema),
)

export const createSourcePipeline = createServerFn({ method: 'POST' })
  .validator(sourcePipelineInputSchema)
  .handler(async ({ data }) => {
    const result = await phloApi(
      'api/v1/authoring/pipelines',
      pipelineResultSchema,
      {
        method: 'POST',
        body: {
          pipeline_type: 'ingestion',
          provider: data.provider,
          contribution_id: data.contribution_id,
          domain: data.values.domain,
          table: data.values.table_name,
          unique_key: data.values.unique_key,
          values: data.values,
        },
      },
    )
    // Only the files the provider names are validated; a provider without
    // a matching validator lists none.
    const declared = result.metadata?.validate
    const validations = await Promise.all([
      ...(declared?.schemas ?? []).map((file) =>
        validated(
          file,
          phloApi('api/v1/authoring/schemas/validate', validationSchema, {
            method: 'POST',
            body: { path: file },
          }),
        ),
      ),
      ...(declared?.pipelines ?? []).map((file) =>
        validated(
          file,
          phloApi('api/v1/authoring/pipelines/validate', validationSchema, {
            method: 'POST',
            body: { path: file },
          }),
        ),
      ),
    ])
    return { ...result, validations }
  })

async function validated(
  file: string,
  check: Promise<z.infer<typeof validationSchema>>,
) {
  const outcome = await check.catch(() => ({
    valid: false,
    warnings: [] as Array<string>,
    errors: [
      'The file is written, but phlo could not check it. Read it before you go on.',
    ],
  }))
  return { file, ...outcome }
}

export function sourceJobIds(
  source: Source,
  jobs: z.infer<typeof jobsSchema>['items'],
) {
  return jobs
    .filter((job) =>
      job.selected_assets.some(
        (key) =>
          key.length === source.key.length &&
          key.every((part, index) => part === source.key[index]),
      ),
    )
    .map((job) => job.id)
}
