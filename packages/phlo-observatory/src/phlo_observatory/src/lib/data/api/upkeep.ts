/** What phlo does by itself: looking for updates, making backups, and how that goes. */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import { phloApi } from './client'
import { forAdmins, inEnv, jobSchema } from './host'

const upkeepJobSchema = z.object({
  name: z.string(),
  title: z.string(),
  about: z.string(),
  // What to ask the lakehouse's computer for, to do it now.
  kind: z.string(),
  // Null while it is off.
  cron: z.string().nullable(),
  when: z.string().nullable(),
  next_at: z.string().nullable(),
  usual: z.string(),
  // Who does it instead of this computer.
  elsewhere: z.string().nullable(),
  going: z.string().nullable(),
  last: z
    .object({
      job_id: z.string(),
      state: jobSchema.shape.state,
      started_at: z.string().nullable(),
      finished_at: z.string().nullable(),
      said: z.string().nullable(),
    })
    .nullable(),
})
export type UpkeepJob = z.infer<typeof upkeepJobSchema>

/** What phlo does when a problem gives it reason to, and at no fixed time. */
const upkeepWatchSchema = z.object({
  name: z.string(),
  title: z.string(),
  about: z.string(),
  // Null while it is off.
  when: z.string().nullable(),
  settings: z
    .object({
      after_minutes: z.number().nullable(),
      after_hours: z.number().nullable(),
      most_a_day: z.number().nullable(),
      tracker: z.string().nullable(),
      place: z.string().nullable(),
    })
    .nullable(),
  // What has to be on too before it does anything.
  lacks: z.enum(['assistant', 'make-issues']).nullable(),
  last: z
    .object({
      at: z.string(),
      worked: z.boolean(),
      said: z.string(),
      problem_id: z.string().nullable(),
    })
    .nullable(),
})
export type UpkeepWatch = z.infer<typeof upkeepWatchSchema>

const upkeepSchema = z.object({
  running: z.boolean(),
  enabled: z.boolean(),
  timezone: z.string(),
  jobs: z.array(upkeepJobSchema),
  watches: z.array(upkeepWatchSchema),
  update: z.object({ now: z.string(), newest: z.string() }).nullable(),
})
export type Upkeep = z.infer<typeof upkeepSchema>

export const readUpkeep = (env: string) =>
  phloApi('api/v1/upkeep', upkeepSchema, { env })

/** Null for someone who may not see it. */
export const getUpkeep = createServerFn({ method: 'GET' })
  .validator(inEnv)
  .handler(({ data: { env } }) => forAdmins(readUpkeep(env)))
