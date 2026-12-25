/** The phlo release this lakehouse runs, and what upgrading it would change. */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import { phloApi } from './client'
import { fileChangeSchema, forAdmins, inEnv, lookSchema } from './host'

const moveSchema = z.object({
  name: z.string(),
  before: z.string().nullable(),
  after: z.string().nullable(),
})
export type Move = z.infer<typeof moveSchema>

const planSchema = z.object({
  token: z.string(),
  created_at: z.string(),
  from: z.string(),
  to: z.string(),
  packages: z.array(moveSchema),
  images: z.array(moveSchema),
  // Services whose data is loaded again from the backup, by a newer major version.
  reloaded: z.array(
    z.object({ name: z.string(), from: z.number(), to: z.number() }),
  ),
  settings: z.array(fileChangeSchema),
  files: z.array(z.object({ path: z.string(), state: z.string() })),
  records: z.array(z.string()),
  services: z.array(z.string()),
  blockers: z.array(z.string()),
  not_answering: z.array(z.string()),
})
export type UpgradePlan = z.infer<typeof planSchema>

const upgradeSchema = z.object({
  token: z.string(),
  from: z.string(),
  to: z.string(),
  created_at: z.string(),
  state: z.enum([
    'planned',
    'in_progress',
    'interrupted',
    'applied',
    'aborted',
    'failed',
    'rolled_back',
    'rollback_failed',
  ]),
  backup_id: z.string().nullable(),
  started_at: z.string().nullable(),
  finished_at: z.string().nullable(),
  error: z.string().nullable(),
  // Services that stayed down after going back, though everything else is back.
  not_started: z.array(z.string()),
  tables_checked: z.number().nullable(),
  can_go_back: z.boolean(),
})
export type Upgrade = z.infer<typeof upgradeSchema>

const upgradesSchema = lookSchema(
  z.object({
    release: z.string().nullable(),
    // Why phlo cannot upgrade this lakehouse by itself.
    not_possible: z.string().nullable(),
    // Upgrades it in one step instead, where there are no containers to plan for.
    command: z.string().nullable(),
    looked: z.object({ at: z.string(), newest: z.string() }).nullable(),
    plan: planSchema.nullable(),
    upgrades: z.array(upgradeSchema),
  }),
)
export type UpgradesLook = z.infer<typeof upgradesSchema>
export type Upgrades = NonNullable<UpgradesLook['result']>

/** Null for someone who may not see them. */
export const getUpgrades = createServerFn({ method: 'GET' })
  .validator(inEnv)
  .handler(({ data: { env } }) =>
    forAdmins(
      phloApi('api/v1/host-looks/upgrades.look', upgradesSchema, { env }),
    ),
  )
