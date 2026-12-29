/** What people started here and how far it is, for the bar at the bottom of every page. */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import { activityRunSchema } from './activity'
import { environmentSchema, phloApi, query } from './client'
import { helperSchema, inEnv, jobSchema } from './host'

const count = z.number().int().nonnegative()

const itemSchema = z.object({
  id: z.string(),
  what: z.enum(['run', 'backfill', 'host_job']),
  asked_by: z.string().nullable(),
  mine: z.boolean(),
  asked_at: z.string(),
  over: z.boolean(),
  /** One of these two is set. */
  run: activityRunSchema.nullable(),
  job: jobSchema.nullable(),
  /** What a run is doing now, and what its tables that are over came to. */
  doing: z.string().nullable(),
  tables_done: count,
  rows: count.nullable(),
  checks_passed: count,
  checks_failed: count,
  usual_seconds: z.number().nullable(),
  /** Someone stopped it, and it is not over yet. */
  stopping: z.boolean(),
})
const workSchema = z.object({
  env: environmentSchema,
  observed_at: z.string(),
  /** Null for someone who may not see what the lakehouse's computer does. */
  helper: helperSchema.nullable(),
  runs_known: z.boolean(),
  items: z.array(itemSchema),
})
export type Work = z.infer<typeof workSchema>
export type WorkItem = Work['items'][number]

/** What goes on now, and what ended within the last day. The newest comes first. */
export const getWork = createServerFn({ method: 'GET' })
  .validator(inEnv)
  .handler(({ data: { env } }) =>
    phloApi(`api/v1/work?${query({ env })}`, workSchema, {
      env,
      timeoutMs: 30_000,
    }),
  )
