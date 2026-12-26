/** The lakehouse's backups, as its computer last saw them. */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import { phloApi } from './client'
import { forAdmins, inEnv, lookSchema } from './host'

const backupSchema = z.object({
  backup_id: z.string(),
  readable: z.boolean(),
  created_at: z.string().nullish(),
  reason: z.string().nullish(),
  phlo_version: z.string().nullish(),
  size_bytes: z.number().nullish(),
  // Whether phlo.yaml and access/ are in it. Not said of one that cannot be read.
  has_settings: z.boolean().optional(),
  // Null when they could not be read then, or phlo did not keep the list yet.
  tables: z.array(z.string()).nullish(),
  checked: z
    .object({
      at: z.string(),
      ok: z.boolean(),
      problems: z.array(z.string()),
    })
    .nullable(),
})
export type Backup = z.infer<typeof backupSchema>

const backupsSchema = lookSchema(
  z.object({
    // Why this lakehouse is backed up another way.
    backups: z.array(backupSchema),
    schedule: z.object({
      state: z.enum(['off', 'ok', 'failed', 'never_run', 'missed']),
      schedule: z.string().optional(),
      // By the clock of the lakehouse's computer, so without a time zone.
      next_run: z.string().optional(),
      last_run: z
        .object({
          finished_at: z.string().nullable(),
          error: z.string().nullable(),
        })
        .optional(),
      // Whether this computer makes them. Another copy of the project may do it instead.
      installed: z.boolean(),
      // Why this computer cannot start anything at a set time.
      why_not: z.string().nullable(),
      problem: z.string().optional(),
    }),
    keep_days: z.number().nullable(),
    keep_last: z.number().nullable(),
    online: z.boolean(),
    waits_for_runs: z.boolean(),
    remote: z
      .object({
        endpoint: z.string(),
        bucket: z.string(),
        locked_days: z.number().nullable(),
      })
      .nullable(),
    free_bytes: z.number(),
  }),
)
export type BackupsLook = z.infer<typeof backupsSchema>
export type Backups = NonNullable<BackupsLook['result']>

/** Null for someone who may not see them. */
export const getBackups = createServerFn({ method: 'GET' })
  .validator(inEnv)
  .handler(({ data: { env } }) =>
    forAdmins(
      phloApi('api/v1/host-looks/backups.look', backupsSchema, { env }),
    ),
  )
