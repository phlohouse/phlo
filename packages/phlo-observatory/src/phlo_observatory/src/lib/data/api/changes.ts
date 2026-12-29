/** Changes to models: what people wrote, how it went on a copy, what reviewers said, and what is live. */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import { environmentSchema, orNotFound, phloApi, query } from './client'
import { jobSchema, jobWithLinesSchema } from './host'

const count = z.number().int().nonnegative()
const triedSchema = z.enum(['running', 'success', 'failed', 'interrupted'])
const row = z.record(z.string(), z.json())

const modelInChangeSchema = z.object({
  model: z.string(),
  new: z.boolean(),
  // Whether its table is built again for it. Words alone need nothing.
  builds: z.boolean(),
  added: count,
  removed: count,
  /** It went live with the others, and was undone by itself. */
  undone: z.boolean(),
})

const summarySchema = z.object({
  id: z.string(),
  model: z.string(),
  models: z.array(modelInChangeSchema),
  note: z.string(),
  by: z.string(),
  mine: z.boolean(),
  created_at: z.string(),
  updated_at: z.string(),
  state: z.enum([
    'draft',
    'review',
    'approved',
    'sent_back',
    'live',
    'undone',
    'thrown_away',
  ]),
  files: count,
  new_model: z.boolean(),
  // Whether tables are built again for it. Words alone need nothing.
  builds: z.boolean(),
  added: count,
  removed: count,
  tried: triedSchema.nullable(),
  live_at: z.string().nullable(),
})

const tableSchema = z.object({
  table: z.string(),
  same: z.boolean(),
  rows_before: count.nullable(),
  rows_after: count.nullable(),
  added: count,
  removed: count,
  changed: count.nullable(),
  key: z.array(z.string()),
  changed_columns: z.record(z.string(), count),
  columns_added: z.array(z.string()),
  columns_removed: z.array(z.string()),
  columns_retyped: z.record(z.string(), z.array(z.string())),
  note: z.string().nullable(),
})

const trySchema = z.object({
  name: z.string(),
  status: triedSchema,
  created_at: z.string(),
  expires_at: z.string(),
  current: z.boolean(),
  partition: z.string().nullable(),
  error: z.string().nullable(),
  assets: z.array(
    z.object({
      key: z.string(),
      status: z.string(),
      duration_seconds: z.number().nullable(),
      error: z.string().nullable(),
      reason: z.string().nullable(),
      failed_checks: z.array(z.string()),
      /** The model's file with the column that it most likely means. */
      fix: z
        .object({
          path: z.string(),
          content: z.string(),
          column: z.string(),
          use: z.string(),
        })
        .nullable(),
    }),
  ),
  left_out: z.array(z.string()),
  tables: z.array(tableSchema),
  warnings: z.array(z.string()),
})

const hostStepSchema = z.object({
  name: z.string(),
  seconds: z.number().nonnegative(),
  failed: z.boolean(),
  said: z.string(),
})

const stepSchema = z.object({
  by: z.string(),
  at: z.string(),
  assets: z.array(z.string()),
  left_out: z.array(z.string()),
  build: z.enum(['running', 'done', 'failed']),
  said: z.string().nullable(),
  commit: z.string().nullable(),
  /** What the host did, one thing after the other. */
  steps: z.array(hostStepSchema),
  /** How each table was built. */
  tables: z.array(hostStepSchema),
})

const changeSchema = summarySchema.extend({
  digest: z.string(),
  contents: z.array(
    z.object({
      path: z.string(),
      model: z.string(),
      before: z.string().nullable(),
      content: z.string(),
      added: count,
      removed: count,
      moved: z.boolean(),
    }),
  ),
  /** Taken out of it, or never ticked. Each can come back. */
  left_out: z.array(
    z.object({
      model: z.string(),
      new: z.boolean(),
      note: z.string(),
      sql: z.string(),
      added: count,
      removed: count,
    }),
  ),
  asked: z.object({ by: z.string(), at: z.string() }).nullable(),
  decision: z
    .object({
      by: z.string(),
      at: z.string(),
      approved: z.boolean(),
      said: z.string().nullable(),
      outdated: z.boolean(),
    })
    .nullable(),
  comments: z.array(
    z.object({ by: z.string(), at: z.string(), text: z.string() }),
  ),
  tries: z.array(trySchema),
  live: stepSchema.nullable(),
  undone: stepSchema.nullable(),
  undone_models: z.record(z.string(), stepSchema),
  job: jobWithLinesSchema.nullable(),
  review_required: z.boolean(),
  cannot_approve: z.string().nullable(),
})

const pageSchema = z.object({
  items: z.array(summarySchema),
  total: count,
  review_required: z.boolean(),
})

const rowsSchema = z.object({
  table: z.string(),
  added: z.array(row),
  removed: z.array(row),
  changed: z.array(
    z.object({ key: row, changes: z.record(z.string(), z.array(z.json())) }),
  ),
  note: z.string().nullable(),
})

export type ChangeSummary = z.infer<typeof summarySchema>
export type ChangePage = z.infer<typeof pageSchema>
export type Change = z.infer<typeof changeSchema>
export type ChangeFile = Change['contents'][number]
export type ModelInChange = z.infer<typeof modelInChangeSchema>
export type LeftOut = Change['left_out'][number]
export type LiveStep = z.infer<typeof stepSchema>
export type HostStep = z.infer<typeof hostStepSchema>
export type ChangeTry = z.infer<typeof trySchema>
export type TriedTable = z.infer<typeof tableSchema>
export type TriedRows = z.infer<typeof rowsSchema>

const inEnv = z.object({ env: environmentSchema })
const one = inEnv.extend({ id: z.string().min(1).max(200) })
const text = z.string().max(256 * 1024)
const note = z.string().max(4000)
/** How many models one change can hold. */
export const mostModels = 20
const newModel = z.object({
  name: z.string(),
  sql: text,
  note,
  columns: z.record(z.string(), z.string()).optional(),
})

export const readChanges = (env: string, model?: string) =>
  phloApi(`api/v1/changes?${query({ env, model })}`, pageSchema, { env })

export const readChange = (env: string, id: string) =>
  phloApi(
    `api/v1/changes/${encodeURIComponent(id)}?${query({ env })}`,
    changeSchema,
    { env },
  )

export const getChanges = createServerFn({ method: 'GET' })
  .validator(inEnv)
  .handler(({ data: { env } }) => readChanges(env))

export const getChange = createServerFn({ method: 'GET' })
  .validator(one)
  .handler(({ data: { env, id } }) => orNotFound(readChange(env, id)))

/** Keep new SQL for a model. The model itself stays as it is. */
export const startChange = createServerFn({ method: 'POST' })
  .validator(
    inEnv.extend({
      model: z.string(),
      sql: text,
      note,
      // Other models that have to change with it.
      also: z.array(z.object({ model: z.string(), sql: text })).optional(),
      // A change that is still open, to put them in.
      into: z.string().optional(),
    }),
  )
  .handler(({ data: { env, ...body } }) =>
    phloApi(`api/v1/changes?${query({ env })}`, changeSchema, {
      env,
      body,
      method: 'POST',
    }),
  )

/** Keep queries as models that aren't there yet. */
export const startModel = createServerFn({ method: 'POST' })
  .validator(
    newModel.extend({
      env: environmentSchema,
      origin: z.string().max(256).optional(),
      // Tried and put live with it.
      also: z.array(newModel).optional(),
      // Suggested beside them and not picked. They are kept with the change.
      left_out: z.array(newModel).optional(),
      into: z.string().optional(),
    }),
  )
  .handler(({ data: { env, ...body } }) =>
    phloApi(`api/v1/changes/new-model?${query({ env })}`, changeSchema, {
      env,
      body,
      method: 'POST',
    }),
  )

export const editChange = createServerFn({ method: 'POST' })
  .validator(
    one.extend({
      digest: z.string(),
      note: note.optional(),
      contents: z.record(z.string(), text).optional(),
      take_live: z.boolean().optional(),
    }),
  )
  .handler(({ data: { env, id, ...body } }) =>
    phloApi(
      `api/v1/changes/${encodeURIComponent(id)}?${query({ env })}`,
      changeSchema,
      { env, body, method: 'PUT' },
    ),
  )

/** Take a model out of a change. It is kept beside it. */
export const leaveOut = createServerFn({ method: 'POST' })
  .validator(one.extend({ model: z.string(), digest: z.string() }))
  .handler(({ data: { env, id, ...body } }) =>
    phloApi(
      `api/v1/changes/${encodeURIComponent(id)}/leave-out?${query({ env })}`,
      changeSchema,
      { env, body, method: 'POST' },
    ),
  )

/** Put a model back in, or start a change with it once this one is finished. */
export const takeBack = createServerFn({ method: 'POST' })
  .validator(one.extend({ model: z.string() }))
  .handler(({ data: { env, id, model } }) =>
    phloApi(
      `api/v1/changes/${encodeURIComponent(id)}/left-out/${encodeURIComponent(model)}?${query({ env })}`,
      changeSchema,
      { env, method: 'POST' },
    ),
  )

/** Delete a model that was left out. */
export const deleteLeftOut = createServerFn({ method: 'POST' })
  .validator(one.extend({ model: z.string() }))
  .handler(({ data: { env, id, model } }) =>
    phloApi(
      `api/v1/changes/${encodeURIComponent(id)}/left-out/${encodeURIComponent(model)}?${query({ env })}`,
      changeSchema,
      { env, method: 'DELETE' },
    ),
  )

/** Ask for a review, or close a change without putting it live. */
export const moveChange = createServerFn({ method: 'POST' })
  .validator(one.extend({ to: z.enum(['ask', 'throw-away']) }))
  .handler(({ data: { env, id, to } }) =>
    phloApi(
      `api/v1/changes/${encodeURIComponent(id)}/${to === 'ask' ? 'ask' : 'throw-away'}?${query({ env })}`,
      changeSchema,
      { env, method: 'POST' },
    ),
  )

export const reviewChange = createServerFn({ method: 'POST' })
  .validator(
    one.extend({
      approved: z.boolean(),
      digest: z.string(),
      said: note.optional(),
    }),
  )
  .handler(({ data: { env, id, ...body } }) =>
    phloApi(
      `api/v1/changes/${encodeURIComponent(id)}/review?${query({ env })}`,
      changeSchema,
      {
        env,
        body,
        method: 'POST',
      },
    ),
  )

export const commentOnChange = createServerFn({ method: 'POST' })
  .validator(one.extend({ text: note.min(1) }))
  .handler(({ data: { env, id, ...body } }) =>
    phloApi(
      `api/v1/changes/${encodeURIComponent(id)}/comments?${query({ env })}`,
      changeSchema,
      {
        env,
        body,
        method: 'POST',
      },
    ),
  )

/** Hand it to the lakehouse's computer: try it on a copy, put it live or undo it. */
export const runChange = createServerFn({ method: 'POST' })
  .validator(
    one.extend({
      what: z.enum(['try', 'live', 'undo']),
      // Undo only this one, and leave the rest live.
      model: z.string().optional(),
    }),
  )
  .handler(({ data: { env, id, what, model } }) =>
    phloApi(
      `api/v1/changes/${encodeURIComponent(id)}/${what === 'try' ? 'try' : what === 'live' ? 'live' : 'undo'}?${query({ env, model })}`,
      jobSchema,
      { env, method: 'POST' },
    ),
  )

export const deleteTry = createServerFn({ method: 'POST' })
  .validator(one.extend({ name: z.string() }))
  .handler(({ data: { env, id, name } }) =>
    phloApi(
      `api/v1/changes/${encodeURIComponent(id)}/tries/${encodeURIComponent(name)}?${query({ env })}`,
      jobSchema,
      {
        env,
        method: 'DELETE',
      },
    ),
  )

/** Some rows of a table that a try made different. */
export const getTriedRows = createServerFn({ method: 'GET' })
  .validator(one.extend({ name: z.string(), table: z.string() }))
  .handler(({ data: { env, id, name, table } }) =>
    phloApi(
      `api/v1/changes/${encodeURIComponent(id)}/tries/${encodeURIComponent(name)}/rows?${query({ env, table, limit: 50 })}`,
      rowsSchema,
      { env, timeoutMs: 60_000 },
    ),
  )
