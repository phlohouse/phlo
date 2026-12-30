/** The passwords and keys of a lakehouse. Nothing here ever holds the value of one. */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import { phloApi } from './client'
import { forAdmins, inEnv, lookSchema } from './host'

const secretSchema = z.object({
  name: z.string(),
  description: z.string().nullable(),
  made_by: z.enum(['phlo', 'you']),
  used_by: z.array(z.string()),
  has_value: z.boolean(),
  // Null when it is from before phlo kept this.
  changed_at: z.string().nullable(),
  swap: z.enum(['yes', 'no']),
  why_not: z.string().nullable(),
  // Services that have to run, and work, before phlo can swap it.
  waits_for: z.array(z.string()),
  effects: z.array(z.string()),
  changed_in: z.array(z.string()),
})
export type Secret = z.infer<typeof secretSchema>

const secretsSchema = z.object({
  kept: z.object({
    form: z.enum(['plaintext', 'encrypted', 'provider', 'absent']),
    place: z.string().nullable(),
    readable: z.boolean(),
    problem: z.string().nullable(),
    key_file: z.string(),
    // What the installed packages can keep them in instead.
    vaults: z.array(z.string()),
    // How many keys open them, once they are encrypted.
    people: z.number().optional(),
  }),
  secrets: z.array(secretSchema),
  blockers: z.array(z.string()),
  unfinished: z.array(z.string()),
})
export type Secrets = z.infer<typeof secretsSchema>

const lookedAt = lookSchema(secretsSchema)
export type SecretsLook = z.infer<typeof lookedAt>

/** Null for someone who may not see them. */
export const getSecrets = createServerFn({ method: 'GET' })
  .validator(inEnv)
  .handler(({ data: { env } }) =>
    forAdmins(phloApi('api/v1/host-looks/secrets.look', lookedAt, { env })),
  )
